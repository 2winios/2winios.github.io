# AIO: source APT cá nhân cho iPhone palera1n rootful

Source: https://2winios.github.io/ (repo `2winios/2winios.github.io`, public). Người dùng cài một gói
`io.github.2winios.aio.all` trong Sileo hoặc Zebra là có đủ bộ. **Phải chạy được trên cả hai.** Trả lời người dùng bằng tiếng Việt.

## Cấu trúc

- `packages.json`: cấu hình duy nhất (source gốc, các tầng, phiên bản). Đa số thay đổi chỉ sửa ở đây.
- `build.py`: tải từ source gốc, sửa phần control của .deb, sinh index vào `docs/`. Chỉ dùng
  thư viện chuẩn Python và lệnh `dpkg`.
- `docs/`: nội dung được đăng. File sinh tự động, **không sửa tay**, trừ `index.html`.
  `docs/state.json` ghi phiên bản và hash đang mirror; không xóa nếu không định build lại từ đầu.
- `.github/workflows/sync.yml`: chạy mỗi 6 giờ và khi push; test, build, commit `docs/`, deploy Pages.

## Quy trình sửa

```sh
git pull --rebase                  # bot thường xuyên commit vào main
# sửa packages.json hoặc build.py
python3 tests/test_build.py
python3 build.py                   # chạy lần 2 không được tạo thay đổi nào
python3 tests/simulate.py DATA_DIR --fresh     # máy mới
python3 tests/simulate.py DATA_DIR             # máy đang dùng
python3 tests/simulate.py DATA_DIR --upgrade
python3 tests/simulate.py DATA_DIR --fresh --zebra
python3 tests/zebra_resolver.py DATA_DIR/Library/dpkg/status --fresh [Packages của source khác]
git push && gh run watch           # rồi kiểm tra link thật
```

Bắt buộc chạy `simulate.py` khi đổi tầng hoặc phụ thuộc: nó dùng apt thật và từng bắt được lỗi
mà đọc code không thấy. `DATA_DIR` là bản sao dữ liệu apt của máy, để **ngoài** repo:

```sh
mkdir -p DATA_DIR && ssh mobile@<ip> 'cd / && tar cf - --exclude=lock --exclude=partial \
  var/lib/apt/lists Library/dpkg/status' | tar xf - -C DATA_DIR
```

Máy iPhone không có `awk`. Hỏi người dùng IP và mật khẩu. Chỉ đọc, không cài gì lên máy nếu chưa được yêu cầu.

## Khi nào phải tăng phiên bản

| Thay đổi | Phải làm |
|---|---|
| Source gốc có bản mới | Không làm gì, bot tự cập nhật |
| Thêm/bớt gói, đổi `system`/`mirror` của một tầng | Tăng `meta_version` |
| Chuyển gói mirror sang tầng khác, đổi cách sửa .deb trong `repack()` | Tăng `revision` (`+aio1` → `+aio2`), và `meta_version` nếu tầng đổi |

Quên tăng thì máy đã cài sẽ không thấy update. Riêng sửa `repack()` mà không tăng `revision`
thì các .deb cũ còn không được build lại. Bớt gói khỏi bộ không tự gỡ gói đó trên máy đã cài.

## Quy tắc phải giữ

- Thứ tự tầng: `base` → `libs` → `tools` → `all`. Gói mirror phụ thuộc vào gói gộp của tầng
  trước; tầng `libs` dùng `Pre-Depends` để nền tảng xong trước khi giải nén tweak.
- **Source phải tự chứa đủ.** Sileo đọc cả source mặc định của palera1n, nhưng Zebra chỉ đọc danh sách
  source riêng của nó. Thiếu một phụ thuộc là Zebra báo "issue that cannot be resolved".
  Mọi phụ thuộc phải nằm trong `docs/Packages` hoặc trong `bootstrap`; `test_build.py` kiểm tra điều này.
- Các nhóm trong `packages.json`: `mirror` là gói từ cocobai, có sửa control. `vendor` là gói từ Procursus,
  ellekit.space, palera.in, **chép nguyên bản** và cập nhật cả nhóm cùng lúc. `system` là các gói
  không sửa mà tầng đó cần (có trong `vendor` hoặc `bootstrap`). `bootstrap` là gói palera1n cài sẵn.
- Gói gộp luôn để gói gộp tầng trước ở **đầu** `Depends`: Zebra duyệt theo thứ tự, ElleKit phải vào
  hàng đợi trước các gói cần `mobilesubstrate`.
- **Không thêm `curl`.** `libcurl4` của Procursus tự phụ thuộc chính nó, từng làm apt dừng với
  `MaxLoopCount`. Source gốc khai báo cần `curl` nhưng không gói nào gọi nó.
- **`com.helio.helioapple` phải ở tầng cuối.** Script gốc kill SpringBoard giữa lúc cài;
  `repack()` thay lệnh đó bằng `finish:restart`. Khi có bản mới, xem lại script có cách kill khác không.
- Không thêm Substrate, Substitute, libhooker, safemode (có trong source `ng`): xung đột với ElleKit.
- Chỉ sửa phần control, giữ nguyên `data.tar.*`. Chỉ nhận kiến trúc `iphoneos-arm` (rootful) hoặc `all`.
- **Không đổi `prefix`, tên repo hay org** khi đã có máy cài: link cũ chết và mã gói cũ bị bỏ rơi.

## Khi một gói không cập nhật

Xem cảnh báo: `gh run view <id> --log | grep warning`. `sync()` cố ý giữ bản cũ khi source gốc
lỗi, sai size/MD5, hạ phiên bản, hoặc đổi nội dung mà không đổi phiên bản. Trường hợp cuối có thể
là file bị can thiệp: kiểm tra file trước, rồi mới xóa mục của gói đó trong `docs/state.json` để nhận bản mới
(và tăng `revision` để máy đã cài thấy update).

## Bảo mật

- Repo public: không commit IP, mật khẩu, email cá nhân, hay dữ liệu lấy từ máy.
  Commit bằng email `ohmygodvt95@users.noreply.github.com`.
- Source gốc chạy HTTP, không chữ ký (HTTPS của họ dùng chứng chỉ không hợp lệ). Người dùng đã biết và chọn
  tự động update. Trước khi thêm gói mới, giải nén xem script cài, daemon và key nhúng bên trong.
