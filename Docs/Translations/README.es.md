<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="Icono de Echo con ondas superpuestas"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Dictado local para Mac con chip de Apple</strong><br>
  Mantén pulsada Fn. Habla donde escribes. Suelta la tecla para terminar.
</p>
<p align="center">
  <a href="#setup">Descargar Echo</a> · <a href="#benchmarks">Latencia</a> · <a href="#privacy">Privacidad</a> · <a href="../../Docs/BUILDING.md">Compilar desde el código fuente</a><br>
  <sub>macOS 27 o posterior · Chip de Apple · Versión preliminar para desarrolladores</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <strong>Español</strong> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![La forma de onda de Echo responde a los cambios de volumen](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ Ver el recorrido por la interfaz</a> · <a href="../../Docs/Showcase/echo.gif">Echo en movimiento</a><br>
  <sub>La animación utiliza el motor de renderizado Metal de la app con niveles de volumen simulados. El recorrido por la interfaz muestra datos de ejemplo.</sub>
</p>

## Dicta en la app que ya usas

**Una vez descargados los modelos en el Mac, puedes dictar sin conexión.** El Mac se encarga del reconocimiento de voz. No necesitas una cuenta de Echo, una clave de API para servicios en la nube ni una suscripción.

Coloca el cursor en un campo de texto editable y mantén pulsada **Fn**. Echo escribe directamente en las apps de Mac compatibles sin usar el portapapeles. La forma de onda Echo sigue tu voz y se desvanece cuando sueltas la tecla.

![Ilustración del dictado en un correo y un chat](../../Docs/Showcase/in-apps.png)

*Ilustración del dictado en un correo y un chat*

### Historial de dictado

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="Interfaz de Echo en inglés con datos de ejemplo" width="100%">
</picture>

Algunos editores personalizados gestionan el texto de otra forma. Si Echo no consigue insertarlo, busca el aviso de recuperación en Dictation. Esta versión preliminar no admite campos protegidos ni garantiza la compatibilidad con todas las apps.

<a name="setup"></a>

## Del primer inicio a tu primera frase

Esta versión preliminar sigue en desarrollo. Hasta que se publique una imagen de disco, consulta la [guía de compilación desde el código fuente](../../Docs/BUILDING.md). Las compilaciones locales de prueba llevan una firma ad hoc y no están notarizadas por Apple.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Cuando esté disponible, descarga la imagen de disco para Mac con chip de Apple desde [Releases](https://github.com/iWeslie/Echo/releases). Arrastra Echo a Aplicaciones y abre la app. El paquete incluye el motor de voz y el entorno de ejecución de Python. No hace falta instalar Xcode, Homebrew ni Python por separado.

1. **Descarga los modelos.** Para dictar, empieza con Speech Recognition y Voice Activity Detection. La descarga inicial requiere conexión a internet.
2. **Concede los permisos.** En Privacidad y seguridad de macOS, activa Micrófono, Monitorización de entrada y Accesibilidad. Así Echo podrá escucharte, detectar cuándo pulsas Fn e insertar texto.
3. **Elige un idioma.** La interfaz se abre en inglés y también está disponible en chino simplificado. El idioma inicial de reconocimiento es el chino. Para dictar en inglés, elige Settings → Dictation → Recognition Language → English.
4. **Haz una prueba en TextEdit.** Abre un documento en blanco, mantén pulsada Fn y di “Meet me at the west pier.” Suelta Fn y comprueba el texto en la posición del cursor.

![Idioma, momento de inserción y vocabulario personalizado](../../Docs/Showcase/recognition.png)

[Configurar el dictado y resolver problemas (en inglés)](../Dictation.md)

<a name="benchmarks"></a>

## ¿Cuánto tarda el dictado?

73 fragmentos en inglés leídos por una misma persona, con una duración total de 481 segundos. Tras el calentamiento, la mediana del tiempo de transcripción de Parakeet fue de 118 ms por fragmento. La medición excluye la captura del micrófono, la carga del modelo y la inserción del texto en el editor.

[![Reconocimiento en el dispositivo · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

El gráfico azul mide el tiempo del modelo. El morado muestra otro estudio que midió desde que se soltó la tecla hasta la última edición. Ese estudio no incluyó Echo. [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[Método y datos](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## Echo frente a otras opciones

Elige Echo para dictar sin conexión y crear una voz a partir de grabaciones que hayas revisado. Si prefieres trabajar en la nube, consulta [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow). Para dictar en local con una app que se instala mediante Homebrew y funciona en Mac más antiguos, consulta [FluidVoice](https://github.com/altic-dev/FluidVoice).

| Servicio de dictado | Dictado sin conexión |
|:---|:---|
| **Echo** | **Funciona sin conexión tras descargar el modelo** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Depende del modelo de Mac y del idioma |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | Requiere conexión a internet |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | Requiere conexión a internet |
| [Superwhisper](https://superwhisper.com/models) | Elegir un modelo local |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | Elegir un modelo local |

<a name="privacy"></a>

## ¿Qué datos se quedan en este Mac?

Tras la configuración, el reconocimiento se ejecuta en local. El historial de dictado y el registro de texto para diagnóstico son funciones independientes, ambas activadas de forma predeterminada. Para limitar los datos guardados, desactiva **Keep Dictation History** en Settings → Dictation y **Debug Mode** en Settings → General → Advanced. Revisa los archivos antes de compartirlos.

## Escucha tu borrador con tu propia voz

Añade un modelo de síntesis de voz. En **Voices → Create Voice**, graba o importa un fragmento de audio claro que tengas permiso para usar. Ponle un nombre a la voz y transcribe exactamente lo que se dijo. Selecciona la voz en **Read Aloud**, introduce el texto revisado e inicia la reproducción.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="Crear una voz con una grabación y su transcripción"></p>

### Escuchar el borrador

![Interfaz de Echo en inglés con datos de ejemplo](../../Docs/Showcase/workspace.png)

Para grabaciones más largas, usa **Studio** para revisar cada fragmento antes del entrenamiento. También puedes usar la voz en una conversación local con un modelo de chat que hayas descargado.

[Crear una voz a partir de una grabación (en inglés)](../Voices.md)

## Desarrolladores

La app para Mac utiliza SwiftUI para la interfaz. El motor local de Python ejecuta los modelos de voz con MLX. El SDK de Python se conecta a ese motor.

[Compilar desde el código fuente](../../Docs/BUILDING.md) · [SDK de Python](../../SDK/Python/README.md) · [Cómo contribuir](../../CONTRIBUTING.md) · [Seguridad](../../SECURITY.md)

## Licencia

El código propio de Echo se distribuye bajo la [licencia MIT](https://github.com/iWeslie/Echo/blob/main/LICENSE). Los modelos y los componentes incluidos tienen [condiciones independientes](../../Docs/Licenses/THIRD_PARTY.md). El uso comercial de los pesos de Breeze y de diffq está sujeto a restricciones.
