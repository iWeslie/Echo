<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="여러 겹의 파형으로 된 Echo 아이콘"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Apple Silicon Mac에서 로컬로 실행되는 받아쓰기</strong><br>
  입력할 곳에서 Fn을 누른 채 말하세요. 키를 놓으면 끝납니다.
</p>
<p align="center">
  <a href="#setup">Echo 다운로드</a> · <a href="#benchmarks">입력 지연 시간</a> · <a href="#privacy">개인정보 보호</a> · <a href="../../Docs/BUILDING.md">소스에서 빌드하기</a><br>
  <sub>macOS 27 이상 · Apple Silicon · 개발자 미리 보기</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <strong>한국어</strong> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![음량에 따라 움직이는 Echo의 파형](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ 화면 둘러보기 영상 보기</a> · <a href="../../Docs/Showcase/echo.gif">Echo 애니메이션</a><br>
  <sub>애니메이션은 앱의 Metal 렌더러와 가상의 음량 데이터를 사용합니다. 화면 소개 영상에는 예시 데이터가 표시됩니다.</sub>
</p>

## 평소 쓰는 앱에서 바로 받아쓰기

**모델을 Mac에 다운로드하면 오프라인으로 받아쓸 수 있습니다.** 음성 인식은 Mac에서 처리합니다. Echo 계정이나 클라우드 API 키, 구독이 필요하지 않습니다.

편집할 수 있는 입력란에 커서를 놓고 **Fn** 키를 누른 채 말하세요. Echo는 클립보드를 사용하지 않고 호환되는 Mac 앱에 직접 글자를 입력합니다. Echo 파형이 목소리에 따라 움직이다가 키를 놓으면 서서히 사라집니다.

![메일과 채팅창에 받아쓰는 예시 그림](../../Docs/Showcase/in-apps.png)

*메일과 채팅창에 받아쓰는 예시 그림*

### 받아쓰기 기록

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="예시 데이터가 표시된 Echo의 영어 화면" width="100%">
</picture>

일부 편집기는 텍스트를 처리하는 방식이 다릅니다. 받아쓴 내용이 입력되지 않으면 Dictation의 복구 배너를 확인하세요. 이 미리 보기 버전에서는 보안 입력란을 지원하지 않으며 모든 앱과의 호환성을 보장하지 않습니다.

<a name="setup"></a>

## 처음 실행하고 한 문장 받아쓰기

이 미리 보기 버전은 현재 개발 중입니다. 디스크 이미지가 공개되기 전까지는 [소스 빌드 안내](../../Docs/BUILDING.md)를 참고하세요. 로컬 테스트 빌드는 임시 서명(ad hoc)을 사용하며 Apple의 공증을 받지 않았습니다.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Apple Silicon용 디스크 이미지가 공개되면 [Releases](https://github.com/iWeslie/Echo/releases)에서 다운로드하세요. Echo를 Applications 폴더로 드래그한 다음 여세요. 앱에 음성 엔진과 Python 런타임이 포함되어 있어 Xcode, Homebrew 또는 Python을 따로 설치할 필요가 없습니다.

1. **모델을 다운로드하세요.** 받아쓰기에는 우선 Speech Recognition과 Voice Activity Detection을 선택하세요. 처음 다운로드할 때는 인터넷 연결이 필요합니다.
2. **접근 권한을 허용하세요.** macOS의 Privacy & Security에서 Microphone, Input Monitoring, Accessibility를 켜세요. Echo가 목소리를 듣고 Fn 키를 감지해 글자를 입력하는 데 필요합니다.
3. **언어를 선택하세요.** 기본 화면 언어는 영어이며 중국어 간체도 지원합니다. 음성 인식의 기본 언어는 중국어입니다. 영어로 받아쓰려면 Settings → Dictation → Recognition Language → English를 선택하세요.
4. **TextEdit에서 시험해 보세요.** 빈 문서를 열고 Fn을 누른 채 “Meet me at the west pier.”라고 말하세요. Fn을 놓고 커서 위치에 입력된 내용을 확인하세요.

![인식 언어와 입력 시점, 사용자 단어 설정](../../Docs/Showcase/recognition.png)

[받아쓰기 설정 및 문제 해결 (영어)](../Dictation.md)

<a name="benchmarks"></a>

## 받아쓰기는 얼마나 빠른가요?

한 사람이 영어로 낭독한 음성 클립 73개를 사용했으며 전체 길이는 481초입니다. 예열 후 Parakeet의 클립당 전사 시간 중앙값은 118밀리초였습니다. 마이크 녹음, 모델 로드, 편집기에 텍스트를 입력하는 시간은 측정에서 제외했습니다.

[![기기 내 음성 인식 · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

파란색은 모델 처리 시간입니다. 보라색은 키를 놓은 뒤 텍스트가 마지막으로 바뀔 때까지 걸린 시간을 측정한 별도 연구입니다. 이 연구에는 Echo가 포함되지 않았습니다. [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[측정 방법 및 데이터](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## 다른 도구와 비교

오프라인으로 받아쓰고 직접 검토한 녹음으로 목소리를 만들려면 Echo가 적합합니다. 클라우드에서 작업하려면 [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow)를, 구형 Mac에서도 Homebrew로 설치해 로컬에서 받아쓰려면 [FluidVoice](https://github.com/altic-dev/FluidVoice)를 살펴보세요.

| 받아쓰기 서비스 | 오프라인 받아쓰기 |
|:---|:---|
| **Echo** | **모델을 다운로드한 후 오프라인 사용 가능** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Mac 기종과 언어에 따라 다름 |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | 인터넷 연결 필요 |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | 인터넷 연결 필요 |
| [Superwhisper](https://superwhisper.com/models) | 로컬 모델 선택 |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | 로컬 모델 선택 |

<a name="privacy"></a>

## 이 Mac에 무엇이 저장되나요?

설정을 마치면 음성 인식은 Mac에서 처리됩니다. 받아쓰기 내역과 진단용 텍스트 로그는 별도로 기록되며 기본적으로 둘 다 켜져 있습니다. 저장을 줄이려면 Settings → Dictation의 **Keep Dictation History** 와 Settings → General → Advanced의 **Debug Mode** 를 모두 끄세요. 파일을 공유하기 전에 내용을 확인하세요.

## 내 목소리로 초안 들어 보기

음성 합성 모델을 추가하세요. **Voices → Create Voice** 에서 사용 권한이 있는 깨끗한 음성을 녹음하거나 불러오세요. 목소리에 이름을 붙이고 녹음에서 말한 내용을 그대로 입력하세요. **Read Aloud** 에서 이 목소리를 선택한 뒤 수정한 글을 입력하고 재생하세요.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="녹음과 일치하는 텍스트로 음성 만들기"></p>

### 초안 듣기

![예시 데이터가 표시된 Echo의 영어 화면](../../Docs/Showcase/workspace.png)

긴 녹음은 **Studio** 에서 클립별로 검토한 뒤 학습에 사용할 수 있습니다. 대화 모델을 다운로드하면 같은 목소리로 Mac에서 대화할 수도 있습니다.

[녹음으로 목소리 만들기 (영어)](../Voices.md)

## 개발자용 정보

Mac 앱은 SwiftUI로 만들었습니다. 로컬 Python 엔진이 MLX로 음성 모델을 실행하며 Python SDK는 이 엔진에 연결됩니다.

[소스에서 빌드하기](../../Docs/BUILDING.md) · [Python SDK](../../SDK/Python/README.md) · [기여 방법](../../CONTRIBUTING.md) · [보안](../../SECURITY.md)

## 라이선스

Echo 자체 코드에는 [MIT 라이선스](https://github.com/iWeslie/Echo/blob/main/LICENSE)가 적용됩니다. 모델과 함께 제공되는 구성 요소에는 [별도 약관](../../Docs/Licenses/THIRD_PARTY.md)이 적용됩니다. Breeze 모델 가중치와 diffq는 비상업적 목적으로만 사용할 수 있습니다.
