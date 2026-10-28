# ADR-0007: Native maintenance and content-pinned alternate downloads

Use the window UndoManager for studio edits, synchronously registering inverse actions while queueing HTTP writes in order. Creation uses reversible visibility; failed writes clear stale history and report a native alert.

Project relocation copies to staging, backs SQLite up consistently including committed WAL, validates hashes and database integrity, switches the stable logical path, and retains the original copy. Mutating HTTP requests and active jobs prevent migration; job cancellation remains available. Imported source media stays at its original location.

ModelScope downloads use the same public repository names, independently of Hugging Face-compatible mirrors. Its branch may differ from the HF commit, so the engine validates every file against the release's 74 pinned SHA-256 hashes and sizes. Invalid content never replaces an installed file. Range resume is supported. Auxiliary models retain publisher download locations. This is a file-download preference; inference stays on the Mac. Seven real configuration downloads were verified; a second complete download of all large weights was not repeated.

Primary implementation references: [ModelScope download client](https://github.com/modelscope/modelscope_hub/blob/main/src/modelscope_hub/_download.py) and the [published MLX Qwen model](https://modelscope.cn/models/mlx-community/Qwen3-4B-Instruct-2507-4bit).

Calibration excludes seed clips from validation, requires 50 positive and 50 negative human labels, and leaves each negative query out of its own negative bank. The report shows ROC, distribution and the threshold achieving at least 90 percent recall on that labelled set. This is not a guarantee on unseen media.

Self-test runs actual codec, media tool and active model loads. Missing or intentionally untested models remain pending. Microphone and insertion tests require the user's macOS permissions; no test automatically grants them.
