# 第三方材料与依赖清单

**状态：** P1-a（阶段 #128）实现记录，2026-11-15；P1-j 字体本地化更新，2026-11-16。OQ-01 仍为 OPEN；本文件提供其关闭证据之一。

**范围：** 当前交付范围（`DELIVERY-SCOPE.json`）内可识别的第三方材料，以及构建、运行和 CI 使用的第三方依赖。历史证据包中的材料按原样保留，历史证据不改写。

**依据：** 公开发布审计 `audit-20261115-01-public-release.md` 的 A7.3，根目录 `LICENSE`，`README.md` 的“开源与许可”，`CONTRIBUTING.md` §11，以及 OQ-01。仓库自身的许可范围见这些文件；本文件只记录第三方材料与 NOTICE 核对事实。

**性质：** 本清单是对当前仓库材料的工程核对；法律意见与完整供应链审计不在其范围内。外部审计原文中 AI 产出的权利状态见第 1 节“外部审计原文（DeepSeek 输出）”一行，名称或商标检索不由其代替，可能的外部材料亦未穷尽列举。

## 1. 第三方材料

| 材料 | 位置与使用方式 | 许可或权利状态 | 处理与备注 |
|---|---|---|---|
| Unicode 16.0.0 规范分解数据（生成数据） | `tools/verification_profile/rust/unicode_data.rs`；由 `generate_unicode.py` 从 CPython 3.14.4 `unicodedata` 的 Unicode 16.0.0 数据生成 | `Unicode-3.0`；`unicode_data.rs` 文件头带 SPDX 标识；同目录 `UNICODE-LICENSE.txt` 保存许可全文 | 数据随源码包分发，许可全文与数据同目录。`generate_unicode.py` 自身是 `Apache-2.0`；它第 23 行的字符串只把 `Unicode-3.0` 写进生成文件的文件头，不改变生成器的许可。`check-license-coverage` 只接受 `unicode_data.rs` 一处 `Unicode-3.0` 头。未把该数据改标为 Apache-2.0。 |
| Google Fonts：Press Start 2P、ZCOOL KuaiLe、Noto Sans SC | `docs/00-overview/fonts/` 中的 5 个 WOFF2 子集；`docs/00-overview/aclt-theater.html` 与 `docs/00-overview/whitepaper-theater.html` 以相对路径 `@font-face` 加载 | `OFL-1.1`；字体文件带外置 `REUSE.toml` 声明，同目录 `OFL-PressStart2P.txt`、`OFL-ZCOOLKuaiLe.txt`、`OFL-NotoSansSC.txt` 保存各自许可全文与版权行 | 随仓库分发，按两个剧场页的实际用字子集化（合计 386,792 字节；Noto Sans SC 分 400/500/700 三档）。2026-11-30 加入白皮书小剧场时，按两页用字重新子集化 ZCOOL KuaiLe（来源为 google/fonts 的 `ZCOOLKuaiLe-Regular.ttf` 2.001）与 Noto Sans SC 400 档（来源为 Noto Sans CJK SC 2.004 的 SC 字面，版权行与许可同上）；两页都不使用的 500、700 档与 `ACLt Pixel` 保持原文件。Press Start 2P 的 OFL 声明 Reserved Font Name “Press Start 2P”，子集属于修改版，已改名为 `ACLt Pixel`；ZCOOL KuaiLe 的 OFL 未声明 RFN，保留原名；Noto Sans SC 的 OFL 声明 RFN “Source”，字体名不含该名，保留原名。页面不再向 Google 发请求。 |
| Linux 内核启动输出 | MULTIVM 证据包中的来宾串口日志 | 运行日志；本仓库不随交付物分发内核源码或内核二进制 | 作为实验证据原样保留。日志中的内核版本和配置以对应证据包为准；本文件不改变内核自身的许可。 |
| 外部审计原文（DeepSeek 输出） | `docs/08-governance/audits/external/AUDIT-20261105-01.original.txt` | 由 DeepSeek V4.1 Flash 经 dsh 代理调用 DeepSeek 开放平台 API 生成。依《DeepSeek 使用条款》（2026-03-27 更新）§4.2 与《DeepSeek 开放平台服务条款》（2026-04-22 发布、2026-04-29 生效）§4.2，DeepSeek 将其对输出享有的权利（如有）转让给用户，并允许包括衍生产品开发在内的合法使用；条款未限制发布、再分发或再许可。附带条件是合法、不侵犯他人权益，且发布时须明确标示内容由人工智能生成（使用条款 §3.1）。 | 原文头部的“审计者”字段、`CONTRIBUTORS.md` 与 `CONTRIBUTING.md` §11 已标示 AI 生成。维护者据此在其享有权利的范围内按 Apache-2.0 分发；未取得法律意见。 |
| 文献引用 | `docs/06-research/`、`docs/codocs/` 中的引用与链接 | 以引用和链接为主；未发现大段逐字转载，但未逐篇核对 | 本轮只做抽查；引用材料的许可仍归原作者。新增长段引文或图片时应单独记录来源与许可。 |

本轮核对范围内未发现随仓库分发的、带独立 `NOTICE` 的第三方 Apache 组件，也未发现 vendored 的第三方源代码。Unicode 数据与三款字体是上表中随交付物分发的第三方材料；字体只以子集形式进入仓库，不再在运行时请求。

## 2. 依赖许可

| 依赖类别 | 当前状态 | 许可处理 |
|---|---|---|
| Rust crates | 3 个 `Cargo.lock` 都只包含本仓库的 crate，没有外部 crate；当前 state3 的 `Cargo.toml` 声明 `license = "Apache-2.0"`；state1/state2 的历史 `Cargo.toml` 保持基线字节，由 `REUSE.toml` 外部声明覆盖 | 本次核对未发现外部 crate，因此本次核对范围内不涉及第三方 crate 的归属声明；Cargo 元数据可解析当前 state3 的许可，历史清单由外置声明覆盖。将来引入外部 crate 时按 §3 重新核对。 |
| Python | 只使用标准库和仓库内本地模块；没有第三方 Python 包，也没有 vendored 的 Python 依赖 | 不产生第三方 Python 包许可文件；本地模块按仓库许可处理。 |
| Node 脚本 | `.cjs` 文件只使用 Node 内置模块 | 不产生第三方 npm 包许可文件。 |
| 外部工具链 | rustc/cargo、g++、OpenSSL CLI、Python、e2fsprogs、QEMU、Node 等由环境提供，不随仓库再分发 | 工具链自身的许可不因本仓库的源码交付而改变；环境版本要求见 `environment-standard.md`。 |
| CI action 与容器 | `actions/checkout` 固定到 SHA；容器镜像 `ubuntu:26.04` 使用可变标签，apt 包未固定版本 | action 的许可随其发布方；容器与 apt 包的可复现性问题由 P1-e 处理，本文件将容器与 apt 包单列为可变项。 |

## 3. NOTICE 判断

Apache License 2.0 第 4(d) 条规定：如果被再分发的作品包含 `NOTICE` 文本文件，则任何被再分发的 Derivative Work 必须在以下至少一处包含该 `NOTICE` 中适用于该作品的归属声明的**可读副本（readable copy）**，并排除与 Derivative Work 任何部分都无关的声明：随附的 `NOTICE` 文件、随作品提供的源码或文档、或作品生成的显示（若此类第三方声明通常出现）。该条还说明 `NOTICE` 文件的内容仅供参考，不修改许可；并允许在再分发作品中添加自己的归属声明，前提是这些附加归属声明不能被解释为修改许可。因此，是否存在该条义务，取决于是否实际分发包含 `NOTICE` 的第三方作品，而不取决于本仓库采用 Apache-2.0。

就本轮核对的范围：

- 在本次核对范围内，未发现随附 `NOTICE` 的第三方 Apache 组件；
- 在本次核对范围内，未发现 vendored 的第三方源代码；
- 仓库当前没有 `NOTICE` 文件；在本次核对范围内，也未识别出需要复制到 `NOTICE` 的第三方归属声明；
- Unicode 数据的 `Unicode-3.0` 许可全文 `UNICODE-LICENSE.txt` 与数据同目录并随源码包交付；本文件只记录这一事实，Unicode 许可全部合规要求的法律结论不在其内；
- 三款字体随交付物分发，均采用 `OFL-1.1`；`OFL-1.1` 不是 Apache-2.0，不触发 Apache-2.0 第 4(d) 条的 `NOTICE` 义务，其许可全文与版权行随字体同目录保存。

**当前结论（限于本次核对）：** 在本次核对的材料与依赖范围内，未识别出 Apache-2.0 第 4(d) 条要求随附的第三方 `NOTICE`；三款字体为 `OFL-1.1`，其许可全文随字体同目录保存。该结论是对当前仓库材料的事实核对；法律意见不在其内，未来是否产生义务亦不在其内。

**触发重新核对的条件：** 新增带 `NOTICE` 的第三方 Apache 组件；vendored 第三方代码或数据；字体子集或页面用字变化，或新增、替换字体；新增需要保留归属/许可声明的第三方材料；改变交付范围或再分发方式。触发后应更新本文件、必要的 `NOTICE`、OQ-01，以及 README/CONTRIBUTING 中相应的许可陈述；涉及权利状态判断时由维护者决定是否取得法律意见。

## 4. 相关文档

- 公开发布审计：`docs/08-governance/audits/audit-20261115-01-public-release.md`（A7.3、AUD-20261115-013）
- 开放问题 OQ-01：`docs/07-roadmap/open-questions.md`
- 仓库许可：根目录 `LICENSE`
- 许可范围陈述：`README.md` 的“开源与许可”；`CONTRIBUTING.md` §11
- Unicode 许可全文：`tools/verification_profile/rust/UNICODE-LICENSE.txt`
- 环境基线：`docs/08-governance/environment-standard.md`

本文件的覆盖范围限于当前核对到的第三方材料与依赖；完整 REUSE 合规、官方 REUSE 工具认证、法律审查、第三方清单穷尽、OQ-01 关闭、名称或商标清理、README 成熟度声明完成与公开发布就绪均不在其中。
