# ADR-0005: Conservative text insertion and InputMethodKit

## Decision
Lock the target accessibility element when starting dictation. Read only the text before its selected range, and refuse secure fields or secure event input. Commit only stable prefixes. Use AX selected-text replacement first; for the currently focused target app use a pasteboard transaction that preserves all original formats and restores only if no newer user copy occurred. If focus changed and AX cannot write, copy the result instead of sending keystrokes to a different app.

Full marked-text rewriting requires InputMethodKit and a separately installed input source. Keep it out of this release. Unicode-keyboard fallback with temporary input-source switching and per-app rules are implemented; actual compatibility testing still requires the user-granted permissions. The current app does not claim that all target applications have passed.

## Consequences
A final hypothesis that revises committed text can use an explicit corrected-result replacement. The app retains the original text and avoids silently editing another app after focus changes. Cross-app correctness must be proven after system permissions are authorized.
