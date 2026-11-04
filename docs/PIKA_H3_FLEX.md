# Pika H3 Flex

## 中文

在「模型方案 → H3 采样方案」选择「Pika H3 Flex（六步，实验）」，点击「保存模型方案」，随后新建云端机器。该选项默认关闭；已有机器期间不能更换部署方案。RunPod、Vast.ai 和 Vultr 共用模型清单及桥接实现。

- FL2VA 与 Ref2VA 使用各自的官方 BF16 LoRA；当前模式额外下载约 1.96 GB，而非整个 Diffusers 模型仓库。
- 切换视频模式前，使用原有「下载首帧模型／下载多参考模型」按钮，会一并准备对应 LoRA。
- 沿用原有单图首帧／多图参考工作流。Pika 方案固定使用 `LoraLoaderModelOnly`、强度 1.0、`lcm` 与官方六步 sigma 序列，节点的 `steps` 在该方案下不生效，进度按六步计算。
- sigma 序列：`1.0, 0.972973, 0.923077, 0.8, 0.571429, 0.333333, 0.0`。
- 可以在桌面端选择 Sol-Attn（实验）；已在 H100 NVL / Torch 2.9.1+cu130 上验证 Pika Ref2VA 组合。多参考节点的 `negative_prompt` 需要留空，首帧节点的 `lora_strength` 需要设为 0。叠加实验性负面引导或其他 LoRA 尚未验证。
- 原来的标准方案仍保留。若需恢复，在删除已有云机器后选择标准方案、保存，再新建机器。

已完成工作流结构、模式适配、模型清单与设置保护的自动检查、桌面应用构建，以及 H100 NVL 上的四次普通场景视频测试。832×480、124 帧、同组种子相同：后续运行标准注意力端到端 26.19 秒，Sol-Attn 22.37 秒（减少约 15%）；采样约 18 秒降到 13 秒。日志确认进入 sparse producer path，显存采样峰值约 52 GiB。两段均正常生成，外观和运动轨迹有差异；这不是画质等价保证，也不能外推到 1080p / 15 秒或其他显卡。官方模板采用剪枝 INT8 ConvRot 主模型。自定义主模型、编码器、VAE 组合不等于官方验证组合，其画质、速度及可接受的分辨率需要单独验证。六步减少采样评估次数，不代表端到端耗时按同比例缩短。

模型通过 `hf_xet` 下载，清单锁定仓库提交与文件大小、SHA-256，权重不包含在应用中。模型许可独立于本应用 GPL，适用 MiniMax H3 Community License Agreement。

## English

Select **Model plan → H3 sampling preset → Pika H3 Flex**, save, then create a new machine. The option is off by default and cannot change while an existing deployment is registered. RunPod, Vast.ai and Vultr share the integration.

The matching FL2VA or Ref2VA BF16 adapter adds approximately 1.96 GB to the selected mode. Downloading another video mode also prepares its matching adapter. Existing bridge workflows work without structural changes. Sampling uses adapter strength 1.0, `lcm`, and the fixed six-step sigma sequence above; the node's `steps` is ignored for this preset and progress uses six steps.

Sol-Attn is optional and was tested with Pika Ref2VA on H100 NVL / Torch 2.9.1+cu130. Leave Ref2VA `negative_prompt` empty and FL2VA `lora_strength` at zero. Experimental negative guidance and additional LoRAs remain unvalidated in this combination. The standard preset remains available for subsequent deployments.

Automated graph/configuration checks and application builds pass. Four ordinary-scene GPU renders passed. At 832×480 / 124 frames, warm end-to-end execution decreased from 26.19 s dense to 22.37 s Sol-Attn (~15% less time); sampling decreased from ~18 s to ~13 s. Logs confirm the sparse producer path, with ~52 GiB peak sampled VRAM. Outputs differ in appearance and motion; other GPUs, FL2VA, resolutions and durations need separate validation. The official workflows use pruned INT8 ConvRot base models; custom components require separate compatibility and quality validation. Six evaluations do not imply a proportional end-to-end speedup. Downloads use Xet and pinned revision/size/SHA-256 verification. Model weights are downloaded separately under their own MiniMax H3 Community License Agreement, not the application's GPL.

## Sources

- [Pika official model card](https://huggingface.co/Pika-Labs/Pika-H3-Flex)
- [ComfyUI official FL2VA workflow](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/video_pika_h3_flex_fl2va.json)
- [ComfyUI official Ref2VA workflow](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/video_pika_h3_flex_ref2va.json)
- [Comfy-Org adapter files](https://huggingface.co/Comfy-Org/MiniMax-H3/tree/912b6e38b2092ec4d2e86d24183e0d59ea059d48/loras)
