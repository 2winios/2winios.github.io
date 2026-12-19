# AIO: source cá nhân cho palera1n rootful

1. Sileo > Sources > thêm `https://ohmygodvt95.github.io/aio/`
2. Cài gói **AIO - Cai tat ca**.

Dùng cho máy rootful (`iphoneos-arm`), với các source mặc định của palera1n
(Procursus, palera.in, ellekit.space) còn nguyên.

## Thứ tự cài

| Tầng | Gói | Nguồn |
|---|---|---|
| 1. base | ldid, openssh, ellekit, gzip, sudo | source mặc định |
| 2. libs | thư viện: RocketBootstrap, AltList, HookKit... | mirror, trừ preferenceloader và applist |
| 3. tools | Shadow, NewTerm, các gói Helio lẻ, curl | mirror, trừ curl |
| 4. all | helioapple | mirror |

Mỗi gói mirror phụ thuộc vào gói gộp của tầng trước, nên apt bắt buộc theo thứ tự.

## Khác gì bản gốc

Phần dữ liệu trong .deb giữ nguyên. Chỉ sửa phần control: thêm phụ thuộc, thêm
đuôi `+aio1` vào phiên bản, và thay lệnh kill SpringBoard giữa lúc cài bằng yêu
cầu respring khi cài xong.

## Thêm hoặc bớt gói

Sửa `packages.json`, **tăng `meta_version`**, rồi push. Máy đã cài sẽ thấy bản
update của AIO và kéo gói mới về. Không đưa Substrate, Substitute hay libhooker
vào vì xung đột với ElleKit.

## Cập nhật

GitHub Actions kiểm tra 2 source gốc mỗi 6 giờ. Khi source gốc lỗi, file hỏng,
bị hạ phiên bản, hoặc đổi nội dung mà không đổi phiên bản, bản cũ được giữ lại
và lý do hiện ở phần cảnh báo của lần chạy.

Source gốc dùng HTTP không chữ ký, nên không thể xác minh file là của tác giả.

## Kiểm tra

    python3 tests/test_build.py
    python3 tests/simulate.py DATA_DIR --fresh   # cần bản sao dữ liệu apt của máy
