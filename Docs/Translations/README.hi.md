<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="एक-दूसरे पर उभरती ध्वनि तरंगों वाला Echo का आइकन"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Apple silicon वाले Mac पर स्थानीय डिक्टेशन</strong><br>
  Fn दबाए रखें। जहाँ आप लिखते हैं, वहीं बोलें। पूरा होने पर कुंजी छोड़ दें।
</p>
<p align="center">
  <a href="#setup">Echo डाउनलोड करें</a> · <a href="#benchmarks">प्रतिक्रिया समय</a> · <a href="#privacy">गोपनीयता</a> · <a href="../../Docs/BUILDING.md">सोर्स कोड से ऐप बनाएँ</a><br>
  <sub>macOS 27 या बाद का संस्करण · Apple silicon · डेवलपर प्रीव्यू</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <strong>हिन्दी</strong> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![Echo में की तरंग आवाज़ की तीव्रता के साथ बदलती है](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ इंटरफ़ेस की झलक देखें</a> · <a href="../../Docs/Showcase/echo.gif">Echo का ऐनिमेशन</a><br>
  <sub>यह ऐनिमेशन ऐप के Metal रेंडरर और ध्वनि के कृत्रिम स्तरों से बनाया गया है। इंटरफ़ेस की झलक में नमूना डेटा दिखाया गया है।</sub>
</p>

## उसी ऐप में बोलकर लिखें जिसका आप पहले से इस्तेमाल करते हैं

**Mac पर मॉडल डाउनलोड होने के बाद आप ऑफ़लाइन बोलकर लिख सकते हैं।** आपकी बात को टेक्स्ट में बदलने का काम आपके Mac पर ही होता है। इसके लिए Echo खाते, क्लाउड सेवा की API कुंजी या सदस्यता की ज़रूरत नहीं है।

कर्सर ऐसी जगह रखें जहाँ आप टाइप कर सकते हैं और **Fn** दबाए रखें। Echo क्लिपबोर्ड का इस्तेमाल किए बिना सीधे उन Mac ऐप में लिखता है जिनके साथ यह काम करता है। Echo की तरंग आपकी आवाज़ के साथ बदलती है और कुंजी छोड़ते ही धीरे-धीरे गायब हो जाती है।

![ईमेल और चैट में बोलकर लिखने का उदाहरण](../../Docs/Showcase/in-apps.png)

*ईमेल और चैट में बोलकर लिखने का उदाहरण*

### डिक्टेशन का इतिहास

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="नमूना डेटा के साथ Echo का अंग्रेज़ी इंटरफ़ेस" width="100%">
</picture>

कुछ एडिटर टेक्स्ट इनपुट को अलग तरह से संभालते हैं। अगर Echo टेक्स्ट दर्ज न कर पाए, तो उसे वापस पाने के लिए Dictation पेज पर बैनर देखें। इस प्रीव्यू में सुरक्षित फ़ील्ड का समर्थन नहीं है और हर ऐप में काम करने की गारंटी भी नहीं है।

<a name="setup"></a>

## पहली बार ऐप खोलने से लेकर पहले वाक्य तक

इस प्रीव्यू पर काम जारी है। डिस्क इमेज प्रकाशित होने तक [सोर्स कोड से ऐप बनाने की गाइड](../../Docs/BUILDING.md) देखें। स्थानीय टेस्ट बिल्ड पर ad hoc हस्ताक्षर हैं और Apple ने इनका नोटराइज़ेशन नहीं किया है।

```sh
git clone https://github.com/iWeslie/Echo.git
```

> Apple silicon के लिए डिस्क इमेज उपलब्ध होने पर उसे [Releases](https://github.com/iWeslie/Echo/releases) से डाउनलोड करें। Echo को खींचकर Applications फ़ोल्डर में ले जाएँ और खोलें। ऐप के साथ स्पीच इंजन और Python रनटाइम मिलते हैं। आपको Xcode, Homebrew या Python अलग से इंस्टॉल करने की ज़रूरत नहीं है।

1. **मॉडल डाउनलोड करें।** बोलकर लिखने के लिए पहले Speech Recognition और Voice Activity Detection डाउनलोड करें। पहली बार डाउनलोड करने के लिए इंटरनेट कनेक्शन ज़रूरी है।
2. **अनुमति दें।** macOS के Privacy & Security में Echo के लिए Microphone, Input Monitoring और Accessibility चालू करें। इनसे Echo आपकी आवाज़ सुन सकता है, Fn दबाने का पता लगा सकता है और टेक्स्ट दर्ज कर सकता है।
3. **भाषा चुनें।** इंटरफ़ेस अंग्रेज़ी में खुलता है और सरलीकृत चीनी में भी उपलब्ध है। शुरुआत में बोली पहचानने की भाषा चीनी होती है। अंग्रेज़ी के लिए Settings → Dictation → Recognition Language → English चुनें।
4. **TextEdit में आज़माएँ।** एक खाली दस्तावेज़ खोलें, Fn दबाए रखें और बोलें “Meet me at the west pier.” फिर Fn छोड़ें और कर्सर की जगह पर दिखाई देने वाला टेक्स्ट जाँचें।

![पहचान की भाषा, टेक्स्ट डालने का समय और अपने शब्द](../../Docs/Showcase/recognition.png)

[डिक्टेशन सेट अप करें और समस्याएँ हल करें (अंग्रेज़ी में)](../Dictation.md)

<a name="benchmarks"></a>

## डिक्टेशन कितनी तेज़ी से काम करता है?

एक ही व्यक्ति की आवाज़ में अंग्रेज़ी के 73 पाठ अंश, कुल 481 सेकंड। वॉर्म-अप के बाद Parakeet को हर क्लिप का टेक्स्ट तैयार करने में लगे समय की माध्यिका 118 मिलीसेकंड थी। इसमें माइक्रोफ़ोन से आवाज़ लेने, मॉडल लोड करने और एडिटर में टेक्स्ट दर्ज करने का समय शामिल नहीं है।

[![डिवाइस पर ही बोली की पहचान · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

नीला ग्राफ़ मॉडल का समय दिखाता है। बैंगनी ग्राफ़ में कुंजी छोड़ने से लेकर टेक्स्ट में आखिरी बदलाव तक का समय है। इस अलग अध्ययन में Echo शामिल नहीं था। [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[परीक्षण की विधि और डेटा](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## दूसरे विकल्पों से Echo की तुलना

अगर आप ऑफ़लाइन बोलकर लिखना चाहते हैं और अपनी जाँची हुई रिकॉर्डिंग से आवाज़ बनाना चाहते हैं, तो Echo चुनें। क्लाउड पर काम करने के लिए [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) देखें। अगर आप पुराने Mac पर स्थानीय डिक्टेशन चाहते हैं और ऐप को Homebrew से इंस्टॉल करना चाहते हैं, तो [FluidVoice](https://github.com/altic-dev/FluidVoice) देखें।

| डिक्टेशन सेवा | ऑफ़लाइन डिक्टेशन |
|:---|:---|
| **Echo** | **मॉडल डाउनलोड होने के बाद ऑफ़लाइन काम करता है** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Mac के मॉडल और भाषा पर निर्भर करता है |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | इंटरनेट ज़रूरी है |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | इंटरनेट ज़रूरी है |
| [Superwhisper](https://superwhisper.com/models) | स्थानीय मॉडल चुनें |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | स्थानीय मॉडल चुनें |

<a name="privacy"></a>

## इस Mac पर कौन-सा डेटा रहता है?

सेटअप के बाद बोली की पहचान आपके Mac पर ही होती है। डिक्टेशन का इतिहास और जाँच के लिए टेक्स्ट लॉग करना दो अलग-अलग सुविधाएँ हैं। दोनों डिफ़ॉल्ट रूप से चालू हैं। कम डेटा सहेजने के लिए Settings → Dictation में **Keep Dictation History** और Settings → General → Advanced में **Debug Mode** बंद करें। फ़ाइलें साझा करने से पहले उनकी सामग्री जाँच लें।

## अपने मसौदे को अपनी ही आवाज़ में सुनें

टेक्स्ट को आवाज़ में बदलने के लिए स्पीच सिंथेसिस मॉडल जोड़ें। **Voices → Create Voice** में साफ़ आवाज़ वाला क्लिप रिकॉर्ड करें या ऐसा क्लिप इंपोर्ट करें जिसे इस्तेमाल करने की आपके पास अनुमति है। आवाज़ को नाम दें और रिकॉर्डिंग में जो कहा गया है उसे हूबहू लिखें। **Read Aloud** में आवाज़ चुनें, संशोधित टेक्स्ट दर्ज करें और उसे चलाएँ।

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="रिकॉर्डिंग और उसके लिखित रूप से आवाज़ बनाना"></p>

### ड्राफ़्ट सुनें

![नमूना डेटा के साथ Echo का अंग्रेज़ी इंटरफ़ेस](../../Docs/Showcase/workspace.png)

लंबी रिकॉर्डिंग के लिए मॉडल को प्रशिक्षित करने से पहले **Studio** में हर क्लिप की समीक्षा करें। आप डाउनलोड किए गए चैट मॉडल से अपने Mac पर बातचीत करते समय भी इस आवाज़ का इस्तेमाल कर सकते हैं।

[रिकॉर्डिंग से आवाज़ बनाएँ (अंग्रेज़ी में)](../Voices.md)

## डेवलपर के लिए

Mac ऐप का इंटरफ़ेस SwiftUI से बना है। स्थानीय Python इंजन MLX की मदद से स्पीच मॉडल चलाता है। Python SDK इसी इंजन से जुड़ता है।

[सोर्स कोड से ऐप बनाएँ](../../Docs/BUILDING.md) · [Python SDK](../../SDK/Python/README.md) · [योगदान दें](../../CONTRIBUTING.md) · [सुरक्षा](../../SECURITY.md)

## लाइसेंस

Echo का अपना कोड [MIT लाइसेंस](https://github.com/iWeslie/Echo/blob/main/LICENSE) के तहत उपलब्ध है। मॉडल और साथ मिलने वाले घटकों की [अलग शर्तें](../../Docs/Licenses/THIRD_PARTY.md) हैं। Breeze के मॉडल वेट और diffq के व्यावसायिक इस्तेमाल पर पाबंदियाँ हैं।
