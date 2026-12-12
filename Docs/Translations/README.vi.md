<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="Biểu tượng Echo với các lớp sóng âm chồng lên nhau"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Nhập văn bản bằng giọng nói ngay trên máy Mac dùng chip Apple silicon</strong><br>
  Giữ Fn và nói ngay tại vị trí con trỏ. Thả phím để kết thúc.
</p>
<p align="center">
  <a href="#setup">Tải Echo</a> · <a href="#benchmarks">Độ trễ</a> · <a href="#privacy">Quyền riêng tư</a> · <a href="../../Docs/BUILDING.md">Biên dịch từ mã nguồn</a><br>
  <sub>macOS 27 trở lên · Apple silicon · Bản xem trước dành cho nhà phát triển</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <strong>Tiếng Việt</strong> · <a href="README.th.md">ไทย</a>
</sub></p>

[![Dạng sóng của Echo thay đổi theo âm lượng](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ Xem video giới thiệu giao diện</a> · <a href="../../Docs/Showcase/echo.gif">Hiệu ứng Echo</a><br>
  <sub>Hình động được tạo bằng bộ kết xuất Metal của ứng dụng với các mức âm lượng mô phỏng. Video giới thiệu giao diện sử dụng dữ liệu mẫu.</sub>
</p>

## Nhập bằng giọng nói trong ứng dụng bạn vẫn dùng

**Sau khi tải mô hình về máy Mac, bạn có thể nhập bằng giọng nói khi ngoại tuyến.** Máy Mac xử lý việc nhận dạng giọng nói. Bạn không cần tài khoản Echo, khóa API đám mây hay gói thuê bao.

Đặt con trỏ vào ô có thể nhập văn bản rồi nhấn giữ **Fn**. Echo nhập trực tiếp vào các ứng dụng Mac tương thích mà không cần dùng bộ nhớ tạm. Dạng sóng Echo chuyển động theo giọng nói và mờ dần khi bạn thả phím.

![Minh họa nhập liệu bằng giọng nói trong email và tin nhắn](../../Docs/Showcase/in-apps.png)

*Minh họa nhập liệu bằng giọng nói trong email và tin nhắn*

### Lịch sử đọc chính tả

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="Giao diện tiếng Anh của Echo với dữ liệu mẫu" width="100%">
</picture>

Một số trình soạn thảo có cách xử lý văn bản riêng. Nếu Echo không chèn được văn bản, hãy xem thông báo khôi phục trong Dictation. Bản xem trước này chưa hỗ trợ các ô nhập bảo mật và không đảm bảo tương thích với mọi ứng dụng.

<a name="setup"></a>

## Từ lần mở đầu tiên đến câu đầu tiên

Bản xem trước này vẫn đang được phát triển. Trong khi chờ tệp ảnh đĩa, hãy làm theo [hướng dẫn biên dịch từ mã nguồn](../../Docs/BUILDING.md). Các bản thử nghiệm được biên dịch trên máy dùng chữ ký ad hoc và chưa được Apple công chứng.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Khi bản dành cho Apple silicon được phát hành, hãy tải tệp ảnh đĩa từ [Releases](https://github.com/iWeslie/Echo/releases). Kéo Echo vào thư mục Applications rồi mở ứng dụng. Bộ xử lý giọng nói và môi trường chạy Python đã có sẵn trong gói ứng dụng. Bạn không cần cài riêng Xcode, Homebrew hay Python.

1. **Tải mô hình.** Để nhập bằng giọng nói, hãy tải Speech Recognition và Voice Activity Detection trước. Lần tải đầu tiên cần kết nối Internet.
2. **Cấp quyền truy cập.** Bật Microphone, Input Monitoring và Accessibility trong Privacy & Security của macOS để Echo có thể thu giọng nói, nhận biết khi bạn nhấn Fn và chèn văn bản.
3. **Chọn ngôn ngữ.** Giao diện mặc định là tiếng Anh và cũng hỗ trợ tiếng Trung giản thể. Ngôn ngữ nhận dạng mặc định là tiếng Trung. Để dùng tiếng Anh, hãy chọn Settings → Dictation → Recognition Language → English.
4. **Thử trong TextEdit.** Mở một tài liệu trống, nhấn giữ Fn và nói “Meet me at the west pier.” Thả Fn rồi kiểm tra văn bản tại vị trí con trỏ.

![Ngôn ngữ nhận dạng, thời điểm chèn và từ tùy chỉnh](../../Docs/Showcase/recognition.png)

[Thiết lập tính năng đọc chính tả và khắc phục sự cố (tiếng Anh)](../Dictation.md)

<a name="benchmarks"></a>

## Độ trễ khi nhập bằng giọng nói là bao lâu?

Trên máy Mac M4, chúng tôi dùng giọng nói tổng hợp để đọc 20 câu tiếng Trung và 20 câu tiếng Anh. Khi không nhấn Return, thời gian trung vị từ lúc mô phỏng thao tác thả phím quả địa cầu đến khi văn bản trong cửa sổ TextEdit ngừng thay đổi là 87 mili giây (P95 là 231 mili giây).

Trong lần thử thứ hai, chúng tôi nhấn Return ngay khi thả phím quả địa cầu. Cả 40 câu đều được nhập đầy đủ, mỗi câu có đúng một ký tự xuống dòng ở cuối.

Trong mỗi đợt thử, 39 câu khớp từng ký tự với kết quả nhận dạng cuối cùng. Ở câu tiếng Anh còn lại, TextEdit chỉ tự động viết hoa chữ cái đầu tiên. Chúng tôi tính cả thời gian của câu này trong hai đợt thử. Các ứng dụng khác được thử nghiệm riêng. Do áp lực bộ nhớ cao, Echo đã bỏ qua bước kiểm tra lần hai tùy chọn trong cả 80 lượt thử.

[![So sánh và nguồn dữ liệu · Echo · Typeless · Wispr Flow](../Benchmarks/live.svg)](../Benchmarks/MacApps.md)

[So sánh và nguồn dữ liệu](../Benchmarks/MacApps.md) · [CSV · 80 lần thử](../Benchmarks/textedit.csv)

<a name="privacy"></a>

## Máy Mac này lưu những gì?

Sau khi thiết lập, quá trình nhận dạng giọng nói diễn ra trên máy. Lịch sử nhập bằng giọng nói và nhật ký văn bản chẩn đoán được lưu riêng và đều bật theo mặc định. Để hạn chế dữ liệu được lưu, hãy tắt cả **Keep Dictation History** trong Settings → Dictation và **Debug Mode** trong Settings → General → Advanced. Kiểm tra nội dung tệp trước khi chia sẻ.

## Nghe bản nháp bằng chính giọng của bạn

Thêm mô hình tổng hợp giọng nói. Trong **Voices → Create Voice**, hãy ghi âm hoặc nhập một đoạn thu rõ tiếng mà bạn có quyền sử dụng. Đặt tên cho giọng và nhập nguyên văn nội dung đã nói. Chọn giọng đó trong **Read Aloud**, nhập văn bản đã chỉnh sửa rồi nhấn phát.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="Tạo giọng nói từ bản ghi và lời thoại tương ứng"></p>

### Nghe bản nháp

![Giao diện tiếng Anh của Echo với dữ liệu mẫu](../../Docs/Showcase/workspace.png)

![Chọn giọng điệu khi đọc bằng Breeze](../Showcase/styles.png)

Với bản ghi dài, hãy dùng **Studio** để kiểm tra từng đoạn trước khi huấn luyện. Khi đã tải mô hình trò chuyện, bạn cũng có thể dùng giọng này để trò chuyện ngay trên máy.

[Tạo giọng nói từ bản ghi âm (tiếng Anh)](../Voices.md)

## Dành cho nhà phát triển

Ứng dụng Mac sử dụng SwiftUI. Bộ máy Python chạy trên thiết bị dùng MLX để chạy các mô hình giọng nói. Python SDK kết nối với bộ máy này.

[Biên dịch từ mã nguồn](../../Docs/BUILDING.md) · [Python SDK](../../SDK/Python/README.md) · [Đóng góp](../../CONTRIBUTING.md) · [Bảo mật](../../SECURITY.md)

## Giấy phép

Mã nguồn do Echo phát triển sử dụng [giấy phép MIT](https://github.com/iWeslie/Echo/blob/main/LICENSE). Các mô hình và thành phần đi kèm có [điều khoản riêng](../../Docs/Licenses/THIRD_PARTY.md). Trọng số của mô hình Breeze và diffq chỉ được dùng cho mục đích phi thương mại.
