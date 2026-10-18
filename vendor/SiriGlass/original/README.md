# SiriGlass

iOS 9 Siri 波形光效，悬浮在 macOS 26/27 桌面底部，真实麦克风音量驱动，Metal 渲染。
没有外壳、没有按钮——只有一条光，背后的桌面会随波形大小被动态模糊。

    ./build.sh            # 构建并启动
    NO_OPEN=1 ./build.sh  # 只构建
    SIRIGLASS_DEMO=1 build/SiriGlass.app/Contents/MacOS/SiriGlass  # 演示模式：合成的说话电平，不用麦克风
    SIRIGLASS_BLUR=0 build/SiriGlass.app/Contents/MacOS/SiriGlass  # 关闭边缘模糊，只保留纯光效
    SIRIGLASS_LIFT=380 build/SiriGlass.app/Contents/MacOS/SiriGlass  # 把面板上抬 380pt，方便在大段文字上看效果
    SIRIGLASS_PERF=1 build/SiriGlass.app/Contents/MacOS/SiriGlass  # 每 2 秒打印帧率、主线程/GPU 每帧耗时、蒙版重建次数

- 首次启动会弹出麦克风授权。ad-hoc 签名每次重新构建签名都会变，系统可能会再问一次。
- 被拒绝时会显示「需要麦克风权限 · 打开设置」。
- Esc 或 ⌘Q 退出；按住光带可拖动。
- 调灵敏度：AudioLevelMonitor.swift 里的 floorDB / ceilDB。
- 调光感：WaveRenderer.swift 着色器里的辉光半径（4pt）、core（亮度）、aa（边缘柔度）。
- 调模糊：PanelContent.swift 的 WaveContainerView —— maxRadius（最大模糊半径，3pt）、updateBlur 里的 coreWidth（重模糊核宽度，2.5pt）、tailWeight（长尾强度，0.35）、band（长尾长度，36pt）。
- 性能（M 系列、60Hz 内建屏实测）：主线程每帧约 0.17ms，进程 CPU 约 3%，0 掉帧。
  - CAMetalDisplayLink 出帧：系统直接递来 drawable，主线程不等待；刷新率跟随屏幕上限，静音 2 秒后降到 30fps，窗口被完全遮挡时停帧。
  - 曲线高度只和横坐标有关：先用 compute pass 每列算一次，片元只查表，辉光可见范围之外的像素直接返回。
  - 模糊蒙版：查表代替 exp/pow、上下镜像只算一半、包络变化不足 0.05pt 时不重建也不提交，最多 60Hz。
- 背景模糊用的是系统私有的 CABackdropLayer + variableBlur（与 iOS 渐变模糊同款的可变半径高斯模糊，无染色）。只适合自用构建，不能上架 App Store；不可用时自动退化为纯光效。

结构：
- App.swift — 入口、透明 NSPanel（640×168pt，底部居中）
- AudioLevelMonitor.swift — AVAudioEngine tap → vDSP RMS → dBFS → 0...1
- WaveModel.swift — iOS 9 曲线的生成/消散状态机（CPU，极轻）
- WaveRenderer.swift — CAMetalDisplayLink 驱动；每列 compute + 解析式 MSL 片元着色器（EDR、加色、AA、辉光）
- PanelContent.swift — SwiftUI 内容 + 只在波形轮廓外侧窄带里的可变半径背景模糊（ease-in-out 过渡）、遮挡暂停
- PerfStats.swift — SIRIGLASS_PERF=1 时的性能日志
