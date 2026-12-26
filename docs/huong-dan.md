# AudioLink

Truyền tiếng từ máy chơi game sang máy stream qua mạng LAN.

## Cài (cả hai máy)

1. Không bắt buộc, chỉ cho máy stream: cài VB-Audio Virtual Cable (vb-audio.com/Cable) rồi khởi động lại máy, để tiếng
   vào thẳng OBS mà không phát ra loa. Không cài thì thêm **Application Audio Capture** trong OBS rồi chọn AudioLink.
2. Tải `AudioLink-Setup.exe` ở mục **Releases** và chạy ở cả hai máy. Chọn cài cho **mọi người dùng**
   (all users) thì bộ cài tự mở tường lửa.
3. Windows báo "Unknown publisher" vì bộ cài chưa có chữ ký số: bấm More info → Run anyway.
4. Windows hỏi về tường lửa: chọn **cho phép** ở mạng Private.

App mở bằng tiếng Anh. Đổi ngôn ngữ: ⚙ → **Language** (English, Tiếng Việt, 简体中文, 日本語).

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
4. Tiếng lệch hình thì xem mục dưới.

## Khớp tiếng với hình (camera cắm ở máy stream)

Hình từ camera và card capture thường tới OBS chậm hơn tiếng. Trên **máy stream**, mở ⚙ trong AudioLink:

- **Trễ micro**: cho giọng khớp mồm trên camera.
- **Trễ tiếng ứng dụng**: cho tiếng game khớp hình game.

Chỉnh tới đâu có tác dụng tới đó. Cách tìm số: quay trong OBS, vỗ tay trước camera, mở video xem từng khung hình rồi đếm
từ lúc nghe tiếng tới lúc hai tay chạm nhau. Một khung hình khoảng 17 ms ở 60 fps, 33 ms ở 30 fps.

Nếu tiếng ra **sau** hình: để trễ bằng 0 và làm chậm camera. Chuột phải camera trong OBS → **Filters → Video Delay (Async)**.

## Không thấy CABLE Input

Bấm `Win + R`, gõ `mmsys.cpl`, xem tab **Playback** của máy stream. Không có **CABLE Input**: giải nén
file VB-Cable ra thư mục, chuột phải `VBCABLE_Setup_x64.exe` → **Run as administrator**, rồi khởi động
lại máy. Có nhưng bị mờ: chuột phải → **Enable**.

## Game và anti-cheat

AudioLink chỉ dùng API âm thanh có sẵn của Windows: không chèn mã, không móc vào game, không đọc bộ nhớ
game, không cài driver. VB-Cable là driver, chỉ cài trên máy stream, đừng cài trên máy chơi game.

## Cập nhật

Khi cửa sổ đang mở, app tự xem có bản mới không. Bấm **Có bản mới** → **Cập nhật** là app tự tải, cài và mở
lại; hoặc chọn **Giữ bản hiện tại**. Đang ẩn thì app không kiểm tra và không báo gì. Xem số bản hoặc kiểm tra
bằng tay: ⚙ → **Kiểm tra bản mới**.

## Khác

- Nút ✕ chỉ ẩn cửa sổ, tiếng vẫn truyền. Tắt hẳn: chuột phải vào biểu tượng AudioLink cạnh đồng hồ
  (có thể nằm trong mũi tên ^) → **Thoát**. Bấm vào biểu tượng để mở lại.
- ⚙ → **Mở cùng Windows**: bật máy là app tự chạy ẩn cạnh đồng hồ và tự nối lại. Muốn thấy cửa sổ thì bật thêm
  **Hiện cửa sổ khi khởi động**.
- ⚙ → **Tự động cập nhật**: chỉ cài ngay sau khi bật máy, hoặc lúc hai máy chưa kết nối. Nếu đã cài cho mọi
  người dùng thì app chỉ báo có bản mới, bạn bấm cập nhật.
- Rách tiếng: ở máy stream, ⚙ → tăng **Đệm chống rách tiếng** lên 4 hoặc 5.
- Nghe lặp giọng: Windows → mic → Properties → Listen → bỏ tick "Listen to this device".
