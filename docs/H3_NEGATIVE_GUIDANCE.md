# H3 Ref2VA experimental negative guidance / 实验性负面引导

## 中文

`Cloud · H3 多图参考（Ref2VA）` 提供两个可选参数：

| 参数 | 默认值 | 用途 |
| --- | --- | --- |
| `negative_prompt` | 留空 | 描述希望减少的视觉特征，例如 `blurred details, repeated objects`。留空使用原来的单分支采样。 |
| `negative_cfg` | `2.0` | 有效范围 `1.01–5.0`，仅填写负面提示词后生效。建议先试 `1.2–2.0`。 |

H3 官方权重经过 CFG 蒸馏；此功能是实验性双分支引导，并非官方默认流程。它会增加计算量，强度过高可能损害画质或参考一致性，也不能保证排除指定内容。强烈的参考图特征可能仍会保留。

正负两条分支使用相同的参考图、顺序、尺寸和 VAE 配置。采样模型经过 `Cloud · H3 Negative Guidance Compatibility` 节点，临时关闭 Comfy 模型编译器，以绕过注意力修改与分配图释放阶段的 CUDA 崩溃。CUDA、INT8 权重和动态显存仍可使用，编译器设置会在采样结束、异常或取消后恢复。此实验选项暂时使用密集注意力，不叠加 Sol-Attn；没有填写负面提示词的原流程仍按原注意力设置运行。

新版应用创建或恢复部署时，会向 RunPod、Vast.ai 和 Vultr 上传兼容节点。旧云端环境只有重启服务还不够，需要安装新版云端组件或重新部署。更新本地节点后需要重启本地 ComfyUI 后端，再重新打开窗口。先保存编辑中的工作流。

本实现只使用 ComfyUI 的 `CFGGuider` 和本项目兼容节点，不默认安装 NegPiP、Shadow Negative 等第三方插件，也不需要额外模型。

验证环境：ComfyUI 固定版本 `a5e95e675a6cd5f082965676d3fe9e7c99832024`、PyTorch 2.9.1＋CUDA 13、INT8 ConvRot Ref2VA。B200 用于定位崩溃和短流程验证；A100 SXM 80 GB 用于完整视频与实际生成代码验证。单一普通场景的对比不代表所有提示词都有效。

## English

The **Cloud · H3 Reference Video (Ref2VA)** node exposes optional `negative_prompt` and `negative_cfg` controls. Leave the text empty to keep the original single-branch sampler. CFG defaults to `2.0`, accepts `1.01–5.0`, and only applies when the negative text is nonempty. Start around `1.2–2.0`.

H3 is CFG-distilled. This is an experimental two-branch extension, with additional compute cost and possible quality/reference-fidelity tradeoffs. It does not guarantee removal of a concept. Both branches preserve the same references, order, geometry and VAE configuration.

The compatibility node disables the Comfy model compiler for this sampler invocation only, restoring its previous value on success, failure or interruption. CUDA, INT8 and dynamic VRAM remain available. The experimental negative branch currently uses dense attention; Sol-Attn composition needs separate validation. Empty negative text preserves the existing attention path.

New deployments upload the compatibility node on every supported provider. An older cloud deployment needs the updated component, not just a service restart. Restart local ComfyUI after updating its node definition, then reopen its window. Save any edited workflow first.

This implementation uses stock `CFGGuider` and the project's compatibility node. It does not bundle third-party negative-guidance plugins or require additional model weights. Validation used the pinned ComfyUI revision above, PyTorch 2.9.1/CUDA 13 and INT8 ConvRot Ref2VA. One ordinary scene is a functional check, not a universal quality benchmark.
