"""Turn the crawled HTML (raw/) into a self-contained static site in docs/.

  python tools/build.py            # render pages + download missing media/CSS
  python tools/build.py --offline  # render only (no network)
"""
import hashlib
import html
import json
import os
import posixpath
import re
import shutil
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from bs4 import BeautifulSoup, Comment

BASE = "https://nikkevn.miraheze.org"
HOST = "nikkevn.miraheze.org"
MEDIA_HOSTS = ("static.wikitide.net", "static.miraheze.org")
MEDIA_PREFIX = "/nikkevnwiki/"
ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"
DOCS = ROOT / "docs"
STATIC = Path(__file__).resolve().parent / "static"
UA = "NikkeVNWikiArchiver/1.0 (static mirror; python-requests)"
SITE_URL = os.environ.get("SITE_URL", "https://spidartist.github.io/nikkevn-wiki/")
OFFLINE = "--offline" in sys.argv
ARCHIVE_DATE = time.strftime("%d/%m/%Y", time.localtime((RAW / "pages.json").stat().st_mtime))

S = requests.Session()
S.headers["User-Agent"] = UA

si = json.loads((RAW / "siteinfo.json").read_text("utf-8"))
pages = json.loads((RAW / "pages.json").read_text("utf-8"))
redirects = json.loads((RAW / "redirects.json").read_text("utf-8"))
images_meta = json.loads((DOCS / "dump" / "images.json").read_text("utf-8"))
MAIN_PAGE = si["general"]["mainpage"]

# ---------------------------------------------------------------- titles
NS_BY_NAME = {}
for k, v in si["namespaces"].items():
    for name in (v.get("name"), v.get("canonical")):
        if name:
            NS_BY_NAME[name.lower()] = int(k)
for a in si.get("namespacealiases", []):
    NS_BY_NAME[a["alias"].lower()] = a["id"]
NS_LOCAL = {int(k): v["name"] for k, v in si["namespaces"].items()}
FILE_URL = {}  # "Tên tệp.png" -> original url
# Large animated GIFs (character "burst" animations, 5-15 MB each) are converted to
# looping MP4 so the site fits GitHub Pages' 1 GB limit. Originals stay in raw/gif/.
GIF_VIDEO_MIN = 1_000_000
BIG_GIF = set()
for im in images_meta:
    FILE_URL[im["name"].replace("_", " ")] = im["url"]
    if im["mime"] == "image/gif" and im["size"] >= GIF_VIDEO_MIN:
        BIG_GIF.add(urllib.parse.unquote(im["url"].split(MEDIA_PREFIX, 1)[1]))


def ucfirst(s):
    return s[:1].upper() + s[1:]


def normalize_title(raw):
    """'Th%E1%BB%83_lo%E1%BA%A1i:abc' -> ('Thể loại:Abc', 14)"""
    t = urllib.parse.unquote(raw).replace("_", " ").strip()
    t = re.sub(r"\s+", " ", t)
    ns = 0
    if ":" in t:
        pre, rest = t.split(":", 1)
        if pre.strip().lower() in NS_BY_NAME:
            ns = NS_BY_NAME[pre.strip().lower()]
            t = rest.strip()
    t = ucfirst(t)
    return (f"{NS_LOCAL[ns]}:{t}" if ns else t), ns, t


def safe_name(title):
    s = title.replace(" ", "_")
    return re.sub(r'[\\/:*?"<>|#%~]', lambda m: "~%02X" % ord(m.group()), s)


PAGE_PATH = {}  # title -> docs-relative path
_used = set()
for p in sorted(pages, key=lambda p: p["title"]):
    name = safe_name(p["title"])
    cand, n = name, 2
    while cand.lower() in _used:  # case-insensitive filesystems
        cand, n = f"{name}~{n}", n + 1
    _used.add(cand.lower())
    PAGE_PATH[p["title"]] = f"wiki/{cand}.html"
REDIRECT_PATH = {}
for src, dst in redirects.items():
    name = safe_name(src)
    if name.lower() not in _used:
        _used.add(name.lower())
        REDIRECT_PATH[src] = f"wiki/{name}.html"


def rel(target, from_dir):
    r = posixpath.relpath(target, from_dir or ".")
    return urllib.parse.quote(r, safe="/~-_.!()*',;")


# ---------------------------------------------------------------- media
# docs-relative path -> (absolute url, raw cache path relative to raw/, mode "copy"|"webp")
# Every file is first downloaded unchanged into raw/media/ (kept as the archive copy),
# then PNG/JPEG are re-encoded to WebP for the site (~1/3 of the size, visually identical).
MEDIA = {}
GIF_VIDEO = {}  # docs-relative .gif.mp4 path -> absolute url of the GIF
WEBP_EXT = (".png", ".jpg", ".jpeg")
WEBP_QUALITY = 90


def local_media(url, convert=True):
    """Map a wikitide/miraheze media URL to a docs-relative local path (registering it for download)."""
    if url.startswith("//"):
        url = "https:" + url
    u = urllib.parse.urlsplit(url)
    if u.netloc not in MEDIA_HOSTS or not u.path.startswith(MEDIA_PREFIX):
        return None
    sub = urllib.parse.unquote(u.path[len(MEDIA_PREFIX):])
    parts = [re.sub(r'[\\:*?"<>|%]', lambda m: "~%02X" % ord(m.group()), seg) for seg in sub.split("/") if seg]
    rel_path = "/".join(parts)
    if len(str(DOCS / "images" / rel_path)) > 210 or any(len(p) > 150 for p in parts):
        ext = os.path.splitext(parts[-1])[1][:8]
        rel_path = "_long/" + hashlib.sha1(sub.encode()).hexdigest()[:20] + ext
    path = "images/" + rel_path
    url = "https://static.wikitide.net" + MEDIA_PREFIX + urllib.parse.quote(sub)
    if sub in BIG_GIF:
        path += ".mp4"
        GIF_VIDEO[path] = url
        return path
    mode = "webp" if convert and os.path.splitext(sub)[1].lower() in WEBP_EXT else "copy"
    if mode == "webp":
        path += ".webp"
    MEDIA[path] = (url, "media/" + rel_path, mode)
    return path


ASSET_RES = {}  # docs-relative path -> url (skin icons referenced by CSS)


def css_rewrite(css, css_dir):
    def repl(m):
        q, url = m.group(1), m.group(2).strip()
        if url.startswith("data:") or url.startswith("#"):
            return m.group(0)
        absu = url
        if url.startswith("//"):
            absu = "https:" + url
        elif url.startswith("/"):
            absu = BASE + url
        elif not url.startswith("http"):
            return m.group(0)
        lp = local_media(absu, convert=False)  # cursors etc. must stay PNG
        if lp is None:
            u = urllib.parse.urlsplit(absu)
            if u.netloc not in (HOST, "meta.miraheze.org"):
                return m.group(0)
            if u.path.endswith("/load.php"):
                # ResourceLoader icon: load.php?modules=skins.vector.icons&image=menu&variant=invert...
                qs = urllib.parse.parse_qs(u.query)
                name = "-".join(qs.get("modules", ["x"]) + qs.get("image", []) + qs.get("variant", []))
                lp = f"assets/res/icons/{re.sub(r'[^A-Za-z0-9._-]', '_', name)}.svg"
            else:
                lp = "assets/res/" + u.netloc + urllib.parse.unquote(u.path)
            ASSET_RES[lp] = absu
        return f"url({q}{rel(lp, css_dir)}{q})"

    return re.sub(r"""url\(\s*(['"]?)([^'")]+)\1\s*\)""", repl, css)


# ---------------------------------------------------------------- links
SPECIAL_RANDOM = {"ngẫu nhiên", "random", "randompage", "trang ngẫu nhiên"}
SPECIAL_SEARCH = {"tìm kiếm", "search"}


def resolve_link(href, from_dir):
    """Returns (new_href, kind) where kind in local/external/red/random/media."""
    if href.startswith("#") or href.startswith("mailto:") or href.startswith("javascript:"):
        return href, "keep"
    absu = "https:" + href if href.startswith("//") else (BASE + href if href.startswith("/") else href)
    u = urllib.parse.urlsplit(absu)
    if u.netloc in MEDIA_HOSTS:
        lp = local_media(absu)
        return (rel(lp, from_dir) if lp else absu), "media"
    if u.netloc != HOST:
        return href, "external"
    qs = urllib.parse.parse_qs(u.query)
    frag = u.fragment
    if u.path.startswith("/wiki/"):
        raw_title = u.path[len("/wiki/"):]
        if set(qs) - {"title"}:
            return absu, "external"
    elif u.path in ("/w/index.php", "/w/"):
        if qs.get("redlink") == ["1"]:
            return None, "red"
        if set(qs) - {"title"} or "title" not in qs:
            return absu, "external"
        raw_title = qs["title"][0]
    else:
        return absu, "external"
    title, ns, rest = normalize_title(raw_title)
    if title in redirects:
        tgt = redirects[title]
        if "#" in tgt:
            tgt, f2 = tgt.split("#", 1)
            frag = frag or f2
        title = tgt
    if title in PAGE_PATH:
        return rel(PAGE_PATH[title], from_dir) + ("#" + frag if frag else ""), "local"
    if ns == -1:
        sp, _, arg = rest.partition("/")
        if sp.lower() in SPECIAL_RANDOM:
            return "#", "random"
        if sp.lower() in SPECIAL_SEARCH:
            return rel("search.html", from_dir) + ("?search=" + urllib.parse.quote(arg) if arg else ""), "local"
    if ns == 6:
        # link to the original on the media host (originals total ~10 GB, not mirrored)
        return FILE_URL.get(rest, absu), "file"
    return absu, "external"


# ---------------------------------------------------------------- page rendering
REMOVE = [
    "script", "noscript", "link[rel=preconnect]", "link[rel=dns-prefetch]",
    "link[rel=alternate]", "link[rel=edit]", "link[rel=EditURI]", "link[rel=search]",
    "link[rel=license]", "link[rel=manifest]", "link[rel=stylesheet]", "link[rel=canonical]",
    "meta[name=ResourceLoaderDynamicStyles]", "meta[name=generator]",
    ".mw-editsection", "#siteNotice", ".mw-dismissable-notice", "#centralNotice",
    ".mw-cookiewarning-container", ".vector-sticky-header-container", "#p-dock-bottom",
    ".vector-user-links", "#ca-edit", "#ca-ve-edit", "#ca-history", "#ca-viewsource",
    "#ca-talk", "#ca-addsection", "#p-cactions", "#ca-watch", "#ca-unwatch", "#ca-purge",
    ".vector-page-tools-landmark", "#vector-page-tools-dropdown", "#vector-page-tools",
    "#p-lang-btn", "#footer-icons", "#footer-places", "#vector-appearance",
    "#vector-appearance-dropdown", ".vector-appearance-landmark", "#mw-aria-live-region",
    "#p-views .vector-menu-content-list li:not(#ca-view)", "#jump-to-nav",
]

titles_js = []
search_index = []


def render(page, out_path, soup=None):
    """Render raw page HTML into docs/out_path. Returns the soup."""
    from_dir = posixpath.dirname(out_path)
    root_prefix = "../" * len(from_dir.split("/")) if from_dir else "./"
    if soup is None:
        soup = BeautifulSoup((RAW / "html" / f"{page['file']}.html").read_text("utf-8"), "lxml")

    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    for sel in REMOVE:
        for e in soup.select(sel):
            e.decompose()
    head = soup.head

    # <html> classes
    h = soup.html
    h["class"] = [("client-js" if c == "client-nojs" else c) for c in h.get("class", [])]
    h["data-root"] = root_prefix

    # favicon / icons
    for l in head.select("link[rel~=icon], link[rel=apple-touch-icon]"):
        lp = local_media(l["href"], convert=False)
        if lp:
            l["href"] = rel(lp, from_dir)
        else:
            l.decompose()

    # stylesheets & scripts
    for name in ("wiki.css", "site.css", "mirror.css"):
        head.append(soup.new_tag("link", rel="stylesheet", href=rel(f"assets/{name}", from_dir)))
    head.append(soup.new_tag("script", src=rel("assets/titles.js", from_dir)))
    head.append(soup.new_tag("script", src=rel("assets/mirror.js", from_dir), defer=""))

    # meta tags pointing at the live wiki (og:image etc.)
    for m in head.select("meta[content]"):
        c = m["content"]
        if c.startswith("//") or "static.wikitide.net" in c:
            lp = local_media(c)
            if lp:  # og:image needs an absolute URL
                m["content"] = SITE_URL + urllib.parse.quote(lp, safe="/~-_.!()*',;")

    # media
    for img in soup.select("img"):
        # Use the 2x (HiDPI) variant as the only file: sharp on 200%-scaled screens,
        # and the browser scales it down via width/height on normal screens.
        srcset = img.attrs.pop("srcset", None) or ""
        src = img.get("src", "")
        hi = None
        for part in srcset.split(","):
            bits = part.strip().rsplit(" ", 1)
            if len(bits) == 2 and bits[1] == "2x":
                hi = bits[0]
        lp = (local_media(hi) if hi else None) or (local_media(src) if src else None)
        if lp and lp.endswith(".gif.mp4"):
            v = soup.new_tag("video", src=rel(lp, from_dir), autoplay="", loop="", muted="", playsinline="",
                             preload="metadata")
            v["class"] = img.get("class", []) + ["mirror-gif"]
            for k in ("width", "height"):
                if img.get(k):
                    v[k] = img[k]
            if img.get("alt"):
                v["aria-label"] = img["alt"]
            img.replace_with(v)
        elif lp:
            img["src"] = rel(lp, from_dir)
        elif "analytics." in src:
            img.decompose()
        elif src.startswith("/"):
            img["src"] = BASE + src
    for v in soup.select("video, audio"):
        if v.get("poster"):
            lp = local_media(v["poster"])
            if lp:
                v["poster"] = rel(lp, from_dir)
        sources = v.select("source")
        keep = [s for s in sources if not s.get("data-transcodekey")] or sources[:1]
        for s in sources:
            if s not in keep:
                s.decompose()
        for s in keep:
            lp = local_media(s["src"])
            if lp:
                s["src"] = rel(lp, from_dir)
        v["preload"] = "none"
    for e in soup.select("[style*='url(']"):
        e["style"] = css_rewrite(e["style"], from_dir)

    # links
    for a in soup.select("a[href], area[href]"):
        new, kind = resolve_link(a["href"], from_dir)
        img_child = a.find("img")
        if kind == "file":
            vid = a.find("video")
            local = (img_child.get("src", "") if img_child is not None else "") or (vid.get("src", "") if vid else "")
            if local.startswith(("images/", "../")):
                a["href"] = local  # clicking an image opens the local copy
                continue
        if kind == "red":
            if a.name == "area":
                del a["href"]
                continue
            a.name = "span"
            a.attrs = {"class": ["new-link"], "title": a.get("title", "")}
        elif kind == "random":
            a["href"] = "#"
            a["class"] = a.get("class", []) + ["mirror-random"]
        else:
            a["href"] = new
            if kind == "external" and new.startswith(BASE):
                a["rel"] = "nofollow"

    # search form works without JS too
    for f in soup.select("#searchform, #p-search form"):
        f["action"] = rel("search.html", from_dir)
        for i in f.select("input[type=hidden]"):
            i.decompose()

    # footer note
    fi = soup.select_one("#footer-info")
    if fi is not None:
        title = page["title"]
        orig = BASE + "/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
        li = soup.new_tag("li", id="footer-info-mirror")
        li.append(BeautifulSoup(
            f'Đây là bản lưu trữ tĩnh (lưu ngày {ARCHIVE_DATE}) của '
            f'<a href="{html.escape(orig)}" rel="nofollow">trang gốc trên nikkevn.miraheze.org</a>. '
            f'Nội dung theo giấy phép CC BY-SA 4.0. '
            f'<a href="{rel("dump/pages-current.xml", from_dir)}">Tải bản dump XML</a>.', "html.parser"))
        fi.append(li)

    return soup


def write(soup, out_path):
    p = DOCS / out_path
    p.parent.mkdir(parents=True, exist_ok=True)
    out = str(soup)
    if not out.lstrip().lower().startswith("<!doctype"):
        out = "<!DOCTYPE html>\n" + out
    p.write_text(out, "utf-8")


def page_text(soup):
    c = soup.select_one("#mw-content-text")
    if c is None:
        return ""
    t = c.get_text(" ", strip=True)
    return re.sub(r"\s+", " ", t)[:20000]


# ---------------------------------------------------------------- CSS bundle
def build_css():
    mods = set()
    for p in pages:
        h = (RAW / "html" / f"{p['file']}.html").read_text("utf-8")
        for m in re.finditer(r'load\.php\?[^"]*?modules=([^&"]+)[^"]*only=styles', h):
            for tok in urllib.parse.unquote(html.unescape(m.group(1))).split("|"):
                if tok and tok != "site.styles":
                    mods.add(tok)
    mods -= {"ext.CookieWarning.styles", "ext.visualEditor.desktopArticleTarget.noscript"}
    mods |= {"ext.spoilers", "jquery.makeCollapsible.styles", "ext.tabberNeue.init.styles",
             "mediawiki.page.gallery.styles", "ext.cite.styles", "ext.tmh.player.styles"}
    assets = DOCS / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    for name, modules in (("wiki.css", "|".join(sorted(mods))), ("site.css", "site.styles")):
        cache = RAW / f"css_{name}"
        if not cache.exists():
            if OFFLINE:
                raise SystemExit(f"missing {cache}")
            r = S.get(BASE + "/w/load.php", params={"lang": "vi", "modules": modules, "only": "styles",
                                                   "skin": "vector-2022"}, timeout=60)
            r.raise_for_status()
            cache.write_text(r.text, "utf-8")
        css = cache.read_text("utf-8")
        (assets / name).write_text(css_rewrite(css, "assets"), "utf-8")
    shutil.copy(STATIC / "mirror.css", assets / "mirror.css")
    shutil.copy(STATIC / "mirror.js", assets / "mirror.js")


# ---------------------------------------------------------------- downloads
def fetch(url, dest):
    """Download url to dest (atomic). Returns 200, 404 or an error string."""
    err = None
    for i in range(4):
        try:
            r = S.get(url, timeout=120)
            if r.status_code == 404:
                return 404
            r.raise_for_status()
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".part")
            tmp.write_bytes(r.content)
            tmp.replace(dest)
            return 200
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(2 * (i + 1))
    return str(err)


def to_webp(src, dest):
    from PIL import Image
    im = Image.open(src)
    tmp = dest.with_name("tmp_" + dest.name)
    if getattr(im, "is_animated", False):  # APNG
        im.save(tmp, "WEBP", save_all=True, quality=WEBP_QUALITY, method=5)
    else:
        im.load()
        if im.mode not in ("RGB", "RGBA"):
            alpha = im.mode in ("P", "PA", "LA", "La", "RGBa") or "transparency" in im.info
            im = im.convert("RGBA" if alpha else "RGB")
        im.save(tmp, "WEBP", quality=WEBP_QUALITY, method=5, alpha_quality=100)
    tmp.replace(dest)


def build_media():
    """Download every referenced file into raw/media/ and derive docs/images/ from it."""
    todo = [(p, v) for p, v in MEDIA.items() if not (DOCS / p).exists()]
    print(f"media: {len(MEDIA)} files, {len(todo)} to produce", flush=True)
    if not todo:
        return []
    failed = []

    def work(item):
        path, (url, raw_rel, mode) = item
        raw = RAW / raw_rel
        if not raw.exists():
            if OFFLINE:
                return path, url, "offline"
            st = fetch(url, raw)
            if st != 200:
                return path, url, st
        dest = DOCS / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            if mode == "webp":
                to_webp(raw, dest)
            else:
                shutil.copyfile(raw, dest)
        except Exception as e:  # noqa: BLE001
            return path, url, f"convert: {e}"
        return path, url, 200

    with ThreadPoolExecutor(8) as ex:
        for i, (path, url, st) in enumerate(ex.map(work, todo), 1):
            if st != 200:
                failed.append((path, url, st))
                print("  FAILED", path, st, flush=True)
            if i % 200 == 0:
                print(f"  {i}/{len(todo)}", flush=True)
    return failed


def download_all(mapping, label):
    todo = [(p, u) for p, u in mapping.items() if not (DOCS / p).exists()]
    print(f"{label}: {len(mapping)} files, {len(todo)} to download", flush=True)
    if OFFLINE or not todo:
        return []
    failed = []
    with ThreadPoolExecutor(8) as ex:
        for (path, url), st in zip(todo, ex.map(lambda t: fetch(t[1], DOCS / t[0]), todo)):
            if st != 200:
                failed.append((path, url, st))
                print("  FAILED", path, st, flush=True)
    return failed


def prune_images():
    """Delete files in docs/images that no page references any more."""
    keep = {str(DOCS / p) for p in list(MEDIA) + list(GIF_VIDEO)}
    removed = 0
    for f in (DOCS / "images").rglob("*"):
        if f.is_file() and str(f) not in keep:
            f.unlink()
            removed += 1
    for d in sorted((p for p in (DOCS / "images").rglob("*") if p.is_dir()), key=lambda p: -len(str(p))):
        if not any(d.iterdir()):
            d.rmdir()
    print(f"pruned {removed} unreferenced files from docs/images")


def convert_gifs():
    import imageio_ffmpeg
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    import subprocess
    todo = [(p, u) for p, u in GIF_VIDEO.items() if not (DOCS / p).exists()]
    print(f"gif->mp4: {len(GIF_VIDEO)} files, {len(todo)} to convert", flush=True)
    if OFFLINE:
        return []
    failed = []

    def work(item):
        path, url = item
        src = RAW / "gif" / urllib.parse.unquote(url.split(MEDIA_PREFIX, 1)[1])
        if not src.exists():
            try:
                r = S.get(url, timeout=300)
                r.raise_for_status()
            except Exception as e:  # noqa: BLE001
                return path, url, str(e)
            src.parent.mkdir(parents=True, exist_ok=True)
            src.write_bytes(r.content)
        dest = DOCS / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name("tmp_" + dest.name)
        cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", str(src), "-an", "-c:v", "libx264", "-preset", "slow",
               "-crf", "24", "-pix_fmt", "yuv420p", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
               "-movflags", "+faststart", "-f", "mp4", str(tmp)]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            tmp.unlink(missing_ok=True)
            return path, url, res.stderr[-300:]
        tmp.replace(dest)
        return path, url, 200

    with ThreadPoolExecutor(4) as ex:
        for i, (path, url, st) in enumerate(ex.map(work, todo), 1):
            if st != 200:
                failed.append((path, url, st))
                print("  FAILED", path, st, flush=True)
            if i % 20 == 0:
                print(f"  gif {i}/{len(todo)}", flush=True)
    return failed


# ---------------------------------------------------------------- main
def main():
    sys.stdout.reconfigure(encoding="utf-8")
    DOCS.mkdir(exist_ok=True)
    build_css()

    main_soup = None
    for i, p in enumerate(pages, 1):
        out = PAGE_PATH[p["title"]]
        soup = render(p, out)
        write(soup, out)
        titles_js.append([p["title"], out, p["ns"]])
        if p["status"] == 200:
            search_index.append({"t": p["title"], "u": out, "x": page_text(soup)})
        if p["title"] == MAIN_PAGE:
            main_soup = soup
        if i % 50 == 0:
            print(f"rendered {i}/{len(pages)}", flush=True)

    main = next(p for p in pages if p["title"] == MAIN_PAGE)
    # index.html = main page rendered at the root
    write(render(main, "index.html"), "index.html")

    # search page: the main page shell with the content swapped out
    s = render(main, "search.html")
    s.title.string = "Tìm kiếm – " + si["general"]["sitename"].strip()
    fh = s.select_one("#firstHeading")
    if fh:
        fh.clear()
        fh.append("Kết quả tìm kiếm: ")
        q = s.new_tag("span", id="mirror-search-q")
        fh.append(q)
    for sel in ["#vector-toc", "#vector-toc-pinned-container", ".vector-toc-landmark", "#vector-page-titlebar-toc",
                "#catlinks", "#footer-info-lastmod", "#footer-info-mirror"]:
        for e in s.select(sel):
            e.decompose()
    ct = s.select_one("#mw-content-text")
    ct.clear()
    ct.append(BeautifulSoup('<div class="mw-parser-output"><div id="mirror-search-results"></div></div>', "html.parser"))
    write(s, "search.html")

    # redirect stubs
    for src, out in REDIRECT_PATH.items():
        tgt, _, frag = redirects[src].partition("#")
        href = rel(PAGE_PATH.get(tgt, "index.html"), "wiki") + ("#" + frag if frag else "")
        (DOCS / out).write_text(
            f'<!DOCTYPE html><meta charset="utf-8"><title>{html.escape(src)}</title>'
            f'<meta http-equiv="refresh" content="0; url={html.escape(href)}">'
            f'<link rel="canonical" href="{html.escape(href)}"><a href="{html.escape(href)}">{html.escape(tgt)}</a>', "utf-8")
        titles_js.append([src, PAGE_PATH.get(tgt, "index.html"), 0])

    (DOCS / "assets" / "titles.js").write_text(
        "window.WIKI_TITLES=" + json.dumps(sorted(titles_js, key=lambda t: t[0].lower()), ensure_ascii=False) + ";\n", "utf-8")
    (DOCS / "assets" / "search-index.json").write_text(json.dumps(search_index, ensure_ascii=False), "utf-8")

    # 404 page: maps /<repo>/wiki/Title (no .html) to the right file
    (DOCS / "404.html").write_text((STATIC / "404.html").read_text("utf-8"), "utf-8")
    (DOCS / ".nojekyll").write_text("", "utf-8")

    print(f"media refs: {len(MEDIA)}, gif->mp4: {len(GIF_VIDEO)}")
    if "--no-media" in sys.argv:
        return
    failed = build_media() + download_all(ASSET_RES, "css assets") + convert_gifs()
    if not failed:
        prune_images()
    (RAW / "failed_downloads.json").write_text(json.dumps(failed, ensure_ascii=False, indent=1), "utf-8")
    size = sum(f.stat().st_size for f in DOCS.rglob("*") if f.is_file())
    print(f"done: {len(pages)} pages, docs/ = {size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
