# ADR-0006: Native macOS workspace

The user's requested redesign replaces the custom dashboard-like page shell with system navigation and controls. Use NavigationSplitView, List, Table, toolbar, searchable, inspector, split views, grouped Form and a separate Settings scene. Avoid a repeated custom rounded-card hierarchy, hard-coded accent colors or a root scroll view that forces every tool into a web page layout.

macOS 27 SDK supplies the current appearance for standard controls. Use explicit glass only for the floating dictation control, with an availability fallback. Use system typography and semantic colors. Waveforms, speaker lanes and playheads remain specialized Canvas content.

Preserve local inference actions while moving them into native toolbars, tables, inspectors and modal forms. Keep editable drafts when navigating. Keyboard menu order matches sidebar order. UI and system integration evidence is tracked in UI-ACCEPTANCE.md; a successful compile is not interactive acceptance.

GitHub's current Xcode 27 arm64 runner is used for CI configuration: https://github.blog/changelog/2026-10-15-xcode-27-runner-image-generally-available/ . Local Debug/Release and XCTest evidence remains separate from an unexecuted hosted CI run.
