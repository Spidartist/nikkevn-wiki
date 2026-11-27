"""Crawl nikkevn.miraheze.org: rendered HTML of every page + XML wikitext dump + image metadata.

Output (relative to repo root):
  raw/pages.json          list of {title, ns, file, status}
  raw/redirects.json      {redirect title: target title}
  raw/html/<id>.html      rendered page HTML (Vector 2022 skin)
  docs/dump/pages-current.xml   MediaWiki XML export of all pages (current revision)
  docs/dump/images.json         metadata of every uploaded file
Re-running skips pages already downloaded (delete raw/ to refetch).
"""
import hashlib
import json
import re
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

BASE = "https://nikkevn.miraheze.org"
API = BASE + "/w/api.php"
ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"
DUMP = ROOT / "docs" / "dump"
UA = "NikkeVNWikiArchiver/1.0 (static mirror; python-requests)"

# Namespaces rendered as HTML pages in the mirror.
HTML_NS = [0, 4, 12, 14]

S = requests.Session()
S.headers["User-Agent"] = UA


def get(url, params=None, tries=5):
    for i in range(tries):
        try:
            r = S.get(url, params=params, timeout=60)
            if r.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(f"HTTP {r.status_code}")
            return r
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                raise
            wait = 3 * (i + 1)
            print(f"  retry {url} ({e}) in {wait}s", flush=True)
            time.sleep(wait)


def api(**params):
    params.setdefault("format", "json")
    params.setdefault("formatversion", "2")
    return get(API, params).json()


def api_all(listname, **params):
    out, cont = [], {}
    while True:
        d = api(action="query", list=listname, **params, **cont)
        out += d["query"][listname]
        if "continue" not in d:
            return out
        cont = d["continue"]


def file_id(title):
    return hashlib.sha1(title.encode("utf-8")).hexdigest()[:16]


def main():
    RAW.mkdir(exist_ok=True)
    (RAW / "html").mkdir(exist_ok=True)
    DUMP.mkdir(parents=True, exist_ok=True)

    si = api(action="query", meta="siteinfo", siprop="general|namespaces|namespacealiases|statistics|rightsinfo")["query"]
    (RAW / "siteinfo.json").write_text(json.dumps(si, ensure_ascii=False, indent=1), "utf-8")
    all_ns = [int(k) for k in si["namespaces"] if int(k) >= 0]

    # ---- page lists
    titles = []
    for ns in HTML_NS:
        for p in api_all("allpages", apnamespace=ns, aplimit="max", apfilterredir="nonredirects"):
            titles.append((p["title"], ns))
    existing = {t for t, _ in titles}
    cat_prefix = si["namespaces"]["14"]["name"]
    for c in api_all("allcategories", aclimit="max", acprop="size"):
        t = f"{cat_prefix}:{c['category']}"
        if t not in existing:
            titles.append((t, 14))
    print(f"{len(titles)} pages to render", flush=True)

    # ---- redirects
    redirects = {}
    for ns in HTML_NS:
        for p in api_all("allpages", apnamespace=ns, aplimit="max", apfilterredir="redirects"):
            d = api(action="query", titles=p["title"], redirects=1)
            for r in d["query"].get("redirects", []):
                redirects[r["from"]] = r["to"] + ("#" + r["tofragment"] if r.get("tofragment") else "")
    (RAW / "redirects.json").write_text(json.dumps(redirects, ensure_ascii=False, indent=1), "utf-8")
    print(f"{len(redirects)} redirects", flush=True)

    # ---- rendered HTML
    pages = []

    def fetch(item):
        title, ns = item
        fid = file_id(title)
        path = RAW / "html" / f"{fid}.html"
        rec = {"title": title, "ns": ns, "file": fid}
        if path.exists():
            rec["status"] = 200
            return rec
        url = BASE + "/wiki/" + urllib.parse.quote(title.replace(" ", "_"), safe="/:()!,'*;@$-_.~")
        r = get(url)
        rec["status"] = r.status_code
        if r.status_code in (200, 404) and 'id="mw-content-text"' in r.text:
            path.write_text(r.text, "utf-8")
        else:
            print(f"  FAIL {title}: {r.status_code}", flush=True)
        time.sleep(0.3)
        return rec

    with ThreadPoolExecutor(3) as ex:
        for i, rec in enumerate(ex.map(fetch, titles), 1):
            pages.append(rec)
            if i % 25 == 0:
                print(f"  html {i}/{len(titles)}", flush=True)
    (RAW / "pages.json").write_text(json.dumps(pages, ensure_ascii=False, indent=1), "utf-8")

    # ---- XML dump (current revision of every page in every namespace)
    xml_path = DUMP / "pages-current.xml"
    header, footer, chunks = None, "</mediawiki>\n", []
    for ns in all_ns:
        cont = {}
        while True:
            r = get(API, {"action": "query", "generator": "allpages", "gapnamespace": ns,
                          "gaplimit": 50, "export": 1, "exportnowrap": 1, **cont})
            xml = r.text
            if "<page>" in xml:
                if header is None:
                    header = xml[: xml.index("<page>")]
                chunks.append(xml[xml.index("<page>"): xml.rindex("</page>") + len("</page>")])
            # continuation needs a second, non-export call
            c = api(action="query", list="allpages", apnamespace=ns, aplimit=50,
                    **({"apcontinue": cont["gapcontinue"]} if cont else {}))
            if "continue" not in c:
                break
            cont = {"gapcontinue": c["continue"]["apcontinue"]}
        print(f"  xml ns {ns}: total chunks {len(chunks)}", flush=True)
    if header:
        xml_path.write_text(header + "\n".join(chunks) + "\n" + footer, "utf-8")
        print(f"xml dump: {xml_path.stat().st_size / 1e6:.1f} MB, pages {sum(c.count('<page>') for c in chunks)}")

    # ---- image metadata
    imgs = api_all("allimages", ailimit="max", aiprop="url|size|mime|timestamp|sha1|user|comment")
    (DUMP / "images.json").write_text(json.dumps(imgs, ensure_ascii=False, indent=1), "utf-8")
    print(f"{len(imgs)} images in metadata")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
