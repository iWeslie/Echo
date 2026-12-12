<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="Icona di Echo con onde sovrapposte"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Dettatura locale per Mac con chip Apple</strong><br>
  Tieni premuto Fn. Parla nel campo in cui stai scrivendo. Rilascia il tasto per finire.
</p>
<p align="center">
  <a href="#setup">Per iniziare</a> · <a href="#benchmarks">Latenza</a> · <a href="#privacy">Privacy</a> · <a href="../../Docs/BUILDING.md">Compilare dai sorgenti</a><br>
  <sub>macOS 27 o successivo · Chip Apple · Anteprima per sviluppatori</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <strong>Italiano</strong> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![La forma d’onda di Echo reagisce alle variazioni di volume](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ Guarda la panoramica dell’interfaccia</a> · <a href="../../Docs/Showcase/echo.gif">Echo in movimento</a><br>
  <sub>L’animazione usa il motore di rendering Metal dell’app con livelli audio simulati. La panoramica dell’interfaccia mostra dati di esempio.</sub>
</p>

## Detta nell’app che usi già

**Una volta scaricati i modelli sul Mac, puoi dettare offline.** Il Mac riconosce la tua voce in locale. Non servono un account Echo, una chiave API per servizi cloud o un abbonamento.

Posiziona il cursore in un campo di testo modificabile e tieni premuto **Fn**. Echo scrive direttamente nelle app Mac compatibili senza usare gli appunti. La forma d’onda di Echo segue la tua voce e sfuma quando rilasci il tasto.

![Esempio illustrato di dettatura in una mail e in una chat](../../Docs/Showcase/in-apps.png)

*Esempio illustrato di dettatura in una mail e in una chat*

### Cronologia della dettatura

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="Interfaccia inglese di Echo con dati di esempio" width="100%">
</picture>

Alcuni editor personalizzati gestiscono il testo in modo diverso. Se Echo non riesce a inserirlo, cerca l’avviso di recupero in Dictation. Questa anteprima non supporta i campi protetti né garantisce la compatibilità con tutte le app.

<a name="setup"></a>

## Dal primo avvio alla prima frase

Questa anteprima è in fase di sviluppo. Fino alla pubblicazione dell’immagine disco, segui la [guida alla compilazione dai sorgenti](../../Docs/BUILDING.md). Le versioni di prova locali hanno una firma ad hoc e non sono autenticate da Apple.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Quando sarà disponibile, scarica l’immagine disco per Mac con chip Apple da [Releases](https://github.com/iWeslie/Echo/releases). Trascina Echo in Applicazioni e apri l’app. Il pacchetto include il motore vocale e il runtime Python. Non occorre installare Xcode, Homebrew o Python separatamente.

1. **Scarica i modelli.** Per dettare, inizia con Speech Recognition e Voice Activity Detection. Il primo download richiede una connessione a internet.
2. **Concedi le autorizzazioni.** In Privacy e sicurezza di macOS, abilita Microfono, Monitoraggio input e Accessibilità. Queste autorizzazioni permettono a Echo di ascoltarti, rilevare la pressione di Fn e inserire il testo.
3. **Scegli una lingua.** L’interfaccia si apre in inglese ed è disponibile anche in cinese semplificato. La lingua di riconoscimento iniziale è il cinese. Per dettare in inglese, scegli Settings → Dictation → Recognition Language → English.
4. **Fai una prova in TextEdit.** Apri un documento vuoto, tieni premuto Fn e di’ “Meet me at the west pier.” Rilascia Fn e controlla il testo nel punto in cui si trova il cursore.

![Lingua, modalità di inserimento e parole personalizzate](../../Docs/Showcase/recognition.png)

[Configurare la dettatura e risolvere i problemi (in inglese)](../Dictation.md)

<a name="benchmarks"></a>

## Quanto è veloce la dettatura?

73 brani in inglese letti dalla stessa persona, per un totale di 481 secondi. Dopo il riscaldamento, il tempo mediano di trascrizione di Parakeet è stato di 118 ms per brano. La misurazione esclude la registrazione dal microfono, il caricamento del modello e l’inserimento del testo nell’editor.

[![Riconoscimento sul dispositivo · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

In blu trovi i tempi di elaborazione dei modelli. In viola vedi uno studio separato che misura il tempo fra il rilascio del tasto e l’ultima modifica del testo. Lo studio non include Echo. [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[Metodo e dati](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## Echo a confronto

Scegli Echo per dettare offline e creare una voce a partire da registrazioni che hai verificato. Se preferisci lavorare nel cloud, prova [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow). Per dettare in locale anche su Mac meno recenti con un’app installabile tramite Homebrew, prova [FluidVoice](https://github.com/altic-dev/FluidVoice).

| Servizio di dettatura | Dettatura offline |
|:---|:---|
| **Echo** | **Funziona offline dopo il download del modello** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Dipende dal modello di Mac e dalla lingua |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | Richiede una connessione a internet |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | Richiede una connessione a internet |
| [Superwhisper](https://superwhisper.com/models) | Scegli un modello locale |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | Scegli un modello locale |

<a name="privacy"></a>

## Quali dati rimangono su questo Mac?

Dopo la configurazione, il riconoscimento avviene in locale. La cronologia della dettatura e la registrazione del testo nei log di diagnostica sono funzioni separate, entrambe attive per impostazione predefinita. Per limitare i dati conservati, disattiva sia **Keep Dictation History** in Settings → Dictation sia **Debug Mode** in Settings → General → Advanced. Controlla i file prima di condividerli.

## Ascolta la bozza con la tua voce

Aggiungi un modello di sintesi vocale. In **Voices → Create Voice**, registra o importa una clip nitida che hai il permesso di usare. Dai un nome alla voce e trascrivi esattamente le parole pronunciate. Seleziona la voce in **Read Aloud**, inserisci il testo rivisto e avvia la riproduzione.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="Creare una voce con una registrazione e la sua trascrizione"></p>

### Ascoltare la bozza

![Interfaccia inglese di Echo con dati di esempio](../../Docs/Showcase/workspace.png)

Per le registrazioni più lunghe, usa **Studio** per esaminare le singole clip prima dell’addestramento. Puoi usare la voce anche per conversare in locale con un modello di chat scaricato sul Mac.

[Creare una voce da una registrazione (in inglese)](../Voices.md)

## Sviluppatori

L’interfaccia dell’app per Mac è realizzata con SwiftUI. Il motore Python locale esegue i modelli vocali con MLX. L’SDK Python si collega a questo motore.

[Compilare dai sorgenti](../../Docs/BUILDING.md) · [SDK Python](../../SDK/Python/README.md) · [Come contribuire](../../CONTRIBUTING.md) · [Sicurezza](../../SECURITY.md)

## Licenza

Il codice di Echo è distribuito con [licenza MIT](https://github.com/iWeslie/Echo/blob/main/LICENSE). Ai modelli e ai componenti inclusi si applicano [condizioni separate](../../Docs/Licenses/THIRD_PARTY.md). I pesi di Breeze e diffq sono soggetti a restrizioni sull’uso commerciale.
