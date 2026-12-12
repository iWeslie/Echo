<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="أيقونة Echo على شكل موجات صوتية متراكبة"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>إملاء محلي على أجهزة Mac المزودة بشرائح Apple silicon</strong><br>
  اضغط مطولًا على Fn وأملِ النص حيث تكتب عادةً. ارفع إصبعك عن المفتاح عند الانتهاء.
</p>
<p align="center">
  <a href="#setup">تنزيل Echo</a> · <a href="#benchmarks">زمن الاستجابة</a> · <a href="#privacy">الخصوصية</a> · <a href="../../Docs/BUILDING.md">البناء من الشفرة المصدرية</a><br>
  <sub>macOS 27 أو أحدث · Apple silicon · إصدار تجريبي للمطوّرين</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <strong>العربية</strong> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <a href="README.th.md">ไทย</a>
</sub></p>

[![يتغيّر شكل موجة في Echo مع تغيّر شدة الصوت](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ شاهد جولة في الواجهة</a> · <a href="../../Docs/Showcase/echo.gif">حركة Echo</a><br>
  <sub>يستخدم الرسم المتحرك محرّك العرض في التطبيق القائم على Metal مع محاكاة مستويات الصوت. وتعرض جولة الواجهة بيانات توضيحية.</sub>
</p>

## أملِ النص في التطبيق الذي تستخدمه بالفعل

**بعد تنزيل النماذج على جهاز Mac، يمكنك الإملاء دون اتصال بالإنترنت.** يتعرّف جهازك على الكلام محليًا. لا تحتاج إلى حساب Echo أو مفتاح API لخدمة سحابية أو اشتراك.

ضع المؤشر في حقل نصي قابل للتحرير واضغط مطولًا على **Fn**. يُدخل Echo النص مباشرةً في تطبيقات Mac المتوافقة دون استخدام الحافظة. تتحرك موجة Echo مع صوتك وتتلاشى عند إفلات المفتاح.

![رسم توضيحي للإملاء في البريد والمحادثات](../../Docs/Showcase/in-apps.png)

*رسم توضيحي للإملاء في البريد والمحادثات*

### سجل الإملاء

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="واجهة Echo الإنجليزية مع بيانات توضيحية" width="100%">
</picture>

تتعامل بعض برامج التحرير مع إدخال النص بطريقة مختلفة. إذا تعذّر على Echo إدراج النص، فابحث عنه في شريط الاسترداد في صفحة Dictation. هذا الإصدار التجريبي لا يدعم الحقول المحمية، وقد لا يعمل مع بعض التطبيقات.

<a name="setup"></a>

## من أول تشغيل إلى أول جملة

ما زال تطوير هذا الإصدار التجريبي مستمرًا. إلى أن تتوفّر صورة القرص، اتّبع [دليل البناء من الشفرة المصدرية](../../Docs/BUILDING.md). تستخدم نُسخ الاختبار المحلية توقيعًا من نوع ad hoc ولم تخضع للتوثيق من Apple.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> نزّل صورة القرص المخصّصة لأجهزة Apple silicon من صفحة [Releases](https://github.com/iWeslie/Echo/releases) عند توفّرها. اسحب Echo إلى مجلد Applications ثم افتحه. تتضمّن الحزمة محرّك معالجة الكلام وبيئة تشغيل Python. لا تحتاج إلى تثبيت Xcode أو Homebrew أو Python بشكل منفصل.

1. **نزّل النماذج.** للإملاء، ابدأ بتنزيل Speech Recognition وVoice Activity Detection. يتطلّب التنزيل الأول اتصالًا بالإنترنت.
2. **امنح الأذونات.** في قسم Privacy & Security في macOS، فعّل أذونات Microphone وInput Monitoring وAccessibility لتطبيق Echo. تتيح هذه الأذونات للتطبيق سماع صوتك ورصد الضغط على Fn وإدراج النص.
3. **اختر اللغة.** تفتح الواجهة بالإنجليزية وتدعم أيضًا الصينية المبسّطة. لغة التعرّف على الكلام الافتراضية هي الصينية. لاختيار الإنجليزية، انتقل إلى Settings → Dictation → Recognition Language → English.
4. **جرّب الإملاء في TextEdit.** افتح مستندًا فارغًا واضغط مطولًا على Fn وقل “Meet me at the west pier.” ثم أفلت مفتاح Fn وراجع النص في موضع المؤشر.

![لغة التعرف وتوقيت الإدخال والكلمات المخصصة](../../Docs/Showcase/recognition.png)

[إعداد الإملاء وحل المشكلات (بالإنجليزية)](../Dictation.md)

<a name="benchmarks"></a>

## ما سرعة الإملاء؟

استخدمنا على جهاز Mac بشريحة M4 صوتًا اصطناعيًا لقراءة 20 جملة بالصينية و20 بالإنجليزية. قسنا الزمن من محاكاة إفلات مفتاح الكرة الأرضية حتى استقرار النص في نافذة TextEdit من دون الضغط على مفتاح الرجوع. بلغ الوسيط 87 مللي ثانية والمئين 95 نحو 231 مللي ثانية.

في اختبار منفصل، ضغطنا على مفتاح الرجوع فور إفلات مفتاح الكرة الأرضية. ظهرت الجمل الأربعون كاملة (40/40)، وتلا كلًّا منها فاصل سطر واحد.

في كل مجموعة، طابقت 39 جملة نص التعرّف النهائي حرفًا بحرف. في الجملة المتبقية، غيّر TextEdit الحرف الأول من جملة إنجليزية تلقائيًا إلى حرف كبير فقط. شمل حساب الزمن هذه الجملة في كلتا المجموعتين. خضعت التطبيقات الأخرى لاختبارات مستقلة. بسبب ضغط الذاكرة، تخطّى Echo المراجعة الثانية الاختيارية في جميع المحاولات الثمانين.

[![المقارنة والمصادر · Echo · Typeless · Wispr Flow](../Benchmarks/live.svg)](../Benchmarks/MacApps.md)

[المقارنة والمصادر](../Benchmarks/MacApps.md) · [CSV · 80 محاولة](../Benchmarks/textedit.csv)

<a name="privacy"></a>

## ما البيانات التي تبقى على جهاز Mac هذا؟

بعد الإعداد، يتعرّف الجهاز على الكلام محليًا. يُفعَّل سجل الإملاء وتسجيل النصوص لأغراض التشخيص افتراضيًا، ولكلّ منهما إعداد مستقل. للحدّ من الاحتفاظ بالبيانات، أوقف **Keep Dictation History** في Settings → Dictation وأوقف **Debug Mode** في Settings → General → Advanced. راجع محتويات الملفات قبل مشاركتها.

## استمع إلى مسوّدتك بصوتك

أضف نموذجًا لتحويل النص إلى كلام. في **Voices → Create Voice**، سجّل مقطعًا صوتيًا واضحًا أو استورد مقطعًا لديك إذن باستخدامه. سمِّ الصوت وأدخل نص التسجيل حرفيًا. اختر الصوت في **Read Aloud**، ثم أدخل النص بعد مراجعته وشغّله.

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="إنشاء صوت من تسجيل ونص مطابق"></p>

### قراءة المسودة بصوت عالٍ

![واجهة Echo الإنجليزية مع بيانات توضيحية](../../Docs/Showcase/workspace.png)

![اختيار نبرة القراءة في Breeze](../Showcase/styles.png)

للتسجيلات الطويلة، استخدم **Studio** لمراجعة كل مقطع قبل التدريب. ويمكنك أيضًا استخدام الصوت في محادثة محلية مع نموذج دردشة نزّلته على جهازك.

[إنشاء صوت من تسجيل (بالإنجليزية)](../Voices.md)

## للمطوّرين

تستخدم واجهة تطبيق Mac إطار SwiftUI. ويشغّل محرّك Python المحلي نماذج الكلام باستخدام MLX. وتتّصل به حزمة تطوير Python.

[البناء من الشفرة المصدرية](../../Docs/BUILDING.md) · [حزمة تطوير Python](../../SDK/Python/README.md) · [المساهمة في التطوير](../../CONTRIBUTING.md) · [الأمان](../../SECURITY.md)

## الترخيص

تخضع شفرة Echo الخاصة به [لترخيص MIT](https://github.com/iWeslie/Echo/blob/main/LICENSE). وتخضع النماذج والمكوّنات المرفقة [لشروط منفصلة](../../Docs/Licenses/THIRD_PARTY.md). تنطبق قيود على الاستخدام التجاري لأوزان نموذج Breeze ومكتبة diffq.
