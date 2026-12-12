# 归档脚本索引

[返回交接入口](README.md) · [基线源码](https://github.com/iWeslie/Echo/tree/1d706ce7127439c4842c89792d007180d8b6d467/Tools)

每行对应原 `Tools/` 下的一个文件，编号指向讲解该实验的交接文档。最后一列只列出源码中显式导入的同目录 Python 模块，省略扩展名。引擎、外部库、运行时按路径加载的文件和样本另查对应章节。

## 共享研究包（73 个）

| 原文件 | 交接 | 直接导入的工具 |
|---|---|---|
| `breeze_acoustic_pipeline.py` | [21](21-wave-and-scheduling.md) | — |
| `breeze_ane_proposal.py` | [13](13-coreml-ane.md) | `breeze_native_prefix`、`breeze_proposal_distill`、`breeze_quantized_rejection`、`breeze_rejection_frame` |
| `breeze_bandwidth_probe.py` | [12](12-metal-kernels.md) | — |
| `breeze_burst_probe.py` | [21](21-wave-and-scheduling.md) | — |
| `breeze_causal_attention_probe.py` | [11](11-speculative-verification.md) | — |
| `breeze_cdf_calibration.py` | [10](10-proposal-data.md) | `breeze_early_calibration`、`breeze_proposal_distill` |
| `breeze_certified_gemv.py` | [12](12-metal-kernels.md) | — |
| `breeze_codec_overlap_probe.py` | [21](21-wave-and-scheduling.md) | — |
| `breeze_coreml_probe.py` | [13](13-coreml-ane.md) | — |
| `breeze_cpu_wave.py` | [21](21-wave-and-scheduling.md) | `breeze_proposal_distill` |
| `breeze_depth_jacobi_probe.py` | [11](11-speculative-verification.md) | — |
| `breeze_depth_tune.py` | [12](12-metal-kernels.md) | `breeze_performance` |
| `breeze_distribution_probe.py` | [10](10-proposal-data.md) | — |
| `breeze_draft_calibration.py` | [10](10-proposal-data.md) | `breeze_mse_quantization`、`breeze_proposal_distill` |
| `breeze_early_calibration.py` | [10](10-proposal-data.md) | `breeze_proposal_distill`、`breeze_transition_proposal` |
| `breeze_early_frame.py` | [11](11-speculative-verification.md) | `breeze_early_calibration`、`breeze_reused_layers`、`breeze_scalar_verifier` |
| `breeze_encoder_residency_probe.py` | [21](21-wave-and-scheduling.md) | — |
| `breeze_entropy_gemv.py` | [12](12-metal-kernels.md) | — |
| `breeze_exact_gemv_probe.py` | [12](12-metal-kernels.md) | — |
| `breeze_fma_probe.py` | [12](12-metal-kernels.md) | `breeze_performance` |
| `breeze_frame_probe.py` | [12](12-metal-kernels.md)、[21](21-wave-and-scheduling.md) | — |
| `breeze_gemv_probe.py` | [12](12-metal-kernels.md) | — |
| `breeze_gpu_profile.py` | [12](12-metal-kernels.md)、[21](21-wave-and-scheduling.md) | `breeze_proposal_distill` |
| `breeze_guidance_probe.py` | [12](12-metal-kernels.md) | `breeze_performance` |
| `breeze_lossless7_probe.py` | [12](12-metal-kernels.md) | — |
| `breeze_mse_quantization.py` | [10](10-proposal-data.md) | — |
| `breeze_native_batch_probe.py` | [12](12-metal-kernels.md) | — |
| `breeze_native_prefix.py` | [11](11-speculative-verification.md)、[13](13-coreml-ane.md) | `breeze_scalar_verifier` |
| `breeze_norm_fusion.py` | [12](12-metal-kernels.md) | — |
| `breeze_on_policy_proposal_data.py` | [10](10-proposal-data.md) | `breeze_proposal_distill` |
| `breeze_padded_gemm.py` | [12](12-metal-kernels.md) | — |
| `breeze_palette_probe.py` | [12](12-metal-kernels.md) | — |
| `breeze_performance.py` | [11](11-speculative-verification.md)、[21](21-wave-and-scheduling.md) | — |
| `breeze_prefix_probe.py` | [21](21-wave-and-scheduling.md) | — |
| `breeze_prefix_verifier_probe.py` | [11](11-speculative-verification.md) | `breeze_reused_layers`、`breeze_scalar_verifier` |
| `breeze_process_probe.swift` | [21](21-wave-and-scheduling.md) | — |
| `breeze_proposal_augment.py` | [10](10-proposal-data.md) | `breeze_proposal_distill` |
| `breeze_proposal_distill.py` | [10](10-proposal-data.md) | — |
| `breeze_proposal_heads.py` | [10](10-proposal-data.md) | `breeze_cdf_calibration`、`breeze_draft_calibration`、`breeze_proposal_distill` |
| `breeze_proposal_qat.py` | [10](10-proposal-data.md) | `breeze_cdf_calibration`、`breeze_proposal_distill` |
| `breeze_pruned_proposal.py` | [10](10-proposal-data.md) | `breeze_native_prefix`、`breeze_proposal_distill`、`breeze_quantized_rejection`、`breeze_rejection_frame` |
| `breeze_quantized_rejection.py` | [11](11-speculative-verification.md)、[13](13-coreml-ane.md) | `breeze_draft_calibration`、`breeze_native_prefix`、`breeze_rejection_frame`、`breeze_scalar_verifier` |
| `breeze_rejection_frame.py` | [11](11-speculative-verification.md) | `breeze_early_calibration`、`breeze_early_frame`、`breeze_native_prefix`、`breeze_proposal_distill`、`breeze_quantized_rejection`、`breeze_reused_layers`、`breeze_transition_frame_probe` |
| `breeze_reused_layers.py` | [11](11-speculative-verification.md) | `breeze_scalar_verifier` |
| `breeze_scalar_verifier.py` | [11](11-speculative-verification.md) | `breeze_causal_attention_probe` |
| `breeze_scaled_frame.py` | [12](12-metal-kernels.md) | `breeze_proposal_distill`、`breeze_scaled_gemv` |
| `breeze_scaled_gemv.py` | [12](12-metal-kernels.md) | — |
| `breeze_sentence_batch.py` | [20](20-breeze-lanes.md) | `breeze_proposal_distill` |
| `breeze_sentence_pair_probe.py` | [20](20-breeze-lanes.md) | `breeze_performance` |
| `breeze_shared_matrix_probe.py` | [12](12-metal-kernels.md) | `breeze_scalar_verifier` |
| `breeze_teacher_alignment_probe.py` | [10](10-proposal-data.md) | `breeze_early_calibration`、`breeze_reused_layers`、`breeze_scalar_verifier` |
| `breeze_temporal_overlap.py` | [10](10-proposal-data.md) | `breeze_cdf_calibration` |
| `breeze_tensor_gemv.py` | [12](12-metal-kernels.md) | — |
| `breeze_transition_frame_probe.py` | [11](11-speculative-verification.md) | `breeze_early_frame`、`breeze_proposal_distill`、`breeze_scalar_verifier`、`breeze_transition_proposal` |
| `breeze_transition_proposal.py` | [10](10-proposal-data.md) | `breeze_cdf_calibration`、`breeze_proposal_distill` |
| `breeze_unroll_probe.py` | [12](12-metal-kernels.md) | `breeze_performance` |
| `breeze_verified_frame_probe.py` | [11](11-speculative-verification.md) | `breeze_scalar_verifier` |
| `breeze_wave_coreml.py` | [21](21-wave-and-scheduling.md) | `breeze_cpu_wave`、`breeze_proposal_distill` |
| `breeze_wave_pipeline.py` | [21](21-wave-and-scheduling.md) | `breeze_acoustic_pipeline`、`breeze_cpu_wave` |
| `breeze_wave_supply.py` | [21](21-wave-and-scheduling.md) | `breeze_proposal_distill`、`breeze_quantized_rejection`、`breeze_wave_pipeline` |
| `tts_batch_probe.py` | [23](23-qwen-probes.md) | — |
| `tts_candidate_quality.py` | [23](23-qwen-probes.md) | — |
| `tts_codec_device_probe.py` | [23](23-qwen-probes.md) | — |
| `tts_full_prefix_probe.py` | [23](23-qwen-probes.md) | — |
| `tts_language_probe.py` | [23](23-qwen-probes.md) | `tts_voice_identity_probe` |
| `tts_packet_probe.py` | [23](23-qwen-probes.md) | — |
| `tts_pair_bridge_probe.py` | [23](23-qwen-probes.md) | `tts_batch_probe` |
| `tts_prosody_groups_probe.py` | [23](23-qwen-probes.md) | — |
| `tts_server_probe.py` | [23](23-qwen-probes.md) | — |
| `tts_short_voice_probe.py` | [23](23-qwen-probes.md) | — |
| `tts_upstream_identity_probe.py` | [23](23-qwen-probes.md) | `tts_voice_identity_probe` |
| `tts_voice_adapter_probe.py` | [23](23-qwen-probes.md)、[30](30-voice-workflows.md) | — |
| `tts_voice_identity_probe.py` | [23](23-qwen-probes.md)、[30](30-voice-workflows.md) | — |

## 个案脚本，仅保留在本地包和历史提交（13 个）

| 原文件 | 交接 | 直接导入的工具 |
|---|---|---|
| `asr_model_bench.py` | [30](30-voice-workflows.md) | `voice_metrics` |
| `install_weslie2_adapter.py` | [30](30-voice-workflows.md) | — |
| `local_voice_synthesize.py` | [30](30-voice-workflows.md) | `tts_voice_dataset_train`、`tts_voice_identity_probe` |
| `prepare_weslie2_training.py` | [30](30-voice-workflows.md) | — |
| `reference_candidates.py` | [30](30-voice-workflows.md) | `qwen_stream_bench`、`voice_metrics` |
| `reference_denoise.py` | [30](30-voice-workflows.md) | `qwen_stream_bench`、`voice_metrics` |
| `weslie2_data_audit.py` | [30](30-voice-workflows.md) | — |
| `weslie2_identity_repro.py` | [30](30-voice-workflows.md) | — |
| `weslie2_listening_quality.py` | [30](30-voice-workflows.md) | — |
| `weslie2_long_audition.py` | [30](30-voice-workflows.md) | — |
| `weslie2_stream_acceptance.py` | [30](30-voice-workflows.md) | — |
| `weslie2_wide_listening.py` | [30](30-voice-workflows.md) | `tts_voice_identity_probe` |
| `weslie2_wide_quality.py` | [30](30-voice-workflows.md) | — |
