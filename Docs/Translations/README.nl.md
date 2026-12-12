<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="Het Echo-symbool met overlappende geluidsgolven"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Lokaal dicteren op een Mac met Apple silicon</strong><br>
  Houd Fn ingedrukt. Dicteer waar je normaal typt. Laat los om te stoppen.
</p>
<p align="center">
  <a href="#setup">Echo downloaden</a> · <a href="#benchmarks">Vertraging</a> · <a href="#privacy">Privacy</a> · <a href="../../Docs/BUILDING.md">Bouwen vanuit de broncode</a><br>
  <sub>macOS 27 of nieuwer · Apple silicon · Voorlopige versie voor ontwikkelaars</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <strong>Nederlands</strong> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![De golfvorm in Echo reageert op veranderingen in het volume](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ Bekijk de rondleiding</a> · <a href="../../Docs/Showcase/echo.gif">Echo in beweging</a><br>
  <sub>De animatie gebruikt de Metal-renderer van de app met gesimuleerde geluidsniveaus. De rondleiding toont voorbeeldgegevens.</sub>
</p>

## Dicteer in de app die je al gebruikt

**Zodra de modellen op je Mac staan, kun je offline dicteren.** Je Mac verwerkt de spraakherkenning. Je hebt geen Echo-account, API-sleutel voor een clouddienst of abonnement nodig.

Zet de cursor in een bewerkbaar tekstveld en houd **Fn** ingedrukt. Echo voert tekst rechtstreeks in ondersteunde Mac-apps in zonder het klembord te gebruiken. De golfvorm beweegt mee met je stem en vervaagt zodra je de toets loslaat.

![Illustratie van dicteren in een e-mail en een chat](../../Docs/Showcase/in-apps.png)

*Illustratie van dicteren in een e-mail en een chat*

### Dicteergeschiedenis

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="De Engelse interface van Echo met voorbeeldgegevens" width="100%">
</picture>

Sommige teksteditors verwerken invoer op een eigen manier. Als Echo de tekst niet kan invoegen, kun je die terugvinden in de melding onder Dictation. Deze versie ondersteunt geen beveiligde velden. We kunnen niet garanderen dat elke app werkt.

<a name="setup"></a>

## Van de eerste keer opstarten tot je eerste zin

Deze versie is volop in ontwikkeling. Volg de [instructies om de app vanuit de broncode te bouwen](../../Docs/BUILDING.md) zolang er nog geen schijfkopie beschikbaar is. Lokale testversies zijn ad hoc ondertekend en hebben geen notarisatie van Apple.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Download de schijfkopie voor Apple silicon zodra die beschikbaar is onder [Releases](https://github.com/iWeslie/Echo/releases). Sleep Echo naar de map Applications en open de app. De spraakengine en de Python-runtime zijn inbegrepen. Je hoeft Xcode, Homebrew of Python niet apart te installeren.

1. **Download de modellen.** Begin voor dicteren met Speech Recognition en Voice Activity Detection. Voor de eerste download heb je een internetverbinding nodig.
2. **Geef toestemming.** Schakel in macOS onder Privacy & Security de opties Microphone, Input Monitoring en Accessibility in voor Echo. Zo kan Echo je stem horen, de Fn-toets detecteren en tekst invoegen.
3. **Kies een taal.** De interface opent standaard in het Engels en is ook beschikbaar in het vereenvoudigd Chinees. Spraakherkenning staat aanvankelijk op Chinees. Kies Settings → Dictation → Recognition Language → English om in het Engels te dicteren.
4. **Probeer het in TextEdit.** Open een leeg document, houd Fn ingedrukt en zeg “Meet me at the west pier.” Laat Fn los en controleer de tekst bij de cursor.

![Herkenningstaal, invoermoment en eigen woorden](../../Docs/Showcase/recognition.png)

[Dicteren instellen en problemen oplossen (Engels)](../Dictation.md)

<a name="benchmarks"></a>

## Hoe snel werkt dicteren?

73 Engelstalige fragmenten voorgelezen door één persoon, samen 481 seconden. Na het opwarmen bedroeg de mediane transcriptietijd van Parakeet 118 ms per fragment. De meting omvat geen opname via de microfoon, het laden van het model of het invoegen van tekst in de editor.

[![Spraakherkenning op het apparaat · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

Blauw toont de verwerkingstijd van het model. Paars toont de tijd tussen het loslaten van de toets en de laatste tekstwijziging in een apart onderzoek. Echo maakte geen deel uit van dat onderzoek. [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[Methode en gegevens](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## Echo vergeleken met andere apps

Kies Echo om offline te dicteren en een stem te maken van opnamen die je zelf beoordeelt. Kijk voor een oplossing in de cloud naar [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow). Wil je lokaal dicteren op een oudere Mac en de app via Homebrew installeren? Bekijk dan [FluidVoice](https://github.com/altic-dev/FluidVoice).

| Dicteerdienst | Offline dicteren |
|:---|:---|
| **Echo** | **Werkt offline na het downloaden van het model** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Afhankelijk van het Mac-model en de taal |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | Internetverbinding vereist |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | Internetverbinding vereist |
| [Superwhisper](https://superwhisper.com/models) | Een lokaal model kiezen |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | Een lokaal model kiezen |

<a name="privacy"></a>

## Welke gegevens blijven op deze Mac staan?

Na de installatie vindt de spraakherkenning lokaal plaats. De dicteergeschiedenis en de registratie van tekst in diagnostische logbestanden staan standaard allebei aan en hebben elk een eigen instelling. Wil je minder gegevens bewaren, schakel dan **Keep Dictation History** uit onder Settings → Dictation en **Debug Mode** onder Settings → General → Advanced. Controleer bestanden voordat je ze deelt.

## Luister naar je concept in je eigen stem

Voeg een model voor spraaksynthese toe. Maak onder **Voices → Create Voice** een heldere opname of importeer een fragment dat je mag gebruiken. Geef de stem een naam en typ precies wat er is gezegd. Kies de stem in **Read Aloud**, voer je herziene tekst in en speel die af.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="Een stem maken met een opname en de bijbehorende tekst"></p>

### Luister naar de concepttekst

![De Engelse interface van Echo met voorbeeldgegevens](../../Docs/Showcase/workspace.png)

Bij langere opnamen kun je in **Studio** afzonderlijke fragmenten beoordelen voordat je het model traint. Je kunt de stem ook gebruiken voor een lokaal gesprek met een gedownload chatmodel.

[Een stem maken van een opname (Engels)](../Voices.md)

## Voor ontwikkelaars

De Mac-app gebruikt SwiftUI. De lokale Python-engine voert de spraakmodellen uit met MLX. De Python-SDK maakt verbinding met deze engine.

[Bouwen vanuit de broncode](../../Docs/BUILDING.md) · [Python-SDK](../../SDK/Python/README.md) · [Bijdragen](../../CONTRIBUTING.md) · [Beveiliging](../../SECURITY.md)

## Licentie

De eigen code van Echo valt onder de [MIT-licentie](https://github.com/iWeslie/Echo/blob/main/LICENSE). Voor modellen en meegeleverde onderdelen gelden [aparte voorwaarden](../../Docs/Licenses/THIRD_PARTY.md). Voor de gewichten van Breeze en voor diffq gelden beperkingen op commercieel gebruik.
