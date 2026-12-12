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

73 đoạn ghi âm tiếng Anh do cùng một người đọc, tổng cộng 481 giây. Sau khi làm nóng mô hình, thời gian chuyển giọng nói thành văn bản của Parakeet có trung vị là 118 mili giây mỗi đoạn. Phép đo không tính thời gian thu âm qua micrô, tải mô hình vào bộ nhớ hoặc chèn văn bản vào trình soạn thảo.

[![Nhận dạng giọng nói trên thiết bị · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

Biểu đồ xanh thể hiện thời gian xử lý của mô hình. Biểu đồ tím lấy từ một nghiên cứu riêng đo thời gian từ lúc nhả phím đến lần sửa văn bản cuối cùng. Nghiên cứu này không thử nghiệm Echo. [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[Phương pháp và dữ liệu](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## So sánh Echo với các lựa chọn khác

Chọn Echo nếu bạn muốn nhập bằng giọng nói khi ngoại tuyến và tạo giọng từ các bản ghi đã tự kiểm tra. Nếu muốn xử lý trên đám mây, hãy xem [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow). Nếu muốn nhập bằng giọng nói ngay trên máy Mac đời cũ và cài đặt qua Homebrew, hãy xem [FluidVoice](https://github.com/altic-dev/FluidVoice).

| Dịch vụ nhập liệu bằng giọng nói | Nhập bằng giọng nói khi ngoại tuyến |
|:---|:---|
| **Echo** | **Hoạt động ngoại tuyến sau khi tải mô hình** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Tùy thuộc vào mẫu máy Mac và ngôn ngữ |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | Cần kết nối internet |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | Cần kết nối internet |
| [Superwhisper](https://superwhisper.com/models) | Chọn mô hình cục bộ |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | Chọn mô hình cục bộ |

<a name="privacy"></a>

## Máy Mac này lưu những gì?

Sau khi thiết lập, quá trình nhận dạng giọng nói diễn ra trên máy. Lịch sử nhập bằng giọng nói và nhật ký văn bản chẩn đoán được lưu riêng và đều bật theo mặc định. Để hạn chế dữ liệu được lưu, hãy tắt cả **Keep Dictation History** trong Settings → Dictation và **Debug Mode** trong Settings → General → Advanced. Kiểm tra nội dung tệp trước khi chia sẻ.

## Nghe bản nháp bằng chính giọng của bạn

Thêm mô hình tổng hợp giọng nói. Trong **Voices → Create Voice**, hãy ghi âm hoặc nhập một đoạn thu rõ tiếng mà bạn có quyền sử dụng. Đặt tên cho giọng và nhập nguyên văn nội dung đã nói. Chọn giọng đó trong **Read Aloud**, nhập văn bản đã chỉnh sửa rồi nhấn phát.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="Tạo giọng nói từ bản ghi và lời thoại tương ứng"></p>

### Nghe bản nháp

![Giao diện tiếng Anh của Echo với dữ liệu mẫu](../../Docs/Showcase/workspace.png)

Với bản ghi dài, hãy dùng **Studio** để kiểm tra từng đoạn trước khi huấn luyện. Khi đã tải mô hình trò chuyện, bạn cũng có thể dùng giọng này để trò chuyện ngay trên máy.

[Tạo giọng nói từ bản ghi âm (tiếng Anh)](../Voices.md)

## Dành cho nhà phát triển

Ứng dụng Mac sử dụng SwiftUI. Bộ máy Python chạy trên thiết bị dùng MLX để chạy các mô hình giọng nói. Python SDK kết nối với bộ máy này.

[Biên dịch từ mã nguồn](../../Docs/BUILDING.md) · [Python SDK](../../SDK/Python/README.md) · [Đóng góp](../../CONTRIBUTING.md) · [Bảo mật](../../SECURITY.md)

## Giấy phép

Mã nguồn do Echo phát triển sử dụng [giấy phép MIT](https://github.com/iWeslie/Echo/blob/main/LICENSE). Các mô hình và thành phần đi kèm có [điều khoản riêng](../../Docs/Licenses/THIRD_PARTY.md). Trọng số của mô hình Breeze và diffq chỉ được dùng cho mục đích phi thương mại.
