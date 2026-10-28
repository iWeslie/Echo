# App 图标

源文件：`VoiceDock/Resources/AppIcon.icon`（Icon Composer 格式，Xcode 27 直接编译）。

- **图形**：五根圆角声波条坐在麦克风托架上。声波代表语音合成与音色，托架同时指代麦克风（听写）与 "Dock"。整体轮廓在 16–32 px 仍可辨认。
- **图层**：`Waveform`（前景，白→淡蓝渐变，玻璃 + 高光）与 `Cradle`（托架、立杆、底座合并为一条连续轮廓，85% 白，玻璃 + 半透明）。图形只提供纯白剪影，Liquid Glass 的折射、高光、阴影、圆角与深色/着色/透明外观变体由系统生成。
- **背景**：蓝紫线性渐变（#6680FF → #4D35E0），与 App 的 AccentColor（#5854F0，深色 #7E7AFF）一致。
- **预览**：`AppIcon-preview-1024.png` 为系统渲染结果（NSWorkspace 从编译后的 App 读取）。

修改图形后用 Icon Composer 打开 `.icon` 检查各外观，再重新构建。旧版青绿色图标保留在 `Legacy/`。
