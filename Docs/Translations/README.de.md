<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="Echo-Symbol mit übereinanderliegenden Wellen"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Lokales Diktieren auf Macs mit Apple Chip</strong><br>
  Halte Fn gedrückt. Sprich dort, wo du schreibst. Lass die Taste zum Beenden los.
</p>
<p align="center">
  <a href="#setup">Echo herunterladen</a> · <a href="#benchmarks">Latenz</a> · <a href="#privacy">Datenschutz</a> · <a href="../../Docs/BUILDING.md">Aus dem Quellcode bauen</a><br>
  <sub>macOS 27 oder neuer · Apple Chip · Entwicklervorschau</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <strong>Deutsch</strong> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![Die Wellenform von Echo reagiert auf Änderungen der Lautstärke](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ Rundgang durch die Oberfläche ansehen</a> · <a href="../../Docs/Showcase/echo.gif">Echo in Bewegung</a><br>
  <sub>Die Animation nutzt den Metal-Renderer der App mit simulierten Lautstärkepegeln. Der Rundgang zeigt die Oberfläche mit Beispieldaten.</sub>
</p>

## Diktiere in der App, die du bereits verwendest

**Sobald die Modelle auf deinem Mac sind, kannst du offline diktieren.** Dein Mac übernimmt die Spracherkennung. Du brauchst weder ein Echo-Konto noch einen API-Schlüssel für einen Cloud-Dienst oder ein Abo.

Setze den Cursor in ein bearbeitbares Textfeld und halte **Fn** gedrückt. Echo schreibt direkt in kompatible Mac-Apps, ohne die Zwischenablage zu verwenden. Die Wellenform folgt deiner Stimme und verblasst, wenn du die Taste loslässt.

![Illustration mit diktierten Entwürfen für E-Mail und Chat](../../Docs/Showcase/in-apps.png)

*Illustration mit diktierten Entwürfen für E-Mail und Chat*

### Diktatverlauf

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="Englische Benutzeroberfläche von Echo mit Beispieldaten" width="100%">
</picture>

Einige Editoren verarbeiten Text auf eigene Weise. Kann Echo das Ergebnis nicht einfügen, findest du unter Dictation einen Hinweis zur Wiederherstellung. Diese Vorschau unterstützt keine geschützten Eingabefelder und bietet keine Garantie für die Kompatibilität mit allen Apps.

<a name="setup"></a>

## Vom ersten Start bis zum ersten Satz

Diese Vorschau wird aktiv weiterentwickelt. Bis ein Image verfügbar ist, folge der [Anleitung zum Bauen aus dem Quellcode](../../Docs/BUILDING.md). Lokale Testversionen sind ad hoc signiert und von Apple nicht notarisiert.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Lade das Image für Macs mit Apple Chip unter [Releases](https://github.com/iWeslie/Echo/releases) herunter, sobald es verfügbar ist. Ziehe Echo in den Ordner „Programme“ und öffne die App. Das Paket enthält die Sprach-Engine und die Python-Laufzeitumgebung. Du musst weder Xcode noch Homebrew oder Python separat installieren.

1. **Lade die Modelle herunter.** Beginne zum Diktieren mit Speech Recognition und Voice Activity Detection. Für den ersten Download brauchst du eine Internetverbindung.
2. **Erteile die Berechtigungen.** Aktiviere in macOS unter „Datenschutz & Sicherheit“ den Zugriff auf Mikrofon, Eingabeüberwachung und Bedienungshilfen. So kann Echo dich hören, die Fn-Taste erkennen und Text einfügen.
3. **Wähle eine Sprache.** Die Oberfläche startet auf Englisch und ist auch auf vereinfachtem Chinesisch verfügbar. Die Spracherkennung ist zunächst auf Chinesisch eingestellt. Für Englisch wähle Settings → Dictation → Recognition Language → English.
4. **Probiere es in TextEdit aus.** Öffne ein leeres Dokument, halte Fn gedrückt und sage “Meet me at the west pier.” Lass Fn los und prüfe den Text an der Cursorposition.

![Erkennungssprache, Einfügemodus und eigene Wörter](../../Docs/Showcase/recognition.png)

[Diktieren und Probleme beheben (Englisch)](../Dictation.md)

<a name="benchmarks"></a>

## Wie schnell ist die Diktierfunktion?

73 englische Audioclips von derselben vorlesenden Person, insgesamt 481 Sekunden. Nach dem Aufwärmen lag die Transkriptionszeit von Parakeet im Median bei 118 ms pro Clip. Die Messung schließt die Mikrofonaufnahme, das Laden des Modells und das Einfügen im Editor aus.

[![Spracherkennung auf dem Gerät · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

Blau zeigt die Rechenzeit der Modelle. Violett zeigt eine separate Messung vom Loslassen der Taste bis zur letzten Textänderung. Echo war an diesem Test nicht beteiligt. [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[Methode und Daten](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## Echo im Vergleich

Mit Echo kannst du offline diktieren und aus selbst geprüften Aufnahmen eine Stimme erstellen. Für die Arbeit in der Cloud gibt es [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow). Wenn du lokal diktieren und die App über Homebrew installieren möchtest, unterstützt [FluidVoice](https://github.com/altic-dev/FluidVoice) auch ältere Macs.

| Diktierdienst | Offline diktieren |
|:---|:---|
| **Echo** | **Nach dem Modelldownload offline nutzbar** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Abhängig von Mac-Modell und Sprache |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | Internetverbindung erforderlich |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | Internetverbindung erforderlich |
| [Superwhisper](https://superwhisper.com/models) | Lokales Modell auswählen |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | Lokales Modell auswählen |

<a name="privacy"></a>

## Welche Daten bleiben auf diesem Mac?

Nach der Einrichtung läuft die Spracherkennung lokal. Der Diktatverlauf und die Aufzeichnung von Text in Diagnoseprotokollen sind getrennte Funktionen. Beide sind standardmäßig aktiviert. Um weniger Daten zu speichern, deaktiviere **Keep Dictation History** unter Settings → Dictation und **Debug Mode** unter Settings → General → Advanced. Prüfe alle Dateien, bevor du sie weitergibst.

## Hör dir deinen Entwurf mit deiner eigenen Stimme an

Füge ein Modell für die Sprachsynthese hinzu. Nimm unter **Voices → Create Voice** eine klare Sprachprobe auf oder importiere eine Aufnahme, die du verwenden darfst. Gib der Stimme einen Namen und schreibe den genauen Wortlaut der Aufnahme auf. Wähle die Stimme unter **Read Aloud**, gib deinen überarbeiteten Text ein und starte die Wiedergabe.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="Eine Stimme aus einer Aufnahme und dem zugehörigen Text erstellen"></p>

### Den Entwurf vorlesen lassen

![Englische Benutzeroberfläche von Echo mit Beispieldaten](../../Docs/Showcase/workspace.png)

Bei längeren Aufnahmen kannst du unter **Studio** die einzelnen Ausschnitte vor dem Training prüfen. Du kannst die Stimme auch für ein lokales Gespräch mit einem heruntergeladenen Chatmodell verwenden.

[Eine Stimme aus einer Aufnahme erstellen (Englisch)](../Voices.md)

## Für Entwickler

Die Mac-App nutzt SwiftUI für die Oberfläche. Die lokale Python-Engine führt die Sprachmodelle mit MLX aus. Das Python-SDK stellt die Verbindung zu dieser Engine her.

[Aus dem Quellcode bauen](../../Docs/BUILDING.md) · [Python-SDK](../../SDK/Python/README.md) · [Mitwirken](../../CONTRIBUTING.md) · [Sicherheit](../../SECURITY.md)

## Lizenz

Der eigene Code von Echo steht unter der [MIT-Lizenz](https://github.com/iWeslie/Echo/blob/main/LICENSE). Für Modelle und mitgelieferte Komponenten gelten [eigene Bedingungen](../../Docs/Licenses/THIRD_PARTY.md). Die kommerzielle Nutzung der Modellgewichte von Breeze und von diffq ist eingeschränkt.
