<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="Icône d’Echo composée d’ondes superposées"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Dictée locale pour Mac avec puce Apple</strong><br>
  Maintenez Fn enfoncée. Parlez là où vous écrivez. Relâchez la touche pour terminer.
</p>
<p align="center">
  <a href="#setup">Télécharger Echo</a> · <a href="#benchmarks">Latence</a> · <a href="#privacy">Confidentialité</a> · <a href="../../Docs/BUILDING.md">Compiler à partir des sources</a><br>
  <sub>macOS 27 ou version ultérieure · Puce Apple · Aperçu pour les développeurs</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <strong>Français</strong> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![La forme d’onde d’Echo réagit aux variations du volume sonore](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ Découvrir l’interface en vidéo</a> · <a href="../../Docs/Showcase/echo.gif">Echo en mouvement</a><br>
  <sub>L’animation utilise le moteur de rendu Metal de l’app avec des niveaux sonores simulés. La présentation de l’interface utilise des données d’exemple.</sub>
</p>

## Dictez dans l’app que vous utilisez déjà

**Une fois les modèles téléchargés sur votre Mac, vous pouvez dicter hors ligne.** Votre Mac effectue la reconnaissance vocale. Vous n’avez besoin ni d’un compte Echo, ni d’une clé API pour un service cloud, ni d’un abonnement.

Placez le curseur dans un champ de texte modifiable et maintenez **Fn** enfoncée. Echo écrit directement dans les apps Mac compatibles sans passer par le presse-papiers. La forme d’onde Echo suit votre voix et s’estompe lorsque vous relâchez la touche.

![Illustration de la dictée dans un courriel et une conversation](../../Docs/Showcase/in-apps.png)

*Illustration de la dictée dans un courriel et une conversation*

### Historique des dictées

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="Interface d’Echo en anglais avec des données d’exemple" width="100%">
</picture>

Certains éditeurs personnalisés traitent le texte différemment. Si Echo ne parvient pas à l’insérer, consultez le bandeau de récupération dans Dictation. Cette version préliminaire ne prend pas en charge les champs sécurisés et ne garantit pas la compatibilité avec toutes les apps.

<a name="setup"></a>

## Du premier lancement à votre première phrase

Cette version préliminaire est en cours de développement. En attendant la publication de l’image disque, suivez le [guide de compilation à partir des sources](../../Docs/BUILDING.md). Les versions de test locales utilisent une signature ad hoc et ne sont pas notariées par Apple.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Dès qu’elle sera disponible, téléchargez l’image disque pour Mac avec puce Apple depuis [Releases](https://github.com/iWeslie/Echo/releases). Faites glisser Echo dans Applications et ouvrez l’app. Le moteur vocal et l’environnement d’exécution Python sont inclus. Vous n’avez pas besoin d’installer Xcode, Homebrew ou Python séparément.

1. **Téléchargez les modèles.** Pour la dictée, commencez par Speech Recognition et Voice Activity Detection. Le téléchargement initial nécessite une connexion Internet.
2. **Accordez les autorisations.** Dans Confidentialité et sécurité de macOS, activez Microphone, Surveillance de l’entrée et Accessibilité. Echo pourra ainsi vous entendre, détecter les pressions sur Fn et insérer du texte.
3. **Choisissez une langue.** L’interface s’ouvre en anglais et est également disponible en chinois simplifié. La reconnaissance vocale est réglée initialement sur le chinois. Pour dicter en anglais, choisissez Settings → Dictation → Recognition Language → English.
4. **Faites un essai dans TextEdit.** Ouvrez un document vierge, maintenez Fn enfoncée et dites “Meet me at the west pier.” Relâchez Fn et vérifiez le texte à l’emplacement du curseur.

![Langue, mode d’insertion et vocabulaire personnalisé](../../Docs/Showcase/recognition.png)

[Configurer la dictée et résoudre les problèmes (en anglais)](../Dictation.md)

<a name="benchmarks"></a>

## Quelle est la rapidité de la dictée ?

73 extraits en anglais lus par une seule personne, soit 481 secondes au total. Après préchauffage, le temps médian de transcription de Parakeet était de 118 ms par extrait. La mesure exclut la capture au micro, le chargement du modèle et l’insertion du texte dans l’éditeur.

[![Reconnaissance sur l’appareil · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

En bleu, le temps de calcul du modèle. En violet, une autre étude mesure le délai entre le relâchement de la touche et la dernière modification du texte. Echo ne figurait pas dans cette étude. [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[Méthode et données](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## Echo et les autres solutions

Choisissez Echo pour dicter hors ligne et créer une voix à partir d’enregistrements que vous avez vérifiés. Si vous préférez travailler dans le cloud, consultez [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow). Pour dicter en local sur un Mac plus ancien avec une installation via Homebrew, consultez [FluidVoice](https://github.com/altic-dev/FluidVoice).

| Service de dictée | Dictée hors ligne |
|:---|:---|
| **Echo** | **Fonctionne hors ligne une fois le modèle téléchargé** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Selon le modèle de Mac et la langue |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | Connexion Internet requise |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | Connexion Internet requise |
| [Superwhisper](https://superwhisper.com/models) | Choisir un modèle local |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | Choisir un modèle local |

<a name="privacy"></a>

## Quelles données restent sur ce Mac ?

Après la configuration, la reconnaissance vocale s’effectue en local. L’historique de dictée et l’enregistrement du texte dans les journaux de diagnostic sont deux fonctions distinctes, activées par défaut. Pour limiter les données conservées, désactivez **Keep Dictation History** dans Settings → Dictation et **Debug Mode** dans Settings → General → Advanced. Vérifiez les fichiers avant de les partager.

## Écoutez votre brouillon avec votre propre voix

Ajoutez un modèle de synthèse vocale. Dans **Voices → Create Voice**, enregistrez ou importez un extrait audio clair que vous avez le droit d’utiliser. Donnez un nom à la voix et retranscrivez exactement les paroles. Sélectionnez la voix dans **Read Aloud**, saisissez le texte révisé et lancez la lecture.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="Créer une voix à partir d’un enregistrement et de sa transcription"></p>

### Écouter le brouillon

![Interface d’Echo en anglais avec des données d’exemple](../../Docs/Showcase/workspace.png)

Pour les enregistrements longs, utilisez **Studio** afin de vérifier chaque extrait avant l’entraînement. Vous pouvez aussi utiliser cette voix pour converser en local avec un modèle de dialogue téléchargé sur votre Mac.

[Créer une voix à partir d’un enregistrement (en anglais)](../Voices.md)

## Développeurs

L’interface de l’app Mac s’appuie sur SwiftUI. Le moteur Python local exécute les modèles vocaux avec MLX. Le SDK Python se connecte à ce moteur.

[Compiler à partir des sources](../../Docs/BUILDING.md) · [SDK Python](../../SDK/Python/README.md) · [Contribuer](../../CONTRIBUTING.md) · [Sécurité](../../SECURITY.md)

## Licence

Le code propre à Echo est distribué sous [licence MIT](https://github.com/iWeslie/Echo/blob/main/LICENSE). Les modèles et les composants intégrés sont soumis à des [conditions distinctes](../../Docs/Licenses/THIRD_PARTY.md). L’utilisation commerciale des poids de Breeze et de diffq est soumise à des restrictions.
