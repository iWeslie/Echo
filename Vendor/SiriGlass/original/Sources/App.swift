// App.swift — 入口 + 浮动的纯光效面板（Metal 波形）
import AppKit
import SwiftUI

@main
final class AppDelegate: NSObject, NSApplicationDelegate {
    private var panel: SiriPanel?
    private let audio = AudioLevelMonitor()

    static func main() {
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        app.setActivationPolicy(.regular)
        withExtendedLifetime(delegate) { app.run() }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        installMainMenu()
        let panel = SiriPanel(audio: audio)
        panel.orderFrontRegardless()
        panel.placeAtBottomCenter()      // 排到前台后再定位，避免被初次布局挪走
        panel.makeKey()
        self.panel = panel
        NSApp.activate()
        audio.start()
    }

    func applicationWillTerminate(_ notification: Notification) {
        audio.stop()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    private func installMainMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem()
        main.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "退出 SiriGlass",
                        action: #selector(NSApplication.terminate(_:)),
                        keyEquivalent: "q")
        appItem.submenu = appMenu
        NSApp.mainMenu = main
    }
}

/// 无边框、不抢焦点、悬浮在所有桌面之上的「光带」面板。
/// 没有外壳：窗口全透明，只有 Metal 渲染的光效，以及背后跟随波形大小动态变化的模糊。
final class SiriPanel: NSPanel {
    static let size = NSSize(width: 640, height: 168)

    init(audio: AudioLevelMonitor) {
        super.init(contentRect: NSRect(origin: .zero, size: Self.size),
                   styleMask: [.borderless, .nonactivatingPanel, .fullSizeContentView],
                   backing: .buffered,
                   defer: false)

        isFloatingPanel = true
        level = .floating
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false                       // 没有实体外形，不要窗口阴影
        isMovableByWindowBackground = true
        hidesOnDeactivate = false
        isRestorable = false
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]

        let root = NSView(frame: NSRect(origin: .zero, size: Self.size))
        root.wantsLayer = true
        root.layer?.backgroundColor = .clear

        let host = NSHostingView(rootView: PanelContent(audio: audio))
        host.sizingOptions = []                          // 不让 SwiftUI 反向改窗口尺寸
        host.frame = root.bounds
        host.autoresizingMask = [.width, .height]
        root.addSubview(host)

        contentView = root

        // 分辨率 / 外接显示器变化后重新贴底居中
        NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification,
            object: nil, queue: .main
        ) { [weak self] _ in self?.placeAtBottomCenter() }
    }

    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }

    /// Esc 退出
    override func cancelOperation(_ sender: Any?) {
        NSApp.terminate(nil)
    }

    func placeAtBottomCenter() {
        guard let screen = NSScreen.main ?? NSScreen.screens.first else { return }
        let vf = screen.visibleFrame
        // SIRIGLASS_LIFT=<pt>：把面板往上抬，方便在大段文字上调试效果
        let lift = CGFloat(Double(ProcessInfo.processInfo.environment["SIRIGLASS_LIFT"] ?? "") ?? 0)
        setFrame(NSRect(x: (vf.midX - Self.size.width / 2).rounded(),
                        y: vf.minY + lift,        // 光带中线距底边 84pt
                        width: Self.size.width, height: Self.size.height),
                 display: true)
    }
}
