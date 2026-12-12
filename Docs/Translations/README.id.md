<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="Ikon Echo dengan gelombang suara berlapis"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Dikte lokal untuk Mac dengan Apple silicon</strong><br>
  Tahan Fn dan bicara di tempat Anda mengetik. Lepaskan untuk selesai.
</p>
<p align="center">
  <a href="#setup">Unduh Echo</a> · <a href="#benchmarks">Latensi</a> · <a href="#privacy">Privasi</a> · <a href="../../Docs/BUILDING.md">Bangun dari kode sumber</a><br>
  <sub>macOS 27 atau lebih baru · Apple silicon · Pratinjau pengembang</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <strong>Bahasa Indonesia</strong> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![Gelombang di Echo bergerak mengikuti perubahan volume](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ Tonton tur antarmuka</a> · <a href="../../Docs/Showcase/echo.gif">Animasi Echo</a><br>
  <sub>Animasi ini menggunakan perender Metal milik aplikasi dengan simulasi tingkat volume. Tur antarmuka menggunakan data contoh.</sub>
</p>

## Gunakan dikte di aplikasi yang biasa Anda pakai

**Setelah model diunduh ke Mac, Anda bisa menggunakan dikte secara luring.** Mac Anda memproses pengenalan ucapan. Anda tidak memerlukan akun Echo, kunci API layanan cloud, atau langganan.

Letakkan kursor di kolom yang bisa diedit, lalu tahan **Fn**. Echo memasukkan teks langsung ke aplikasi Mac yang kompatibel tanpa menggunakan papan klip. Gelombang Echo mengikuti suara Anda dan memudar saat tombol dilepas.

![Ilustrasi dikte di surel dan obrolan](../../Docs/Showcase/in-apps.png)

*Ilustrasi dikte di surel dan obrolan*

### Riwayat dikte

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="Antarmuka Echo dalam bahasa Inggris dengan data contoh" width="100%">
</picture>

Beberapa editor memiliki cara tersendiri dalam menangani teks. Jika Echo gagal memasukkan teks, periksa pemberitahuan pemulihan di Dictation. Versi pratinjau ini belum mendukung kolom input yang dilindungi dan belum tentu kompatibel dengan semua aplikasi.

<a name="setup"></a>

## Dari pertama membuka Echo hingga mendiktekan kalimat pertama

Versi pratinjau ini masih dalam pengembangan aktif. Selama citra disk belum tersedia, ikuti [panduan membangun aplikasi dari kode sumber](../../Docs/BUILDING.md). Versi uji yang dibuat secara lokal menggunakan tanda tangan ad hoc dan belum melalui proses notarisasi Apple.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Setelah tersedia, unduh berkas citra disk untuk Apple silicon dari [Releases](https://github.com/iWeslie/Echo/releases). Seret Echo ke folder Applications, lalu buka aplikasinya. Paket aplikasi sudah menyertakan mesin pemrosesan suara dan runtime Python. Anda tidak perlu memasang Xcode, Homebrew, atau Python secara terpisah.

1. **Unduh model.** Untuk dikte, unduh Speech Recognition dan Voice Activity Detection terlebih dahulu. Unduhan awal memerlukan koneksi internet.
2. **Berikan izin akses.** Aktifkan Microphone, Input Monitoring, dan Accessibility di Privacy & Security pada macOS agar Echo bisa mendengar suara Anda, mendeteksi tombol Fn, dan memasukkan teks.
3. **Pilih bahasa.** Antarmuka awal menggunakan bahasa Inggris dan juga mendukung bahasa Mandarin dengan aksara sederhana. Bahasa pengenalan ucapan awal adalah bahasa Mandarin. Untuk bahasa Inggris, pilih Settings → Dictation → Recognition Language → English.
4. **Coba di TextEdit.** Buka dokumen kosong, tahan Fn, lalu ucapkan “Meet me at the west pier.” Lepaskan Fn dan periksa teks di posisi kursor.

![Bahasa pengenalan, waktu penyisipan, dan kosakata khusus](../../Docs/Showcase/recognition.png)

[Pengaturan dikte dan pemecahan masalah (bahasa Inggris)](../Dictation.md)

<a name="benchmarks"></a>

## Seberapa cepat dikte di Echo?

Di Mac M4, kami menguji 20 kalimat bahasa Mandarin dan 20 kalimat bahasa Inggris dengan suara sintetis. Tanpa menekan Return, median waktu dari simulasi pelepasan tombol Globe hingga teks di TextEdit berhenti berubah adalah 87 milidetik (P95 231 milidetik).

Dalam pengujian kedua, kami menekan Return begitu tombol Globe dilepas. Semua 40 kalimat masuk secara utuh, masing-masing diikuti tepat satu karakter baris baru.

Dalam setiap pengujian, 39 kalimat sama persis dengan hasil transkripsi akhir hingga ke setiap karakter. Pada satu kalimat bahasa Inggris yang tersisa, TextEdit hanya mengubah huruf pertama menjadi huruf kapital secara otomatis. Waktu untuk kalimat itu ikut dihitung dalam kedua pengujian. Aplikasi lain diuji secara terpisah. Karena penggunaan memori tinggi, Echo melewati pemeriksaan kedua yang bersifat opsional dalam seluruh 80 pengujian.

[![Perbandingan dan sumber · Echo · Typeless · Wispr Flow](../Benchmarks/live.svg)](../Benchmarks/MacApps.md)

[Perbandingan dan sumber](../Benchmarks/MacApps.md) · [CSV · 80 percobaan](../Benchmarks/textedit.csv)

<a name="privacy"></a>

## Apa yang tersimpan di Mac ini?

Setelah penyiapan, pengenalan ucapan berjalan di Mac. Riwayat dikte dan pencatatan teks diagnostik dikelola terpisah dan keduanya aktif secara default. Untuk membatasi penyimpanan, nonaktifkan **Keep Dictation History** di Settings → Dictation dan **Debug Mode** di Settings → General → Advanced. Periksa isi berkas sebelum membagikannya.

## Dengarkan draf dengan suara Anda sendiri

Tambahkan model sintesis suara. Di **Voices → Create Voice**, rekam atau impor klip suara jernih yang boleh Anda gunakan. Beri nama suara tersebut dan ketik persis apa yang diucapkan dalam rekaman. Pilih suara itu di **Read Aloud**, masukkan teks yang telah Anda revisi, lalu putar.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="Membuat suara dari rekaman dan transkripnya"></p>

### Dengarkan draf

![Antarmuka Echo dalam bahasa Inggris dengan data contoh](../../Docs/Showcase/workspace.png)

![Memilih nada baca di Breeze](../Showcase/styles.png)

Untuk rekaman panjang, gunakan **Studio** untuk meninjau tiap klip sebelum pelatihan. Setelah mengunduh model percakapan, Anda juga bisa menggunakan suara tersebut untuk mengobrol secara lokal.

[Membuat suara dari rekaman (bahasa Inggris)](../Voices.md)

## Untuk pengembang

Aplikasi Mac ini dibuat dengan SwiftUI. Mesin Python lokal menjalankan model suara dengan MLX. Python SDK terhubung ke mesin tersebut.

[Bangun dari kode sumber](../../Docs/BUILDING.md) · [Python SDK](../../SDK/Python/README.md) · [Cara berkontribusi](../../CONTRIBUTING.md) · [Keamanan](../../SECURITY.md)

## Lisensi

Kode milik Echo menggunakan [lisensi MIT](https://github.com/iWeslie/Echo/blob/main/LICENSE). Model dan komponen yang disertakan memiliki [ketentuan tersendiri](../../Docs/Licenses/THIRD_PARTY.md). Bobot model Breeze dan diffq hanya boleh digunakan untuk keperluan nonkomersial.
