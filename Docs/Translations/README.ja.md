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

同じ人が英語で朗読した音声73件、合計481秒を使用しました。ウォームアップ後のParakeetの文字起こし時間は、各クリップの中央値が118ミリ秒でした。マイクでの録音、モデルの読み込み、エディタへのテキスト挿入にかかる時間は含みません。

[![デバイス上での音声認識 · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

青はモデルが音声を処理する時間です。紫はキーを離してから最後の文字が反映されるまでを測った別の調査で、Echo は対象に含まれていません。 [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[測定方法とデータ](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## 他のツールとの比較

オフラインで音声入力し、自分で確認した録音から声を作るならEchoが向いています。クラウドで処理するなら [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow)、旧機種のMacにも対応し、Homebrewでインストールできるローカル音声入力なら [FluidVoice](https://github.com/altic-dev/FluidVoice) もご覧ください。

| 音声入力サービス | オフライン音声入力 |
|:---|:---|
| **Echo** | **モデルのダウンロード後はオフラインで利用可能** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Macの機種と言語によって異なる |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | インターネット接続が必要 |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | インターネット接続が必要 |
| [Superwhisper](https://superwhisper.com/models) | ローカルモデルを選択 |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | ローカルモデルを選択 |

<a name="privacy"></a>

## このMacに保存されるもの

設定後の音声認識はMac上で行われます。音声入力の履歴と診断用のテキストログは別々に記録され、初期設定ではどちらも有効です。記録を抑えるには、Settings → Dictation の **Keep Dictation History** と、Settings → General → Advanced の **Debug Mode** を両方オフにします。ファイルを共有する前に内容を確認してください。

## 下書きを自分の声で聞く

音声合成モデルを追加します。**Voices → Create Voice** で、使用許可のある明瞭な音声を録音または読み込みます。声に名前を付け、録音の内容を一言一句そのまま入力します。**Read Aloud** でその声を選び、修正した文章を入力して再生します。

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="録音とその書き起こしから声を作成"></p>

### 下書きを読み上げる

![サンプルデータを表示したEchoの英語画面](../../Docs/Showcase/workspace.png)

長い録音は **Studio** でクリップごとに確認してから学習に使えます。チャットモデルをダウンロードすれば、その声でMac上のモデルと会話することもできます。

[録音から声を作る (英語)](../Voices.md)

## 開発者向け情報

Macアプリの画面はSwiftUIで構築しています。ローカルのPythonエンジンはMLXで音声モデルを実行し、Python SDKはこのエンジンに接続します。

[ソースからビルド](../../Docs/BUILDING.md) · [Python SDK](../../SDK/Python/README.md) · [開発への参加](../../CONTRIBUTING.md) · [セキュリティ](../../SECURITY.md)

## ライセンス

Echo独自のコードには [MITライセンス](https://github.com/iWeslie/Echo/blob/main/LICENSE) が適用されます。モデルと同梱コンポーネントには [個別の利用条件](../../Docs/Licenses/THIRD_PARTY.md) があります。Breezeのモデルの重みとdiffqは非商用利用に限られます。
