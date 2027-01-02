# Bật Dashboard (làm trên Termux)

## 1. Chép bản vá vào repo

    cd ~/mini-video-cdn          # thư mục repo của bạn
    git pull
    unzip -o ~/storage/downloads/cdn-dashboard-patch.zip
    git add -A
    git commit -m "Them dashboard, loai phim, thumbnail"
    gh auth refresh -s workflow
    git push

Không dùng workflow Unzip cũ: nó bỏ qua thư mục .github.

## 2. Cloudflare

- Sửa API token đang dùng: thêm quyền **Account → Workers Scripts → Edit** (giữ quyền Pages).
- Mở mục Workers & Pages một lần để tài khoản có tên miền workers.dev.

## 3. GitHub token cho dashboard

github.com → Settings → Developer settings → Fine-grained tokens → Generate:
chỉ chọn repo này, quyền **Actions: Read and write** và **Contents: Read and write** (để nhận file tải từ điện thoại). Đặt hạn dùng.

## 4. Đặt 2 secret (gõ khi được hỏi, không dán vào chat)

    gh secret set DASH_GH_TOKEN
    gh secret set DASH_PASSWORD     # ít nhất 12 ký tự

## 5. Deploy

    gh workflow run dashboard.yml
    gh run watch

Mở log bước "Deploy Worker", tìm địa chỉ `https://vcdn-dash.<tên>.workers.dev`.

## 6. Thử

1. Vào địa chỉ đó, đăng nhập.
2. Thêm một clip ngắn từ Drive, xem tab Hàng đợi.
3. Xong thì phim hiện trong Thư viện, có ảnh.
4. Phim cũ chưa có ảnh: bấm "Chụp ảnh còn thiếu".

## Lưu ý

- Phim thường mặc định 720p. Nguồn 1080p sẽ bị mã hóa lại nên lâu hơn; muốn cắt nhanh thì chọn 1080p.
- Catalog theo loại: `/catalog/cat/long.json`, `normal.json`, `sensitive.json`.
- Chưa có: deploy tăng dần, hủy/thử lại job.
