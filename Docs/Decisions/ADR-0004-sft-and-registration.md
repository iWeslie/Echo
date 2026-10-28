# ADR-0004: Entirely local voice adaptation

## Decision

The user's direct clarification on 2026-10-18 supersedes the attached reference's cloud and remote SFT sections. ASR, open-source language model replies and TTS all execute on the Mac. No Claude account, API key, SSH configuration, upload or remote CUDA host is required.

The application creates zero-shot voices from local reference recordings, supports multiple reference expressions, evaluates locally and exports reusable datasets. Remote training code and UI have been removed; legacy remote training routes return a clear discontinued response.

## Consequences

A local dataset export is not a completed fine-tuning run. No trained checkpoint or remote training acceptance is claimed. Voice files, recordings and model inference remain local; the optional user-enabled robot bridge has its own authenticated local-network listener.
