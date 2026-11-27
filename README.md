# NIKKE Wiki Việt Nam – bản lưu trữ tĩnh

Bản sao tĩnh của [nikkevn.miraheze.org](https://nikkevn.miraheze.org/wiki/Trang_Ch%C3%ADnh) (GODDESS OF VICTORY: NIKKE WIKI VIỆT NAM), host bằng GitHub Pages.

- **Xem web:** https://spidartist.github.io/nikkevn-wiki/
- **Nội dung:** 333 trang (bài viết, thể loại, trang dự án), giữ nguyên giao diện Vector 2022 và CSS của wiki.
- **Dữ liệu gốc:** [`docs/dump/pages-current.xml`](docs/dump/pages-current.xml) – bản export MediaWiki (wikitext phiên bản hiện tại) của toàn bộ 3.611 trang ở mọi không gian tên, có thể nhập lại vào MediaWiki bằng `Special:Import` / `importDump.php`. [`docs/dump/images.json`](docs/dump/images.json) – metadata của 3.272 tập tin đã tải lên (URL, kích thước, SHA-1).

Nội dung wiki theo giấy phép [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), thuộc về các thành viên đóng góp của wiki gốc.

## Khác biệt so với wiki gốc

| | |
|---|---|
| Tìm kiếm | Chạy phía trình duyệt: gợi ý theo tên trang + tìm toàn văn (`search.html`), không phân biệt dấu. |
| Tabber, slideshow, thu gọn/mở rộng, spoiler | Viết lại bằng JS nhỏ ([`tools/static/mirror.js`](tools/static/mirror.js)) thay cho JS của MediaWiki. |
| Ảnh | Mỗi ảnh lưu bản 2x (cho màn hình HiDPI/scale 200%) thay vì ảnh gốc (ảnh gốc của wiki tổng ~9,7 GB, vượt giới hạn 1 GB của GitHub Pages). PNG/JPEG được nén sang WebP chất lượng 90. Bấm vào ảnh mở bản lưu cục bộ. |
| GIF lớn (burst) | GIF gốc ≥ 1 MB được chuyển thành MP4 tự phát lặp (giống GIF) để vừa giới hạn 1 GB của GitHub Pages. |
| Sửa trang, lịch sử, đăng nhập, trang đặc biệt | Bị bỏ hoặc trỏ về wiki gốc. |

## Cập nhật lại từ wiki

```bash
pip install requests beautifulsoup4 lxml imageio-ffmpeg pillow
rm -rf raw            # bỏ cache để tải lại toàn bộ
python tools/crawl.py # tải HTML mọi trang + dump XML + metadata ảnh  -> raw/, docs/dump/
python tools/build.py # dựng site tĩnh vào docs/ (chỉ tải ảnh còn thiếu)
```

`raw/` (HTML gốc, ảnh tải về nguyên bản trước khi nén WebP, GIF gốc) không được commit – xem `.gitignore`.

Cấu trúc `docs/` (thư mục GitHub Pages):

```
index.html          Trang Chính
search.html         trang tìm kiếm
wiki/*.html         mỗi trang wiki một file (ký tự đặc biệt mã hóa thành ~XX, vd ":" -> ~3A)
images/             ảnh, đường dẫn giống static.wikitide.net/nikkevnwiki/
assets/             CSS gộp từ ResourceLoader, mirror.js, chỉ mục tìm kiếm
dump/               dữ liệu thô (XML, JSON)
404.html            chuyển /wiki/Tên_trang (không có .html) tới đúng file
```
