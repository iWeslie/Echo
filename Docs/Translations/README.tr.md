<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="Echo’nun üst üste binen ses dalgalarından oluşan simgesi"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Apple çipli Mac’lerde yerel dikte</strong><br>
  Fn tuşunu basılı tutun. Yazı yazdığınız yerde konuşun. Bitirmek için tuşu bırakın.
</p>
<p align="center">
  <a href="#setup">Echo’yu indirin</a> · <a href="#benchmarks">Gecikme</a> · <a href="#privacy">Gizlilik</a> · <a href="../../Docs/BUILDING.md">Kaynaktan derleme</a><br>
  <sub>macOS 27 veya üzeri · Apple çipi · Geliştiriciler için önizleme</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <strong>Türkçe</strong> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![Echo’daki dalga biçimi sesinizin şiddetine göre değişir](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ Arayüz tanıtımını izleyin</a> · <a href="../../Docs/Showcase/echo.gif">Echo animasyonu</a><br>
  <sub>Animasyon, uygulamanın Metal tabanlı çizim motoruyla benzetilmiş ses düzeyleri kullanılarak oluşturuldu. Arayüz tanıtımında örnek veriler gösteriliyor.</sub>
</p>

## Her zaman kullandığınız uygulamada dikte edin

**Modelleri Mac’inize indirdikten sonra çevrimdışı dikte edebilirsiniz.** Konuşmayı Mac’iniz tanır. Echo hesabı, bulut hizmeti için API anahtarı veya abonelik gerekmez.

İmleci düzenlenebilir bir metin alanına getirin ve **Fn** tuşunu basılı tutun. Echo, panoyu kullanmadan metni doğrudan uyumlu Mac uygulamalarına yazar. Echo dalgası sesinize göre hareket eder ve tuşu bıraktığınızda yavaşça kaybolur.

![E-posta ve sohbet alanlarında dikte örneği](../../Docs/Showcase/in-apps.png)

*E-posta ve sohbet alanlarında dikte örneği*

### Dikte geçmişi

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="Örnek verilerle Echo’nun İngilizce arayüzü" width="100%">
</picture>

Bazı özel düzenleyiciler metin girişini farklı işler. Echo metni ekleyemezse Dictation sayfasındaki kurtarma bildirimine bakın. Bu önizleme korumalı alanları desteklemez ve her uygulamayla uyumluluk garantisi vermez.

<a name="setup"></a>

## İlk açılıştan ilk cümlenize

Bu önizleme sürümü üzerinde geliştirme çalışmaları sürüyor. Disk kalıbı yayımlanana kadar [kaynaktan derleme kılavuzunu](../../Docs/BUILDING.md) izleyin. Yerel test sürümleri ad hoc imzalıdır ve Apple’ın noter onayından geçmemiştir.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Apple çipli Mac’ler için disk kalıbı yayımlandığında [Releases](https://github.com/iWeslie/Echo/releases) bölümünden indirin. Echo’yu Applications klasörüne sürükleyip açın. Konuşma motoru ve Python çalışma ortamı uygulamaya dahildir. Xcode, Homebrew veya Python’ı ayrıca yüklemeniz gerekmez.

1. **Modelleri indirin.** Dikte için önce Speech Recognition ve Voice Activity Detection modellerini indirin. İlk indirme için internet bağlantısı gerekir.
2. **Erişim izni verin.** macOS’te Privacy & Security bölümünden Echo için Microphone, Input Monitoring ve Accessibility izinlerini açın. Böylece Echo sesinizi duyar, Fn tuşuna bastığınızı algılar ve metni ekler.
3. **Dil seçin.** Arayüz varsayılan olarak İngilizce açılır ve Basitleştirilmiş Çinceyi de destekler. Konuşma tanıma dili başlangıçta Çincedir. İngilizce için Settings → Dictation → Recognition Language → English yolunu izleyin.
4. **TextEdit’te deneyin.** Boş bir belge açın, Fn tuşunu basılı tutun ve “Meet me at the west pier.” deyin. Fn tuşunu bırakıp imlecin olduğu yerdeki metni kontrol edin.

![Tanıma dili, metin ekleme zamanı ve özel sözcükler](../../Docs/Showcase/recognition.png)

[Dikte ayarları ve sorun giderme (İngilizce)](../Dictation.md)

<a name="benchmarks"></a>

## Dikte ne kadar hızlı?

Aynı kişinin İngilizce okuduğu 73 ses kaydı toplam 481 saniye sürdü. Isınma sonrasında Parakeet’in kayıt başına metne dönüştürme süresinin medyanı 118 ms idi. Ölçüme mikrofondan ses alma, modeli yükleme ve metni düzenleyiciye ekleme süreleri dahil değildir.

[![Cihazda konuşma tanıma · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

Mavi grafik modelin işlem süresini gösterir. Mor grafik, tuşu bırakma ile son metin değişikliği arasındaki süreyi ölçen ayrı bir çalışmaya aittir. Bu çalışmada Echo yer almamıştır. [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[Yöntem ve veriler](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## Echo ve diğer seçenekler

Çevrimdışı dikte etmek ve gözden geçirdiğiniz kayıtlardan bir ses oluşturmak için Echo’yu seçin. Bulut tabanlı bir çözüm için [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) uygulamasına bakın. Homebrew ile kurulabilen ve eski Mac’leri de destekleyen yerel bir dikte aracı arıyorsanız [FluidVoice](https://github.com/altic-dev/FluidVoice) uygulamasını inceleyin.

| Dikte hizmeti | Çevrimdışı dikte |
|:---|:---|
| **Echo** | **Model indirildikten sonra çevrimdışı çalışır** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Mac modeline ve dile bağlıdır |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | İnternet bağlantısı gerekir |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | İnternet bağlantısı gerekir |
| [Superwhisper](https://superwhisper.com/models) | Yerel bir model seçin |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | Yerel bir model seçin |

<a name="privacy"></a>

## Hangi veriler bu Mac’te kalır?

Kurulumdan sonra konuşma tanıma Mac’inizde çalışır. Dikte geçmişi ile tanılama günlüklerine metin kaydetme birbirinden bağımsızdır ve ikisi de varsayılan olarak açıktır. Daha az veri saklamak için Settings → Dictation altında **Keep Dictation History** ve Settings → General → Advanced altında **Debug Mode** seçeneklerini kapatın. Dosyaları paylaşmadan önce içeriklerini kontrol edin.

## Taslağınızı kendi sesinizden dinleyin

Bir konuşma sentezi modeli ekleyin. **Voices → Create Voice** bölümünde net bir ses kaydı yapın veya kullanma izniniz olan bir kaydı içe aktarın. Sese bir ad verin ve kayıtta söylenenleri kelimesi kelimesine yazın. **Read Aloud** bölümünde sesi seçin, düzenlediğiniz metni girin ve oynatın.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="Bir kayıt ve dökümünden ses oluşturma"></p>

### Taslağı dinleyin

![Örnek verilerle Echo’nun İngilizce arayüzü](../../Docs/Showcase/workspace.png)

Uzun kayıtlarda eğitimden önce **Studio** ile her bir bölümü gözden geçirin. İndirdiğiniz bir sohbet modeliyle Mac’inizde konuşurken de bu sesi kullanabilirsiniz.

[Kayıttan ses oluşturma (İngilizce)](../Voices.md)

## Geliştiriciler için

Mac uygulamasının arayüzü SwiftUI ile oluşturuldu. Yerel Python motoru konuşma modellerini MLX ile çalıştırır. Python SDK’sı bu motora bağlanır.

[Kaynaktan derleme](../../Docs/BUILDING.md) · [Python SDK’sı](../../SDK/Python/README.md) · [Katkıda bulunma](../../CONTRIBUTING.md) · [Güvenlik](../../SECURITY.md)

## Lisans

Echo’nun kendi kodu [MIT lisansı](https://github.com/iWeslie/Echo/blob/main/LICENSE) kapsamındadır. Modeller ve uygulamayla gelen bileşenler için [ayrı koşullar](../../Docs/Licenses/THIRD_PARTY.md) geçerlidir. Breeze modelinin ağırlıkları ile diffq için ticari kullanım kısıtlamaları vardır.
