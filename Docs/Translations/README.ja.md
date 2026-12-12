<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="波形を重ねたEchoのアイコン"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Appleシリコン搭載Macのためのローカル音声入力</strong><br>
  Fnを押したまま、入力したい場所で話します。キーを離せば完了です。
</p>
<p align="center">
  <a href="#setup">Echoを入手</a> · <a href="#benchmarks">入力の遅延</a> · <a href="#privacy">プライバシー</a> · <a href="../../Docs/BUILDING.md">ソースからビルド</a><br>
  <sub>macOS 27以降 · Appleシリコン · 開発者向けプレビュー</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <strong>日本語</strong> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![音量に合わせて動くEchoの波形](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ 画面の紹介動画を見る</a> · <a href="../../Docs/Showcase/echo.gif">Echo のアニメーション</a><br>
  <sub>アニメーションは模擬音量データを使い、アプリのMetalレンダラーで描画しています。紹介動画はサンプルデータを使用しています。</sub>
</p>

## いつものアプリで音声入力

**モデルをMacにダウンロードすれば、オフラインで音声入力できます。** 音声認識はMac上で行われます。Echoのアカウント、クラウドのAPIキー、サブスクリプションは不要です。

入力欄にカーソルを置き、**Fn** キーを押したまま話します。Echoはクリップボードを使わず、対応するMacアプリに直接文字を入力します。Echoの波形は声に合わせて動き、キーを離すと徐々に消えます。

![メールとチャットに音声で入力するイメージ](../../Docs/Showcase/in-apps.png)

*メールとチャットに音声で入力するイメージ*

### 音声入力の履歴

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="サンプルデータを表示したEchoの英語画面" width="100%">
</picture>

独自の入力処理を使うエディタもあります。文字が入力されなかった場合は、Dictationの復元用バナーを確認してください。このプレビューではパスワードなどの保護された入力欄は対象外で、すべてのアプリでの動作は保証していません。

<a name="setup"></a>

## 初回起動から最初の一文まで

このプレビューは開発中です。ディスクイメージの公開までは、[ソースからのビルド手順](../../Docs/BUILDING.md) を参照してください。ローカルのテストビルドはアドホック署名を使用しており、Appleの公証は受けていません。

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Appleシリコン向けディスクイメージが公開されたら、[Releases](https://github.com/iWeslie/Echo/releases) からダウンロードしてください。EchoをApplicationsにドラッグして開きます。音声エンジンとPythonランタイムはアプリに含まれるため、XcodeやHomebrew、Pythonを別途インストールする必要はありません。

1. **モデルをダウンロードします。** 音声入力には、まずSpeech RecognitionとVoice Activity Detectionを選びます。初回のダウンロードにはインターネット接続が必要です。
2. **アクセスを許可します。** macOSのPrivacy & SecurityでMicrophone、Input Monitoring、Accessibilityを有効にします。これでEchoが音声を取り込み、Fnの操作を検出して文字を入力できます。
3. **言語を選びます。** 初期の表示言語は英語で、簡体字中国語にも対応しています。音声認識の初期設定は中国語です。英語で入力するには、Settings → Dictation → Recognition Language → English を選びます。
4. **TextEditで試します。** 空の書類を開き、Fnを押しながら “Meet me at the west pier.” と話します。Fnを離し、カーソルの位置に入力された文字を確認します。

![認識言語、入力のタイミング、カスタム単語の設定](../../Docs/Showcase/recognition.png)

[音声入力の設定とトラブルシューティング (英語)](../Dictation.md)

<a name="benchmarks"></a>

## 音声入力の速さは？

M4 搭載の Mac で、中国語と英語の合成音声を各 20 文使いました。Return キーを押さず、地球儀キーを離す操作をシミュレートしてから「テキストエディット」の文字が変化しなくなるまでの時間を測ると、中央値は 87 ミリ秒、95 パーセンタイルは 231 ミリ秒でした。

別のテストでは地球儀キーを離した直後に Return キーを押しました。40 文すべてが欠けることなく入力され、各文の末尾に改行が 1 つずつ入りました。

どちらのテストでも、39 文は最終認識結果と一字一句一致しました。残る英語の 1 文は「テキストエディット」が文頭の文字を自動で大文字にしただけです。両方のテストでこの 1 文も計測に含めました。他のアプリの数値はそれぞれ別のテストで測定されたものです。メモリ負荷が高かったため、全80回でオプションの再認識を省略しました。

[![比較方法と出典 · Echo · Typeless · Wispr Flow](../Benchmarks/live.svg)](../Benchmarks/MacApps.md)

[比較方法と出典](../Benchmarks/MacApps.md) · [CSV · 全 80 回](../Benchmarks/textedit.csv)

<a name="privacy"></a>

## このMacに保存されるもの

設定後の音声認識はMac上で行われます。音声入力の履歴と診断用のテキストログは別々に記録され、初期設定ではどちらも有効です。記録を抑えるには、Settings → Dictation の **Keep Dictation History** と、Settings → General → Advanced の **Debug Mode** を両方オフにします。ファイルを共有する前に内容を確認してください。

## 下書きを自分の声で聞く

音声合成モデルを追加します。**Voices → Create Voice** で、使用許可のある明瞭な音声を録音または読み込みます。声に名前を付け、録音の内容を一言一句そのまま入力します。**Read Aloud** でその声を選び、修正した文章を入力して再生します。

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="録音とその書き起こしから声を作成"></p>

### 下書きを読み上げる

![サンプルデータを表示したEchoの英語画面](../../Docs/Showcase/workspace.png)

![Breeze で読み上げの感情を選択](../Showcase/styles.png)

長い録音は **Studio** でクリップごとに確認してから学習に使えます。チャットモデルをダウンロードすれば、その声でMac上のモデルと会話することもできます。

[録音から声を作る (英語)](../Voices.md)

## 開発者向け情報

Macアプリの画面はSwiftUIで構築しています。ローカルのPythonエンジンはMLXで音声モデルを実行し、Python SDKはこのエンジンに接続します。

[ソースからビルド](../../Docs/BUILDING.md) · [Python SDK](../../SDK/Python/README.md) · [開発への参加](../../CONTRIBUTING.md) · [セキュリティ](../../SECURITY.md)

## ライセンス

Echo独自のコードには [MITライセンス](https://github.com/iWeslie/Echo/blob/main/LICENSE) が適用されます。モデルと同梱コンポーネントには [個別の利用条件](../../Docs/Licenses/THIRD_PARTY.md) があります。Breezeのモデルの重みとdiffqは非商用利用に限られます。
