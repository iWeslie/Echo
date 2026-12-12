<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="Іконка Echo з кількома шарами звукових хвиль"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Локальне диктування на Mac із чипом Apple</strong><br>
  Утримуйте Fn. Диктуйте там, де зазвичай друкуєте. Щоб завершити, відпустіть клавішу.
</p>
<p align="center">
  <a href="#setup">Завантажити Echo</a> · <a href="#benchmarks">Затримка</a> · <a href="#privacy">Приватність</a> · <a href="../../Docs/BUILDING.md">Збирання з вихідного коду</a><br>
  <sub>macOS 27 або новіша · Чип Apple · Попередня версія для розробників</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <strong>Українська</strong> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![Звукова хвиля в Echo реагує на зміну гучності голосу](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ Переглянути огляд інтерфейсу</a> · <a href="../../Docs/Showcase/echo.gif">Echo в русі</a><br>
  <sub>Для анімації програма використовує власний засіб відтворення на Metal та імітацію рівня гучності. В огляді інтерфейсу показано демонстраційні дані.</sub>
</p>

## Диктуйте у звичній програмі

**Після завантаження моделей на Mac диктування працює без інтернету.** Mac розпізнає мовлення локально. Обліковий запис Echo, ключ хмарного API й передплата не потрібні.

Поставте курсор у поле введення й утримуйте **Fn**. Echo вводить текст безпосередньо в сумісні програми для Mac без використання буфера обміну. Хвиля Echo реагує на голос і плавно зникає, коли ви відпускаєте клавішу.

![Приклад диктування в листі й чаті](../../Docs/Showcase/in-apps.png)

*Приклад диктування в листі й чаті*

### Історія диктування

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="Англомовний інтерфейс Echo з демонстраційними даними" width="100%">
</picture>

Деякі редактори обробляють введення тексту інакше. Якщо Echo не вдалося вставити текст, знайдіть його в повідомленні на сторінці Dictation. Ця версія не підтримує захищені поля, а сумісність з усіма програмами не гарантовано.

<a name="setup"></a>

## Від першого запуску до першого речення

Цю версію активно розробляють. Поки образ диска ще не опубліковано, скористайтеся [інструкцією зі збирання з вихідного коду](../../Docs/BUILDING.md). Локальні тестові збірки мають підпис ad hoc і не пройшли нотаризацію Apple.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Коли образ диска для Mac із чипом Apple з’явиться в розділі [Releases](https://github.com/iWeslie/Echo/releases), завантажте його. Перетягніть Echo до папки Applications і відкрийте програму. Рушій обробки мовлення та середовище виконання Python уже в комплекті. Окремо встановлювати Xcode, Homebrew чи Python не потрібно.

1. **Завантажте моделі.** Для диктування почніть зі Speech Recognition та Voice Activity Detection. Для першого завантаження потрібне підключення до інтернету.
2. **Надайте доступ.** У розділі Privacy & Security в macOS надайте Echo дозволи Microphone, Input Monitoring і Accessibility. Вони дають змогу чути ваш голос, виявляти натискання Fn і вводити текст.
3. **Виберіть мову.** Стандартна мова інтерфейсу — англійська. Доступна також спрощена китайська. Початкова мова розпізнавання — китайська. Для англійської виберіть Settings → Dictation → Recognition Language → English.
4. **Спробуйте в TextEdit.** Відкрийте порожній документ, утримуйте Fn і скажіть “Meet me at the west pier.” Відпустіть Fn і перевірте текст у місці розташування курсора.

![Мова розпізнавання, час вставлення та власні слова](../../Docs/Showcase/recognition.png)

[Налаштування диктування й усунення проблем (англійською)](../Dictation.md)

<a name="benchmarks"></a>

## Як швидко працює диктування?

73 фрагменти англійською мовою у виконанні одного читця, загалом 481 секунда. Після прогрівання моделі Parakeet медіанний час розпізнавання одного фрагмента становив 118 мс. Вимірювання не охоплює запис із мікрофона, завантаження моделі в пам’ять і вставлення тексту в редактор.

[![Розпізнавання мовлення на пристрої · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

Синім показано час роботи моделі. Фіолетовим позначено окреме дослідження часу від відпускання клавіші до останньої зміни тексту. Echo у ньому не тестували. [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[Методика й дані](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## Порівняння Echo з іншими програмами

Виберіть Echo, щоб диктувати без інтернету та створювати голос із записів, які ви самі відбираєте. Для роботи в хмарі розгляньте [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow). Якщо потрібне локальне диктування зі встановленням через Homebrew і підтримкою старіших моделей Mac, зверніть увагу на [FluidVoice](https://github.com/altic-dev/FluidVoice).

| Сервіс диктування | Диктування без інтернету |
|:---|:---|
| **Echo** | **Працює без інтернету після завантаження моделі** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Залежить від моделі Mac і мови |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | Потрібне підключення до інтернету |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | Потрібне підключення до інтернету |
| [Superwhisper](https://superwhisper.com/models) | Вибрати локальну модель |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | Вибрати локальну модель |

<a name="privacy"></a>

## Які дані залишаються на цьому Mac?

Після налаштування мовлення розпізнається локально. Історію диктування й запис тексту до діагностичних журналів стандартно ввімкнено окремо. Щоб обмежити збереження даних, вимкніть **Keep Dictation History** в Settings → Dictation і **Debug Mode** в Settings → General → Advanced. Перевіряйте вміст файлів, перш ніж ділитися ними.

## Послухайте чернетку, озвучену вашим голосом

Додайте модель синтезу мовлення. У розділі **Voices → Create Voice** запишіть або імпортуйте чіткий фрагмент мовлення, який ви маєте право використовувати. Назвіть голос і введіть дослівний текст запису. Виберіть голос у **Read Aloud**, введіть відредагований текст і запустіть відтворення.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="Створення голосу за записом і його розшифруванням"></p>

### Прослухати чернетку

![Англомовний інтерфейс Echo з демонстраційними даними](../../Docs/Showcase/workspace.png)

Для довших записів прослухайте окремі фрагменти в **Studio** перед навчанням. Цей голос можна також використовувати в локальній розмові із завантаженою моделлю чату.

[Створення голосу із запису (англійською)](../Voices.md)

## Розробникам

Інтерфейс програми для Mac створено на SwiftUI. Локальний рушій на Python запускає мовленнєві моделі за допомогою MLX. До нього підключається Python SDK.

[Збирання з вихідного коду](../../Docs/BUILDING.md) · [Python SDK](../../SDK/Python/README.md) · [Участь у розробці](../../CONTRIBUTING.md) · [Безпека](../../SECURITY.md)

## Ліцензія

Власний код Echo поширюється за [ліцензією MIT](https://github.com/iWeslie/Echo/blob/main/LICENSE). Для моделей і компонентів у комплекті діють [окремі умови](../../Docs/Licenses/THIRD_PARTY.md). Для ваг моделі Breeze та бібліотеки diffq діють обмеження на комерційне використання.
