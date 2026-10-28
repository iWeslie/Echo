import AppKit
import SwiftUI

/// Read the actual window, rather than a split view's temporarily oversized layout proposal.
struct WindowWidthReader: NSViewRepresentable {
  @Binding var width: CGFloat
  final class ReaderView: NSView {
    var changed: ((CGFloat) -> Void)?
    private var observer: NSObjectProtocol?
    override func viewDidMoveToWindow() {
      super.viewDidMoveToWindow()
      invalidate()
      guard let window else { return }
      observer = NotificationCenter.default.addObserver(
        forName: NSWindow.didResizeNotification, object: window, queue: .main
      ) { [weak self] _ in
        Task { @MainActor in self?.publish() }
      }
      publish()
    }
    func publish() {
      guard let width = window?.contentLayoutRect.width, width > 0 else { return }
      DispatchQueue.main.async { [weak self] in self?.changed?(width) }
    }
    func invalidate() {
      if let observer { NotificationCenter.default.removeObserver(observer) }
      observer = nil
    }
  }
  func makeNSView(context: Context) -> ReaderView { ReaderView(frame: .zero) }
  func updateNSView(_ view: ReaderView, context: Context) {
    view.changed = { value in if width != value { width = value } }
    view.publish()
  }
  static func dismantleNSView(_ view: ReaderView, coordinator: ()) { view.invalidate() }
}
