<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="Ícone do Echo com ondas sobrepostas"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Ditado local para Macs com chip da Apple</strong><br>
  Mantenha Fn pressionada. Fale onde você digita. Solte a tecla para concluir.
</p>
<p align="center">
  <a href="#setup">Baixar o Echo</a> · <a href="#benchmarks">Latência</a> · <a href="#privacy">Privacidade</a> · <a href="../../Docs/BUILDING.md">Compilar a partir do código-fonte</a><br>
  <sub>macOS 27 ou posterior · Chip da Apple · Prévia para desenvolvedores</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <strong>Português (BR)</strong><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![A forma de onda do Echo reage às mudanças de volume](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ Ver a demonstração da interface</a> · <a href="../../Docs/Showcase/echo.gif">Echo em movimento</a><br>
  <sub>A animação usa o renderizador Metal do app com níveis de volume simulados. A demonstração da interface usa dados de exemplo.</sub>
</p>

## Dite no app que você já usa

**Depois de baixar os modelos no Mac, você pode ditar sem internet.** O próprio Mac faz o reconhecimento de fala. Você não precisa de uma conta do Echo, de uma chave de API para serviços em nuvem nem de uma assinatura.

Posicione o cursor em um campo de texto editável e mantenha **Fn** pressionada. O Echo escreve diretamente nos apps compatíveis do Mac sem usar a área de transferência. A forma de onda Echo acompanha sua voz e desaparece aos poucos quando você solta a tecla.

![Ilustração de ditado em um e-mail e uma conversa](../../Docs/Showcase/in-apps.png)

*Ilustração de ditado em um e-mail e uma conversa*

### Histórico de ditado

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="Interface do Echo em inglês com dados de exemplo" width="100%">
</picture>

Alguns editores personalizados lidam com o texto de outra forma. Se o Echo não conseguir inseri-lo, procure o aviso de recuperação em Dictation. Esta prévia não oferece suporte a campos protegidos nem garante compatibilidade com todos os apps.

<a name="setup"></a>

## Da primeira abertura à primeira frase

Esta prévia está em desenvolvimento. Até a publicação da imagem de disco, siga o [guia de compilação a partir do código-fonte](../../Docs/BUILDING.md). As versões de teste locais usam assinatura ad hoc e não são autenticadas pela Apple.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Quando estiver disponível, baixe a imagem de disco para Macs com chip da Apple em [Releases](https://github.com/iWeslie/Echo/releases). Arraste o Echo para a pasta Aplicativos e abra o app. O pacote inclui o mecanismo de voz e o ambiente de execução do Python. Você não precisa instalar o Xcode, o Homebrew ou o Python separadamente.

1. **Baixe os modelos.** Para ditar, comece com Speech Recognition e Voice Activity Detection. O primeiro download exige conexão com a internet.
2. **Conceda as permissões.** Em Privacidade e Segurança do macOS, ative Microfone, Monitoramento de Entrada e Acessibilidade. Assim, o Echo pode ouvir você, detectar quando você pressiona Fn e inserir texto.
3. **Escolha um idioma.** A interface abre em inglês e também está disponível em chinês simplificado. O idioma inicial de reconhecimento é o chinês. Para ditar em inglês, escolha Settings → Dictation → Recognition Language → English.
4. **Faça um teste no Editor de Texto (TextEdit).** Abra um documento em branco, mantenha Fn pressionada e diga “Meet me at the west pier.” Solte Fn e confira o texto na posição do cursor.

![Idioma, momento da inserção e palavras personalizadas](../../Docs/Showcase/recognition.png)

[Configurar o ditado e resolver problemas (em inglês)](../Dictation.md)

<a name="benchmarks"></a>

## Qual é a velocidade do ditado?

73 trechos em inglês lidos pela mesma pessoa, com duração total de 481 segundos. Após o aquecimento, a mediana do tempo de transcrição do Parakeet foi de 118 ms por trecho. A medição exclui a captura pelo microfone, o carregamento do modelo e a inserção do texto no editor.

[![Reconhecimento no dispositivo · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

O gráfico azul mostra o tempo de processamento do modelo. O roxo mostra um estudo separado que mediu o tempo entre soltar a tecla e a última alteração do texto. O estudo não incluiu o Echo. [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[Método e dados](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## Como o Echo se compara a outras opções

Escolha o Echo para ditar sem internet e criar uma voz a partir de gravações que você conferiu. Se preferir trabalhar na nuvem, conheça o [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow). Para ditar localmente com um app que pode ser instalado pelo Homebrew e aceita Macs mais antigos, conheça o [FluidVoice](https://github.com/altic-dev/FluidVoice).

| Serviço de ditado | Ditado offline |
|:---|:---|
| **Echo** | **Funciona offline após baixar o modelo** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Depende do modelo do Mac e do idioma |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | Requer conexão com a internet |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | Requer conexão com a internet |
| [Superwhisper](https://superwhisper.com/models) | Escolha um modelo local |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | Escolha um modelo local |

<a name="privacy"></a>

## Quais dados ficam neste Mac?

Após a configuração, o reconhecimento é feito no Mac. O histórico de ditado e o registro de texto para diagnóstico são funções independentes, ambas ativadas por padrão. Para limitar os dados armazenados, desative **Keep Dictation History** em Settings → Dictation e **Debug Mode** em Settings → General → Advanced. Confira os arquivos antes de compartilhá-los.

## Ouça o rascunho na sua própria voz

Adicione um modelo de síntese de voz. Em **Voices → Create Voice**, grave ou importe um trecho de áudio nítido que você tenha permissão para usar. Dê um nome à voz e transcreva exatamente o que foi dito. Selecione a voz em **Read Aloud**, insira o texto revisado e inicie a reprodução.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="Criar uma voz com uma gravação e sua transcrição"></p>

### Ouvir o rascunho

![Interface do Echo em inglês com dados de exemplo](../../Docs/Showcase/workspace.png)

Para gravações mais longas, use o **Studio** para revisar cada trecho antes do treinamento. Você também pode usar a voz em uma conversa local com um modelo de chat baixado no Mac.

[Criar uma voz a partir de uma gravação (em inglês)](../Voices.md)

## Para desenvolvedores

O app para Mac usa SwiftUI na interface. O mecanismo local em Python executa os modelos de voz com MLX. O SDK de Python se conecta a esse mecanismo.

[Compilar a partir do código-fonte](../../Docs/BUILDING.md) · [SDK de Python](../../SDK/Python/README.md) · [Como contribuir](../../CONTRIBUTING.md) · [Segurança](../../SECURITY.md)

## Licença

O código próprio do Echo usa a [licença MIT](https://github.com/iWeslie/Echo/blob/main/LICENSE). Os modelos e componentes incluídos têm [termos específicos](../../Docs/Licenses/THIRD_PARTY.md). Há restrições de uso comercial para os pesos do Breeze e para o diffq.
