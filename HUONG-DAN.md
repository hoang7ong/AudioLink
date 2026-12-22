# AudioLink

Truyền tiếng từ máy chơi game sang máy stream qua mạng LAN.

## Cài (cả hai máy)

1. Cài Python từ python.org, nhớ tick **Add python.exe to PATH**.
2. Riêng máy stream: cài VB-Audio Virtual Cable (vb-audio.com/Cable) rồi khởi động lại máy.
3. Bấm đúp **AudioLink.bat**. Lần đầu app tự tải thư viện, chờ một chút.
4. Windows hỏi về tường lửa: chọn **cho phép** ở mạng Private.

### Tạo bộ cài (máy kia không cần Python)

- **DAY-LEN-GITHUB.bat**: đưa code lên kho GitHub riêng tư của bạn, GitHub tạo bộ cài rồi tự tải về.
  Lần đầu cần đăng nhập GitHub trên trình duyệt.
- **TAO-INSTALLER.bat**: tạo bộ cài ngay trên máy bạn, không cần GitHub.

Cả hai cách đều ra `Output\AudioLink-Setup.exe`, chép sang cả hai máy để cài. Windows báo
"Unknown publisher" vì bộ cài chưa có chữ ký số: bấm More info → Run anyway.

App mở bằng tiếng Anh. Đổi ngôn ngữ: ⚙ → **Language** (English, Tiếng Việt, 简体中文, 日本語).

Sau lần mở đầu, trong thư mục có thêm lối tắt **AudioLink** mang logo của app. Từ đó mở bằng lối
tắt này, và có thể chép nó ra Desktop.

## Ghép hai máy (chỉ làm một lần)

1. Mở app ở cả hai máy. Mỗi máy tự quét và hiện tên máy kia.
2. Bấm **Kết nối** ở một máy. Cả hai máy hiện cùng một mã 6 số.
3. Nếu hai mã giống nhau, bấm **Xác nhận** ở máy còn lại trong 30 giây.

Những lần sau hai máy tự nối lại, không cần mã. Người khác trong mạng muốn kết nối đều phải
được bạn xác nhận. Bỏ ghép: ⚙ → **Quên máy đã ghép**.

**Quét không thấy máy kia?** Kiểm tra hai máy cùng một mạng và đang để mạng ở chế độ Private.
Nếu vẫn không thấy, chạy lệnh này ở cả hai máy (Command Prompt, quyền Admin):

    netsh advfirewall firewall add rule name="AudioLink UDP" dir=in action=allow protocol=UDP localport=50554,50555

Cuối cùng có thể nhập IP máy kia trong ⚙.

## Chọn ứng dụng

Bấm ô **Ứng dụng** → **Chỉ ứng dụng đã chọn** → tick CS2, Chrome..., bỏ Discord. Danh sách nhớ theo
tên nên mở lại game hay khởi động lại máy không phải tick lại. Nếu Windows không cho thu riêng một
app, AudioLink báo lỗi chứ không tự chuyển sang gửi tất cả.

## OBS (máy stream)

1. Settings → Audio → Sample Rate: 48 kHz.
2. Thêm **Audio Input Capture** → chọn **CABLE Output**.
3. Tắt tiếng của capture card trong Audio Mixer để khỏi chồng hai đường tiếng.
4. Tiếng lệch hình thì chỉnh **Sync Offset** của CABLE Output.

## Khác

- Nút ✕ tắt app và ngừng truyền. Muốn chạy ngầm thì bấm thu nhỏ.
- ⚙ → **Mở cùng Windows**: bật máy là app tự mở thu nhỏ và tự nối lại.
- Rách tiếng: ở máy stream, ⚙ → tăng **Đệm chống rách tiếng** lên 4 hoặc 5.
- Nghe lặp giọng: Windows → mic → Properties → Listen → bỏ tick "Listen to this device".
