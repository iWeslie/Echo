import AppKit
import Foundation

@MainActor final class ClipEditHistory {
  struct Change {
    let project: String
    let clip: String
    let value: [String: Any]
    let inverse: [String: Any]
    var reversed: Change { Change(project: project, clip: clip, value: inverse, inverse: value) }
  }
  private let apply: @MainActor ([Change]) async throws -> Void
  private let changed: () -> Void
  private let busy: (Bool) -> Void
  private let failure: (String) -> Void
  private var pending: Task<Void, Never>?
  private var generation = UUID()
  init(
    apply: @escaping @MainActor ([Change]) async throws -> Void, changed: @escaping () -> Void,
    busy: @escaping (Bool) -> Void, failure: @escaping (String) -> Void
  ) {
    self.apply = apply
    self.changed = changed
    self.busy = busy
    self.failure = failure
  }
  func record(project: String, before: Clip, after: Clip, name: String, manager: UndoManager?) {
    record(
      [
        Change(
          project: project, clip: before.id, value: before.editValues, inverse: after.editValues)
      ], name: name, manager: manager)
  }
  func created(project: String, clip: Clip, manager: UndoManager?) {
    record(
      [Change(project: project, clip: clip.id, value: ["deleted": 1], inverse: ["deleted": 0])],
      name: String(localized: "建立片段"), manager: manager)
  }
  func record(_ changes: [Change], name: String, manager: UndoManager?) {
    guard !changes.isEmpty, let manager = manager ?? NSApp.mainWindow?.undoManager else { return }
    manager.registerUndo(withTarget: self) { [weak manager] target in
      MainActor.assumeIsolated {
        target.record(changes.reversed().map(\.reversed), name: name, manager: manager)
        target.enqueue(changes, manager: manager)
      }
    }
    manager.setActionName(name)
  }
  func waitUntilIdle() async { while let pending { await pending.value } }
  private func enqueue(_ changes: [Change], manager: UndoManager?) {
    let previous = pending
    let token = UUID()
    generation = token
    busy(true)
    pending = Task {
      await previous?.value
      do {
        try await apply(changes)
        changed()
      } catch {
        manager?.removeAllActions(withTarget: self)
        failure(error.localizedDescription)
      }
      if generation == token {
        pending = nil
        busy(false)
      }
    }
  }
}

extension Clip {
  var editValues: [String: Any] {
    [
      "text": text, "status": status, "seed": seed, "tags": parsedTags,
      "start_sample": start_sample ?? start_ms * 16, "end_sample": end_sample ?? end_ms * 16,
    ]
  }
}
