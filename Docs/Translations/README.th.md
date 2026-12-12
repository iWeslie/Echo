<p align="center"><img src="../../Docs/Showcase/icon.png" width="198" alt="ไอคอน Echo รูปคลื่นเสียงซ้อนกันหลายชั้น"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>พิมพ์ด้วยเสียงบน Mac ที่ใช้ Apple silicon โดยประมวลผลในเครื่อง</strong><br>
  กด Fn ค้างไว้แล้วพูดตรงตำแหน่งที่ต้องการพิมพ์ ปล่อยปุ่มเมื่อพูดจบ
</p>
<p align="center">
  <a href="#setup">ดาวน์โหลด Echo</a> · <a href="#benchmarks">เวลาแฝง</a> · <a href="#privacy">ความเป็นส่วนตัว</a> · <a href="../../Docs/BUILDING.md">สร้างจากซอร์สโค้ด</a><br>
  <sub>macOS 27 ขึ้นไป · Apple silicon · รุ่นพรีวิวสำหรับนักพัฒนา</sub>
</p>

<p align="center"><sub>
  <a href="../../README.md">English</a> · <a href="../../README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.it.md">Italiano</a> · <a href="README.ko.md">한국어</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.pt-BR.md">Português (BR)</a><br>
  <a href="README.nl.md">Nederlands</a> · <a href="README.pl.md">Polski</a> · <a href="README.tr.md">Türkçe</a> · <a href="README.uk.md">Українська</a> · <a href="README.ru.md">Русский</a> · <a href="README.ar.md">العربية</a> · <a href="README.hi.md">हिन्दी</a> · <a href="README.id.md">Bahasa Indonesia</a> · <a href="README.vi.md">Tiếng Việt</a> · <strong>ไทย</strong>
</sub></p>

[![รูปคลื่น ของ Echo เคลื่อนไหวตามระดับเสียง](../../Docs/Showcase/dictation.gif)](../../Docs/Showcase/tour.mp4)

<p align="center">
  <a href="../../Docs/Showcase/tour.mp4">▶ ชมวิดีโอแนะนำหน้าจอการใช้งาน</a> · <a href="../../Docs/Showcase/echo.gif">ภาพเคลื่อนไหวของ Echo</a><br>
  <sub>ภาพเคลื่อนไหวใช้ระบบเรนเดอร์ Metal ของแอปกับระดับเสียงจำลอง วิดีโอแนะนำหน้าจอใช้ข้อมูลตัวอย่าง</sub>
</p>

## พิมพ์ด้วยเสียงในแอปที่ใช้เป็นประจำ

**เมื่อดาวน์โหลดโมเดลลง Mac แล้ว คุณจะพิมพ์ด้วยเสียงแบบออฟไลน์ได้** Mac จะประมวลผลการรู้จำเสียงพูดในเครื่อง คุณไม่จำเป็นต้องมีบัญชี Echo คีย์ API ของบริการคลาวด์ หรือสมัครสมาชิก

วางเคอร์เซอร์ในช่องที่แก้ไขข้อความได้แล้วกด **Fn** ค้างไว้ Echo จะป้อนข้อความลงในแอป Mac ที่รองรับโดยตรงโดยไม่ใช้คลิปบอร์ด รูปคลื่น Echo จะเคลื่อนไหวตามเสียงพูดและค่อย ๆ จางหายเมื่อปล่อยปุ่ม

![ภาพตัวอย่างการพูดเพื่อพิมพ์ในอีเมลและแชต](../../Docs/Showcase/in-apps.png)

*ภาพตัวอย่างการพูดเพื่อพิมพ์ในอีเมลและแชต*

### ประวัติการพูดเพื่อพิมพ์

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../Docs/Showcase/history-dark.png">
  <img src="../../Docs/Showcase/history-light.png" alt="หน้าจอ Echo ภาษาอังกฤษพร้อมข้อมูลตัวอย่าง" width="100%">
</picture>

โปรแกรมแก้ไขข้อความบางตัวจัดการข้อความด้วยวิธีเฉพาะ หาก Echo ป้อนข้อความไม่ได้ ให้ดูแถบแจ้งเตือนเพื่อกู้คืนข้อความใน Dictation รุ่นพรีวิวนี้ยังไม่รองรับช่องป้อนข้อมูลที่มีการป้องกันและไม่รับประกันว่าจะใช้ได้กับทุกแอป

<a name="setup"></a>

## จากการเปิดแอปครั้งแรกจนถึงประโยคแรก

รุ่นพรีวิวนี้ยังอยู่ระหว่างการพัฒนา ในระหว่างที่ยังไม่มีไฟล์ดิสก์อิมเมจ ให้ทำตาม[คู่มือการสร้างแอปจากซอร์สโค้ด](../../Docs/BUILDING.md) รุ่นทดสอบที่สร้างในเครื่องใช้การลงนามแบบ ad hoc และยังไม่ผ่านการรับรองจาก Apple

```sh
git clone https://github.com/iWeslie/Echo.git
```

> เมื่อมีไฟล์ดิสก์อิมเมจสำหรับ Apple silicon ให้ดาวน์โหลดจาก [Releases](https://github.com/iWeslie/Echo/releases) แล้วลาก Echo ไปไว้ในโฟลเดอร์ Applications และเปิดแอป แพ็กเกจแอปมีระบบประมวลผลเสียงและรันไทม์ Python มาให้แล้ว จึงไม่ต้องติดตั้ง Xcode, Homebrew หรือ Python แยกต่างหาก

1. **ดาวน์โหลดโมเดล** สำหรับการพิมพ์ด้วยเสียง ให้เริ่มจาก Speech Recognition และ Voice Activity Detection การดาวน์โหลดครั้งแรกต้องเชื่อมต่ออินเทอร์เน็ต
2. **อนุญาตการเข้าถึง** เปิด Microphone, Input Monitoring และ Accessibility ใน Privacy & Security ของ macOS เพื่อให้ Echo รับเสียงพูด ตรวจจับการกด Fn และป้อนข้อความได้
3. **เลือกภาษา** หน้าจอเริ่มต้นเป็นภาษาอังกฤษและรองรับภาษาจีนตัวย่อด้วย ระบบรู้จำเสียงพูดตั้งค่าเริ่มต้นเป็นภาษาจีน หากต้องการใช้ภาษาอังกฤษ ให้เลือก Settings → Dictation → Recognition Language → English
4. **ลองใช้ใน TextEdit** เปิดเอกสารเปล่า กด Fn ค้างไว้แล้วพูดว่า “Meet me at the west pier.” ปล่อย Fn แล้วตรวจสอบข้อความที่ตำแหน่งเคอร์เซอร์

![ภาษาที่ใช้รู้จำเสียง จังหวะการแทรกข้อความ และคำศัพท์ส่วนตัว](../../Docs/Showcase/recognition.png)

[ตั้งค่าการป้อนตามคำบอกและแก้ไขปัญหา (ภาษาอังกฤษ)](../Dictation.md)

<a name="benchmarks"></a>

## พิมพ์ด้วยเสียงได้เร็วแค่ไหน

ใช้คลิปเสียงอ่านภาษาอังกฤษ 73 คลิปจากผู้อ่านคนเดียว รวม 481 วินาที หลังอุ่นเครื่องแล้ว ค่ามัธยฐานของเวลาที่ Parakeet ใช้ถอดเสียงต่อคลิปอยู่ที่ 118 มิลลิวินาที การวัดนี้ไม่รวมเวลารับเสียงจากไมโครโฟน โหลดโมเดล หรือแทรกข้อความในโปรแกรมแก้ไขข้อความ

[![รู้จำเสียงพูดในเครื่อง · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](../../Docs/Benchmarks/english.svg)](../../Docs/Benchmarks/README.md)

สีฟ้าแสดงเวลาประมวลผลของโมเดล สีม่วงมาจากการศึกษาอีกชุดที่วัดเวลาตั้งแต่ปล่อยปุ่มจนถึงการแก้ไขข้อความครั้งสุดท้าย การศึกษาชุดนั้นไม่ได้ทดสอบ Echo [Typeless · Wispr Flow · Voxt · VoiceInk](../Benchmarks/MacApps.md)

[วิธีวัดและข้อมูล](../../Docs/Benchmarks/README.md) · [CSV](../../Docs/Benchmarks/english.csv)

## เปรียบเทียบ Echo กับแอปอื่น

เลือก Echo หากต้องการพิมพ์ด้วยเสียงแบบออฟไลน์และสร้างเสียงจากคลิปที่คุณตรวจสอบเอง หากต้องการประมวลผลบนคลาวด์ ลองดู [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) หากต้องการพิมพ์ด้วยเสียงในเครื่องบน Mac รุ่นเก่าและติดตั้งผ่าน Homebrew ลองดู [FluidVoice](https://github.com/altic-dev/FluidVoice)

| บริการพิมพ์ด้วยเสียง | พิมพ์ด้วยเสียงแบบออฟไลน์ |
|:---|:---|
| **Echo** | **ใช้งานออฟไลน์ได้หลังดาวน์โหลดโมเดล** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | ขึ้นอยู่กับรุ่นของ Mac และภาษา |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | ต้องเชื่อมต่ออินเทอร์เน็ต |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | ต้องเชื่อมต่ออินเทอร์เน็ต |
| [Superwhisper](https://superwhisper.com/models) | เลือกโมเดลในเครื่อง |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | เลือกโมเดลในเครื่อง |

<a name="privacy"></a>

## ข้อมูลใดบ้างที่เก็บไว้ใน Mac เครื่องนี้

หลังตั้งค่าเสร็จ ระบบจะรู้จำเสียงพูดในเครื่อง ประวัติการพิมพ์ด้วยเสียงและบันทึกข้อความเพื่อการวินิจฉัยแยกจากกันและเปิดไว้ทั้งคู่ตามค่าเริ่มต้น หากต้องการจำกัดการเก็บข้อมูล ให้ปิดทั้ง **Keep Dictation History** ใน Settings → Dictation และ **Debug Mode** ใน Settings → General → Advanced ตรวจสอบเนื้อหาไฟล์ก่อนแชร์เสมอ

## ฟังข้อความฉบับร่างด้วยเสียงของคุณเอง

เพิ่มโมเดลสังเคราะห์เสียง ใน **Voices → Create Voice** ให้บันทึกหรือนำเข้าคลิปเสียงที่ชัดเจนและคุณมีสิทธิ์ใช้ ตั้งชื่อเสียงและกรอกข้อความให้ตรงกับคำพูดในคลิปทุกคำ เลือกเสียงนั้นใน **Read Aloud** กรอกข้อความที่แก้ไขแล้วกดเล่น

<p align="center"><img src="../../Docs/Showcase/create-voice.png" width="600" alt="สร้างเสียงจากไฟล์บันทึกเสียงและข้อความถอดเสียง"></p>

### ฟังฉบับร่าง

![หน้าจอ Echo ภาษาอังกฤษพร้อมข้อมูลตัวอย่าง](../../Docs/Showcase/workspace.png)

หากเป็นไฟล์เสียงยาว ให้ใช้ **Studio** ตรวจสอบทีละคลิปก่อนฝึกโมเดล เมื่อดาวน์โหลดโมเดลสนทนาแล้ว คุณยังใช้เสียงนี้สนทนากับโมเดลในเครื่องได้ด้วย

[สร้างเสียงจากไฟล์บันทึก (ภาษาอังกฤษ)](../Voices.md)

## สำหรับนักพัฒนา

แอป Mac สร้างด้วย SwiftUI ระบบ Python ในเครื่องใช้ MLX เพื่อเรียกใช้โมเดลเสียง และ Python SDK เชื่อมต่อกับระบบนี้

[สร้างจากซอร์สโค้ด](../../Docs/BUILDING.md) · [Python SDK](../../SDK/Python/README.md) · [ร่วมพัฒนา](../../CONTRIBUTING.md) · [ความปลอดภัย](../../SECURITY.md)

## สัญญาอนุญาต

โค้ดที่ Echo พัฒนาขึ้นเองใช้[สัญญาอนุญาต MIT](https://github.com/iWeslie/Echo/blob/main/LICENSE) โมเดลและส่วนประกอบที่มาพร้อมแอปมี[ข้อกำหนดแยกต่างหาก](../../Docs/Licenses/THIRD_PARTY.md) น้ำหนักโมเดล Breeze และ diffq จำกัดการใช้งานเฉพาะเพื่อวัตถุประสงค์ที่ไม่ใช่เชิงพาณิชย์
