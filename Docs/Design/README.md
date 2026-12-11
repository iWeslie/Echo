# App 图标

源文件：`Echo/Resources/AppIcon.icon`（Icon Composer 格式，Xcode 27 直接编译）。

- **图形**：取自听写时的 SiriGlass 波形。蓝、红两个主峰，中间一个绿色小峰，一条细白中线贯穿左右。三色按加色叠加：蓝+红为粉，蓝+绿为青，三色重合处为白。平面定稿（深色底）见 `AppIcon-flat-reference-1024.png`。
- **图层**：四个 1024 画布的纯白剪影，颜色由 `icon.json` 的填充给出，混合模式都是 `plus-lighter`。
  - `Line`（`line.svg`）：中线，55% 白，不加玻璃，保持锐利。
  - `Green`、`Red`、`Blue`（同名 svg）：三个波形，同在一个组里。
- **玻璃**：只在三色组上开启，力度很轻。`glass: true`、`specular: true`、`lighting: combined`（三层按一个整体打边缘高光，重叠区内部保持干净；`individual` 会在中线上留下小斑点）、阴影 `layer-color` 0.25（波形下方一点同色微光，不用深色投影）、`translucency` 关闭（开启后颜色会发灰）。
- **背景**：按外观分两套，写在 `fill-specializations` 里。默认（浅色）是白底（#FFFFFF → #F0F1F5），深色外观是近黑底（#121216 → #050507）。着色、透明外观由系统生成。
- **白底上的差别**：三色组先在组内加色混合，再整体盖到背景上，所以单色和粉、青重叠色与深色版相同；三色重合的白色核心与白底融为一体，白色中线在白底上不可见，波形两端收成尖。
- **预览**：`AppIcon-preview-1024.png` 和 `AppIcon-preview-256.png` 是 Icon Composer 渲染器（`ictool`）的默认（白底）输出，`AppIcon-preview-dark-1024.png` 是深色输出，都已转成 sRGB。`plus-lighter` 在 Display P3 里计算，所以蓝绿重叠的青色比平面稿略浅（#71FFFF 对 #3EFFFF），三个单色与平面稿一致。

```bash
ICTOOL="/Applications/Xcode.app/Contents/Applications/Icon Composer.app/Contents/Executables/ictool"
"$ICTOOL" Echo/Resources/AppIcon.icon --export-image --output-file out.png \
  --platform macOS --rendition Default --width 1024 --height 1024 --scale 1
```

`--rendition` 可选 `Default`、`Dark`、`TintedLight`、`TintedDark`、`ClearLight`、`ClearDark`。修改后用 Icon Composer 打开 `.icon` 或用上面的命令检查各外观，再重新构建。

## 菜单栏图标

`Echo/Resources/Assets.xcassets` 里的两个模板图（SVG，随菜单栏自动着色），形状取自 App 图标的三个峰：

- `MenuBarWave`（24×16 pt）：待机。
- `MenuBarWaveActive`（24×16 pt，与待机相同）：正在听写，圆角底块里镂空出波形。两个状态的点尺寸必须相同，否则听写开始和结束时菜单栏项目会变宽变窄，把旁边的图标挤开；`NavigationTests` 里有一项测试核对。

由 `EchoApp.swift` 的 `MenuBarExtra` 按 `capturingDictation` 切换。

## 旧图标与设计稿

- `Legacy/AppIcon-bars.icon`：上一版蓝紫底声波条加托架图标。`Legacy/` 里另有更早的青绿色图标。
- `RGB-Waves/`、`Studies-15/`、`Echo-Pulse.icon`：本次改版过程中的设计稿。
