# 12 · Metal 矩阵内核、权重打包与算子融合

[归档入口](README.md) · [核验与采样](11-speculative-verification.md) · [Core ML 和 ANE](13-coreml-ane.md)

**决策**　暂停下列替换内核的尝试，保留已经进入引擎的等价优化。单个矩阵耗时下降，还要验证是否能减少整帧和整段生成的时间。提速时不能改动 8 位检查点、16 个码本、音色、语速和流式行为。

## 先认清主线中保留的部分

- [breeze_depth.py](../../../Engine/echo/breeze_depth.py) 的 `PackedProjection` 把相容的量化行合并，分拆结果后按投影保留偏置和 LoRA。行共享原数据，不重新量化。
- [breeze_backbone.py](../../../Engine/echo/breeze_backbone.py) 按缓存容量编译，位置和遮罩分开维护。超过容量或条件不符时回到原模型。
- [breeze_guidance.py](../../../Engine/echo/breeze_guidance.py) 的多向量 GEMV 共享权重读取，保留每行累加顺序。基线版本的专用路径要求 MXFP8、8 位、分组 32、BF16 输入、2–4 行以及相容形状。其他形状有逐行后备路径。[10 月 28 日记录](../../Handoff/PROGRESS-2026-10-28.md)说明了它与连续多路合成的关系。

这些模块仍由正式引擎调用。历史工具的去留与这些模块的启用状态分开判断。

## 原 Tools 目录的实验分组

| 问题 | 文件 | 判断重点 |
| --- | --- | --- |
| 真的受带宽限制吗 | `breeze_bandwidth_probe.py`、`breeze_gpu_profile.py` | 前者从检查点头部估算访问量，并做连续读微测。后者为指定进程准备 Instruments 追踪。追踪有开销，应另跑无追踪基线。 |
| 能否更快解码原值 | `breeze_gemv_probe.py`、`breeze_exact_gemv_probe.py`、`breeze_palette_probe.py`、`breeze_depth_tune.py` | 从矩阵维度、查表、调色板和线程布局，到真实模型的整帧交错对照。保持原始块尺度和累加顺序。 |
| 能否少搬运原权重 | `breeze_lossless7_probe.py`、`breeze_entropy_gemv.py` | 常见编码紧凑存放，罕见值或指数另存。核对还原后的每个字节、侧表大小、解码开销和峰值内存。文件名里的 7 指打包方案，原权重仍需逐值还原。 |
| 矩阵单元能否取代标量路径 | `breeze_tensor_gemv.py`、`breeze_scaled_gemv.py`、`breeze_certified_gemv.py`、`breeze_scaled_frame.py` | 张量累加可能改变舍入。尝试二次幂缩放，再用误差区间判断能否唯一舍入到 BF16。有歧义的行回退。最后一项测缩放方案的整帧与流式行为。 |
| 调度和融合能否减少提交 | `breeze_unroll_probe.py`、`breeze_fma_probe.py`、`breeze_norm_fusion.py`、`breeze_frame_probe.py` | 对照循环展开、显式融合乘加、RMS 归一化与矩阵融合、整帧图。分别检查舍入、隐藏状态、缓存及取消行为。 |
| 更宽的批量是否划算 | `breeze_native_batch_probe.py`、`breeze_padded_gemm.py`、`breeze_shared_matrix_probe.py`、`breeze_guidance_probe.py` | 尝试原生批量、补零、共享矩阵读取、条件和无条件引导配对。要分别测相同结果、空算行数和总时长。 |

## 历史证据与局限

[原报告](../../Engineering/Speech/breeze-performance-2026-10-26.md)的“带宽约束与测量边界”估算每 80 ms 音频仅相关线性权重等就需约 7.057 GB 参数访问，折合 88.21 GB/s。缓存会影响实际外存流量，音频解码及其他工作也会占用带宽。同轮 1 GiB 连续读中位约 57.00 GB/s，最好约 102.64 GB/s。这些数值只描述当时的工作负载。

- 16 轮交错测试中，原核中位约 109.1 ms，查表控制 114.5 ms，全展开 115.8 ms，四次展开 128.1 ms。码一致，耗时增加。
- 整帧图保住了受控样本的码、随机状态、隐藏状态、缓存以及长短句波形。两轮单帧对照一次约快 4.7%，一次约慢 5.7%。还缺正式路径的引导、长上下文扩容和取消协议。
- 历史记录未给出上表每个变体的完整独立数据。特别是压缩、区间判定和归一化融合，应按“源码可查，端到端收益未证实”处理，不能套用其他内核的数字。

## 重启与验证

1. 在隔离副本中恢复原目录。检查 `breeze_performance.experiment` 动态加载的 `Artifacts/qa/breeze-performance-2026-10-26/experiments/`。布局和循环展开实验还需要 `breeze_kernels.py`，FMA 需要 `breeze_fma.py`，旧引导实验需要 `breeze_cfg_kernel.py`。这些文件未在基线提交中跟踪。缺件时记录阻塞，不能拿其他内核冒充复现。
2. 部分脚本导入即运行，部分会临时替换 MLX 操作。先读源码再在一次性进程中静音测试。带宽探针写死了隔离目录中的快照路径，先确认有正确的张量文件和非空表头。不要把空快照当成零开销。
3. 新 GPU、MLX 版本或新的无损布局能改变瓶颈时，先用同一组矩阵比对输出、回退率、有效字节和中位耗时，再全帧交错验证。可先检查 [深度解码测试](../../../Engine/tests/test_breeze.py) 与 [主干、引导测试](../../../Engine/tests/test_breeze_backbone.py) 中的完整码本、缓存增长和标量乘积对照。
4. 保留冷启动、预热、长短句、换音色、取消重试的逐轮报告。分别报告首包、绝对时间、波形摘要、内存和真实静音供音缺口。仅有算子级改进时留在实验区。
