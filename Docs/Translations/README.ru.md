<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="Значок Echo с несколькими звуковыми волнами"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Локальная диктовка на Mac с чипом Apple</strong><br>
  Удерживайте Fn. Диктуйте там, где обычно печатаете. Отпустите клавишу, чтобы закончить.
</p>
<p align="center">
  <a href="#setup">Скачать Echo</a> · <a href="#benchmarks">Задержка</a> · <a href="#privacy">Конфиденциальность</a> · <a href="../../Docs/BUILDING.md">Сборка из исходного кода</a><br>
  <sub>macOS 27 или новее · Чип Apple · Предварительная версия для разработчиков</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <strong>Русский</strong> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![Звуковая волна в Echo меняется в зависимости от громкости голоса](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ Посмотреть обзор интерфейса</a> · <a href="../../Docs/Showcase/echo.gif">Echo в движении</a><br>
  <sub>Волна в анимации отрисована самим приложением через Metal с имитацией уровня громкости. В обзоре интерфейса использованы демонстрационные данные.</sub>
</p>

## Диктуйте в привычном приложении

**После загрузки моделей на Mac диктовка работает без интернета.** Mac распознаёт речь локально. Учётная запись Echo, ключ облачного API и подписка не нужны.

Поставьте курсор в поле ввода и удерживайте **Fn**. Echo вводит текст прямо в совместимые приложения для Mac, не задействуя буфер обмена. Волна Echo реагирует на голос и плавно исчезает, когда вы отпускаете клавишу.

![Пример диктовки в письме и чате](../../Docs/Showcase/in-apps.png)

*Пример диктовки в письме и чате*

### История диктовки

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="Английский интерфейс Echo с демонстрационными данными" width="100%">
</picture>

В некоторых редакторах ввод текста устроен иначе. Если Echo не удалось вставить текст, его можно найти в уведомлении на странице Dictation. Эта версия не поддерживает защищённые поля, а совместимость со всеми приложениями не гарантируется.

<a name="setup"></a>

## От первого запуска до первой фразы

Эта версия в активной разработке. Пока образ диска не опубликован, воспользуйтесь [инструкцией по сборке из исходного кода](../../Docs/BUILDING.md). Локальные тестовые сборки подписаны методом ad hoc и не прошли нотариальную проверку Apple.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Когда образ диска для Mac с чипом Apple появится в разделе [Releases](https://github.com/iWeslie/Echo/releases), скачайте его. Перетащите Echo в папку Applications и откройте приложение. Речевой движок и среда выполнения Python уже входят в комплект. Устанавливать Xcode, Homebrew или Python отдельно не нужно.

1. **Загрузите модели.** Для диктовки начните со Speech Recognition и Voice Activity Detection. Для первой загрузки нужен интернет.
2. **Предоставьте доступ.** В разделе Privacy & Security в macOS включите для Echo разрешения Microphone, Input Monitoring и Accessibility. Они нужны, чтобы слышать ваш голос, отслеживать нажатие Fn и вводить текст.
3. **Выберите язык.** По умолчанию интерфейс на английском, также доступен упрощённый китайский. Исходный язык распознавания — китайский. Для английского выберите Settings → Dictation → Recognition Language → English.
4. **Попробуйте в TextEdit.** Откройте пустой документ, удерживайте Fn и произнесите “Meet me at the west pier.” Отпустите Fn и проверьте текст в месте установки курсора.

![Язык распознавания, момент вставки и пользовательский словарь](../../Docs/Showcase/recognition.png)

[Настройка диктовки и устранение неполадок (на английском)](../Dictation.md)

<a name="benchmarks"></a>

## Как быстро работает диктовка?

73 фрагмента на английском в исполнении одного чтеца, всего 481 секунда. После прогрева медианное время расшифровки одного фрагмента моделью Parakeet составило 118 мс. Замер не включает запись с микрофона, загрузку модели и вставку текста в редактор.

[![Распознавание речи на устройстве · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

Синим показано время работы модели. Фиолетовым — результаты отдельного замера от отпускания клавиши до последней правки текста. Echo в этом исследовании не участвовал. [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[Методика и данные](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## Сравнение Echo с другими приложениями

Echo подойдёт для диктовки без интернета и создания голоса из записей, которые вы сами отбираете. Для работы в облаке присмотритесь к [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow). Если вам нужна локальная диктовка с установкой через Homebrew и поддержкой более ранних моделей Mac, посмотрите [FluidVoice](https://github.com/altic-dev/FluidVoice).

| Сервис диктовки | Диктовка без интернета |
|:---|:---|
| **Echo** | **Работает без интернета после загрузки модели** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Зависит от модели Mac и языка |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | Требуется интернет |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | Требуется интернет |
| [Superwhisper](https://superwhisper.com/models) | Выбрать локальную модель |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | Выбрать локальную модель |

<a name="privacy"></a>

## Какие данные остаются на этом Mac?

После настройки речь распознаётся локально. История диктовки и запись текста в диагностические журналы включены по умолчанию и управляются отдельно. Чтобы ограничить сохранение данных, отключите **Keep Dictation History** в Settings → Dictation и **Debug Mode** в Settings → General → Advanced. Проверяйте содержимое файлов, прежде чем отправлять их кому-либо.

## Прослушайте черновик своим голосом

Добавьте модель синтеза речи. В разделе **Voices → Create Voice** запишите или импортируйте чистый фрагмент речи, который вы вправе использовать. Дайте голосу имя и введите дословную расшифровку. Выберите голос в **Read Aloud**, введите отредактированный текст и запустите воспроизведение.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="Создание голоса по записи и её расшифровке"></p>

### Прослушать черновик

![Английский интерфейс Echo с демонстрационными данными](../../Docs/Showcase/workspace.png)

Если запись длинная, прослушайте отдельные фрагменты в **Studio** перед обучением. Этот же голос можно использовать для локального диалога с загруженной чат-моделью.

[Создание голоса из записи (на английском)](../Voices.md)

## Разработчикам

Приложение для Mac написано на SwiftUI. Локальный движок на Python запускает речевые модели с помощью MLX. К нему подключается Python SDK.

[Сборка из исходного кода](../../Docs/BUILDING.md) · [Python SDK](../../SDK/Python/README.md) · [Участие в разработке](../../CONTRIBUTING.md) · [Безопасность](../../SECURITY.md)

## Лицензия

Собственный код Echo распространяется по [лицензии MIT](https://github.com/iWeslie/Echo/blob/main/LICENSE). Для моделей и компонентов в комплекте действуют [отдельные условия](../../Docs/Licenses/THIRD_PARTY.md). Для весов Breeze и библиотеки diffq действуют ограничения на коммерческое использование.
