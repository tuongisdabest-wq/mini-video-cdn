# Mini Video CDN (PoC) v2 — không cần thẻ thanh toán

## 1. Kiến trúc

    MP4 --gh release upload--> Release "source"
                                    |
    workflow_dispatch --> GitHub Actions: FFmpeg -> HLS -> gói .tar
                                    |                        |
                                    |               Release "hls-store" (kho gói)
                                    v
             dựng lại toàn bộ site --> Cloudflare Pages (URL *.pages.dev)
                                    |  (tuỳ chọn) GitHub Pages
                                    v
                 kiểm tra từ URL công khai + dashboard HLS.js

Pages thay toàn bộ site mỗi lần deploy, nên cần "kho gói" để dựng lại. Không commit video vào git,
không dùng artifact để lưu lâu dài.

## 2. Giới hạn (kiểm tra ngày 12/12/2026, có thể thay đổi)

| Dịch vụ | Giới hạn |
|---|---|
| Pages Free | 25 MiB/file, 20.000 file/site, request file tĩnh miễn phí và không giới hạn |
| GitHub Release | dưới 2 GiB/file, 1.000 file/release, không giới hạn tổng và băng thông |
| GitHub Actions | repo private gói Free: 2.000 phút/tháng; repo public: miễn phí với runner chuẩn |
| GitHub Pages | site 1 GB, băng thông mềm 100 GB/tháng; repo private cần gói trả phí |

Trần dung lượng site lấy từ biến `MAX_SITE_MB` (GitHub → Settings → Variables); không đặt thì tự tính theo ổ đĩa còn trống.
Hai mức 720p+1080p (chế độ `multi`) tốn tối đa khoảng 4,9 GB mỗi giờ video; chỉ 1 mức 1080p khoảng 2,9 GB mỗi giờ;
cắt nhanh thì dung lượng xấp xỉ file gốc. Mỗi file Pages tối đa 25 MiB, mỗi site tối đa 20.000 file.

## 3. Yêu cầu KHÔNG đáp ứng được hoặc chưa chắc

- **Range request:** Cloudflare Pages trả 200 và cả file thay vì 206 (tài liệu Pages ghi vậy).
  HLS dùng segment nguyên file nên vẫn phát và tua được. Cần test 206 thì bật GitHub Pages
  (dựa trên báo cáo của người dùng; script sẽ đo lại).
- **Cache HIT/MISS:** trên pages.dev bạn không điều khiển được cache edge; header `cf-cache-status`
  có thể thiếu hoặc không phản ánh đúng. Muốn đo chuẩn cần tên miền riêng (thường tốn tiền).
- **Trạng thái đang xử lý/lỗi:** dashboard chỉ hiện video sẵn sàng. Xem tiến độ bằng `gh run list`.
- **Riêng tư:** repo private vẫn cho ra site **công khai**.
- **Điều khoản:** Cloudflare yêu cầu "Paid Services" (ví dụ Developer Platform, mà Pages thuộc nhóm này)
  để phục vụ video qua CDN, không nói rõ gói free có được tính không. GitHub Actions dành cho phát triển
  và kiểm thử phần mềm. Vì vậy chỉ dùng làm PoC: clip ngắn, ít người xem, không làm dịch vụ phim thật.

## 4. Chi phí

Không thêm thẻ ở Cloudflare lẫn GitHub thì không có nguồn để bị trừ tiền. Hết phút Actions thì
workflow ngừng chạy đến chu kỳ sau. Đừng bật gói trả phí.

## 5. Triển khai (điện thoại)

**B1. Cloudflare** (đăng ký Free, không cần thẻ)
- My Profile → API Tokens → Create Token → Custom token: quyền **Account → Cloudflare Pages → Edit**.
- Chép Account ID (trong trang Workers & Pages).

**B2. Đưa code lên GitHub (Termux)**

    pkg install git gh python unzip
    termux-setup-storage
    unzip ~/storage/downloads/mini-video-cdn_v2.zip -d ~/
    cd ~/mini-video-cdn_v2
    gh auth login
    gh auth refresh -s workflow
    git init -b main && git add . && git commit -m "PoC mini video CDN v2"
    gh repo create mini-video-cdn --private --source=. --push

**B3. Cấu hình**

    gh secret set CLOUDFLARE_API_TOKEN
    gh secret set CLOUDFLARE_ACCOUNT_ID
    gh variable set PAGES_PROJECT -b mini-vcdn-ttt

**B4. Upload video bạn có quyền dùng** (nên thử clip 1-2 phút; tên file không dấu, không khoảng trắng)

    cp ~/storage/downloads/demo.mp4 .
    gh release create source --prerelease --notes "video nguon"
    gh release upload source demo.mp4

**B5. Chạy**

    gh workflow run pipeline.yml -f action=add -f source_file=demo.mp4 -f video_id=demo
    gh run watch

Mở trang run trên github.com (`gh run view --web`): phần Summary có URL trình phát và URL `.m3u8`.
Bước "Chứng minh phát được" tải và giải mã toàn bộ HLS từ URL công khai; xanh là đạt. Sau đó mở URL
trên điện thoại để xác nhận phát trong trình duyệt.

Xoá video / deploy lại dashboard:

    gh workflow run pipeline.yml -f action=delete -f video_id=demo
    gh workflow run pipeline.yml -f action=redeploy

Xoá video nguồn sau khi xong: `gh release delete-asset source demo.mp4 -y`.
Bản deployment cũ trên Pages vẫn truy cập được qua URL riêng của nó cho đến khi bạn xoá trong Dashboard.

**B6. (Tuỳ chọn) GitHub Pages để test Range.** Repo phải public (code, release và video đều công khai):
Settings → Pages → Source: GitHub Actions, rồi `gh variable set ENABLE_GITHUB_PAGES -b true` và chạy redeploy.
URL: `https://<user>.github.io/<repo>/`.

## 6. Đo hiệu năng

    python scripts/cdn_test.py https://<du-an>.pages.dev/videos/demo/<run>/master.m3u8

Ghi `cdn_result.csv` gồm TTFB, tốc độ, header và kết quả Range. Trên Cloudflare Pages, dòng Range
"KHÔNG ĐẠT" là đúng như mục 3.

## 7. FFmpeg và dependencies

H.264 main + AAC, 360p/720p (tuỳ chọn 1080p, không upscale), segment 6 giây, keyframe thẳng hàng;
chi tiết trong `scripts/transcode.py`. Cần Python 3, FFmpeg, Node 22 + wrangler 4 (workflow tự lo),
HLS.js 1.6 từ jsDelivr.

## 6. Video trên 2 GB: tải từ link Google Drive

Release chỉ nhận file dưới 2 GiB. Với file lớn hơn: upload lên Google Drive, chia sẻ "Bất kỳ ai có đường liên kết",
rồi chạy workflow với `source_url` (không cần release `source`). `video_id` để trống thì tự đặt theo tên file.

    gh workflow run pipeline.yml -f action=add -f source_url="https://drive.google.com/file/d/XXXX/view"

Lưu ý: file gốc phải vừa ổ đĩa runner (khoảng 14 GB trống); link bị Google giới hạn lượt tải thì thử lại sau;
trùng tên với video đã có sẽ thay video cũ.

### Chế độ xử lý (input `mode`)

- **auto (mặc định):** nếu video gốc là H.264 (8-bit, yuv420p) và không lớn hơn `max_height`, workflow **cắt thẳng thành HLS
  không mã hóa lại** (`scripts/fastcut.py`): phim 2 tiếng chỉ mất vài phút, giữ nguyên chất lượng gốc, chỉ 1 mức chất lượng.
  Tiếng không phải AAC stereo thì chỉ đổi riêng tiếng sang AAC.
  Độ dài mảnh tự chọn 6 → 4 → 3 → 2 giây sao cho mọi mảnh dưới 24 MB. Nếu video không hợp (H.265, hình bị xoay,
  bitrate quá cao, lớn hơn `max_height`...) thì tự chuyển sang mã hóa lại **một mức cao nhất** (preset veryfast).
- **multi:** luôn mã hóa lại 720p + 1080p như bản cũ (chậm, phim dài có thể mất vài tiếng).

Cắt nhanh chỉ cắt được ở keyframe của video gốc, nên mảnh có thể dài hơn số giây đã chọn nếu keyframe thưa.
Giới hạn thời gian của workflow là 360 phút (mức tối đa của GitHub).

## 8. HLS Segment Lab: A/B phát được như HLS thường, có log chuẩn

Chạy từ dashboard (HLS Lab) hoặc `gh workflow run seg-lab.yml -f source_url=... -f clip_minutes=5`.
Mỗi lần test lấy một số thứ tự mới (001, 002, ... không bao giờ dùng lại, ghi ở release `cutlab`):

- **Cách A** (copy theo keyframe, không encode lại) -> video `cuta-001`
- **Cách B** (encode lại H.264, keyframe mỗi 2 giây, bitrate bị chặn bởi trần Mbps) -> video `cutb-001`

Hai bản được đăng vào Thư viện qua `pipeline.yml` (`mode` = `cut-a` / `cut-b`), nên có `master.m3u8`, `video/index.m3u8`,
`init.mp4` giống phim thường và phát được trên trình phát của dashboard. Tắt đăng bằng `-f publish=false`.
Chạy tay một bản: `gh workflow run pipeline.yml -f action=add -f source_file=x.mp4 -f video_id=cuta-001 -f mode=cut-a`.

Log (mỗi bản một file, trong release `cutlab`, Artifacts `cut-logs` và Summary của job `probe`):

| File | Nội dung |
|---|---|
| `cuta-NNN.build.json` | lúc cắt: lệnh ffmpeg, thời gian xử lý, bitrate từng mảnh (TB, p50, p95, đỉnh, số mảnh vượt trần), độ dài mảnh, kiểm tra keyframe/giải mã, tua cục bộ (giải mã khung đầu) |
| `cuta-NNN.log.json` / `.log.md` | log gộp: phần trên + **đo mạng** sau deploy: TTFB master/playlist/init/mảnh, thời gian khởi động, Mbps tải thật từng mảnh mẫu và tỉ lệ realtime, tua lạnh/nóng 8 vị trí, Range (206/200), cache |
| `cutlab-NNN.compare.md` | bảng so sánh A và B cùng số test |

Lưu ý khi đọc số: đo mạng chạy từ máy chủ GitHub tới Pages nên chỉ dùng để so A với B, không phải tốc độ ở máy người xem.
Pages không có Range, người xem phải tải trọn mảnh mới tua được: mảnh càng nặng (thường là cách A) tua càng chậm.
Dashboard cần deploy lại (`gh workflow run dashboard.yml`) để bảng Lab hiện mã video và nhận đúng job lab.
