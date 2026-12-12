<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="Ikona Echo z nakładającymi się falami dźwiękowymi"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Lokalne dyktowanie na Macach z układem Apple</strong><br>
  Przytrzymaj Fn. Dyktuj tam, gdzie zwykle piszesz. Puść klawisz, aby zakończyć.
</p>
<p align="center">
  <a href="#setup">Pobierz Echo</a> · <a href="#benchmarks">Opóźnienie</a> · <a href="#privacy">Prywatność</a> · <a href="../../Docs/BUILDING.md">Budowanie ze źródeł</a><br>
  <sub>macOS 27 lub nowszy · Układ Apple · Wersja testowa dla programistów</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <strong>Polski</strong> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![Fala w Echo reaguje na zmiany głośności głosu](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ Obejrzyj prezentację interfejsu</a> · <a href="../../Docs/Showcase/echo.gif">Echo w ruchu</a><br>
  <sub>Animację generuje wbudowany w aplikację mechanizm renderowania Metal na podstawie symulowanych poziomów głośności. Prezentacja interfejsu pokazuje przykładowe dane.</sub>
</p>

## Dyktuj w aplikacji, z której już korzystasz

**Po pobraniu modeli na Maca możesz dyktować bez internetu.** Mac rozpoznaje mowę lokalnie. Nie potrzebujesz konta Echo, klucza API do usługi w chmurze ani subskrypcji.

Ustaw kursor w polu tekstowym i przytrzymaj **Fn**. Echo wprowadza tekst bezpośrednio do zgodnych aplikacji na Macu, bez użycia schowka. Fala Echo reaguje na Twój głos i wygasa, gdy puszczasz klawisz.

![Przykład dyktowania wiadomości e-mail i tekstu na czacie](../../Docs/Showcase/in-apps.png)

*Przykład dyktowania wiadomości e-mail i tekstu na czacie*

### Historia dyktowania

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="Angielski interfejs Echo z przykładowymi danymi" width="100%">
</picture>

Niektóre edytory obsługują wpisywanie tekstu w nietypowy sposób. Jeśli Echo nie zdoła wstawić tekstu, sprawdź komunikat na stronie Dictation, żeby go odzyskać. Ta wersja nie obsługuje pól chronionych i nie gwarantuje zgodności ze wszystkimi aplikacjami.

<a name="setup"></a>

## Od pierwszego uruchomienia do pierwszego zdania

Prace nad wersją testową trwają. Do czasu publikacji obrazu dysku skorzystaj z [instrukcji budowania ze źródeł](../../Docs/BUILDING.md). Lokalne wersje testowe mają podpis ad hoc i nie przeszły notaryzacji Apple.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Gdy obraz dysku dla Maców z układem Apple pojawi się w sekcji [Releases](https://github.com/iWeslie/Echo/releases), pobierz go. Przeciągnij Echo do folderu Applications i otwórz aplikację. Pakiet zawiera silnik mowy i środowisko uruchomieniowe Pythona. Nie musisz instalować Xcode, Homebrew ani osobnej wersji Pythona.

1. **Pobierz modele.** Do dyktowania zacznij od Speech Recognition i Voice Activity Detection. Pierwsze pobranie wymaga połączenia z internetem.
2. **Przyznaj uprawnienia.** W sekcji Privacy & Security w macOS włącz dla Echo opcje Microphone, Input Monitoring i Accessibility. Dzięki nim aplikacja słyszy Twój głos, wykrywa naciśnięcie Fn i wstawia tekst.
3. **Wybierz język.** Interfejs jest domyślnie po angielsku. Dostępny jest też chiński uproszczony. Domyślnym językiem rozpoznawania mowy jest chiński. Aby dyktować po angielsku, wybierz Settings → Dictation → Recognition Language → English.
4. **Wypróbuj w TextEdit.** Otwórz pusty dokument, przytrzymaj Fn i powiedz “Meet me at the west pier.” Puść Fn i sprawdź tekst w miejscu, w którym był kursor.

![Język rozpoznawania, moment wstawiania tekstu i własne słowa](../../Docs/Showcase/recognition.png)

[Konfiguracja dyktowania i rozwiązywanie problemów (po angielsku)](../Dictation.md)

<a name="benchmarks"></a>

## Jak szybko działa dyktowanie?

73 fragmenty w języku angielskim przeczytane przez jedną osobę, łącznie 481 sekund. Po rozgrzaniu modelu Parakeet mediana czasu transkrypcji wyniosła 118 ms na fragment. Pomiar nie obejmuje nagrywania przez mikrofon, ładowania modelu ani wstawiania tekstu do edytora.

[![Rozpoznawanie mowy na urządzeniu · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

Kolor niebieski pokazuje czas pracy modelu. Fioletowy przedstawia osobny test czasu od zwolnienia klawisza do ostatniej zmiany tekstu. Test nie obejmował Echo. [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[Metoda i dane](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## Echo na tle innych aplikacji

Wybierz Echo, jeśli chcesz dyktować offline i tworzyć głos z samodzielnie sprawdzonych nagrań. Do pracy w chmurze wypróbuj [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow). Jeśli szukasz lokalnego dyktowania z instalacją przez Homebrew i obsługą starszych Maców, sprawdź [FluidVoice](https://github.com/altic-dev/FluidVoice).

| Usługa dyktowania | Dyktowanie offline |
|:---|:---|
| **Echo** | **Działa offline po pobraniu modelu** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Zależy od modelu Maca i języka |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | Wymaga połączenia z internetem |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | Wymaga połączenia z internetem |
| [Superwhisper](https://superwhisper.com/models) | Wybierz model lokalny |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | Wybierz model lokalny |

<a name="privacy"></a>

## Jakie dane pozostają na tym Macu?

Po zakończeniu konfiguracji rozpoznawanie mowy odbywa się lokalnie. Historia dyktowania i zapisywanie tekstu w dziennikach diagnostycznych to dwie niezależne funkcje, domyślnie włączone. Aby ograniczyć przechowywanie danych, wyłącz **Keep Dictation History** w Settings → Dictation oraz **Debug Mode** w Settings → General → Advanced. Sprawdź zawartość plików przed ich udostępnieniem.

## Posłuchaj szkicu czytanego Twoim głosem

Dodaj model syntezy mowy. W **Voices → Create Voice** nagraj lub zaimportuj wyraźny fragment mowy, do którego masz prawa. Nadaj głosowi nazwę i wpisz słowo w słowo treść nagrania. Wybierz głos w **Read Aloud**, wpisz poprawiony tekst i uruchom odtwarzanie.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="Tworzenie głosu z nagrania i jego transkrypcji"></p>

### Odsłuchaj wersję roboczą

![Angielski interfejs Echo z przykładowymi danymi](../../Docs/Showcase/workspace.png)

W przypadku dłuższych nagrań odsłuchaj poszczególne fragmenty w **Studio** przed rozpoczęciem treningu. Możesz też użyć tego głosu do lokalnej rozmowy z pobranym modelem językowym.

[Tworzenie głosu z nagrania (po angielsku)](../Voices.md)

## Dla programistów

Aplikacja na Maca korzysta ze SwiftUI. Lokalny silnik napisany w Pythonie uruchamia modele mowy za pomocą MLX. Z silnikiem można się połączyć przez SDK dla Pythona.

[Budowanie ze źródeł](../../Docs/BUILDING.md) · [SDK dla Pythona](../../SDK/Python/README.md) · [Współtworzenie projektu](../../CONTRIBUTING.md) · [Bezpieczeństwo](../../SECURITY.md)

## Licencja

Własny kod Echo jest dostępny na [licencji MIT](https://github.com/iWeslie/Echo/blob/main/LICENSE). Modele i dołączone komponenty podlegają [odrębnym warunkom](../../Docs/Licenses/THIRD_PARTY.md). Wagi modelu Breeze i biblioteka diffq podlegają ograniczeniom dotyczącym zastosowań komercyjnych.
