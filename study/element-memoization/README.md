# 要素记忆化基础白皮书 1.0.3

《ACLt 要素问题与记忆化计算网络基础白皮书：从逻辑分解到全网步数与空间》

- 作者：Inpac <inpac@lingmatrix.cn>、Codex、Claude、Gemini。其中 Codex、Claude、Gemini 是 AI 系统，1.0 封版正文由 Inpac 确认。
- 单位：零矩阵科技。版权人：北京凌矩阵科技有限责任公司。
- 2026-11-28 封版 1.0，依据草案 v0.30。正文的 14 条主要结论 C1–C14 已由维护者确认。
- 同日修订为 1.0.1：附录 A 和“数据与代码可用性”一节改用本仓库路径，版权人改为北京凌矩阵科技有限责任公司，正文不变。1.0 没有进入仓库。
- 2026-11-30 的 1.0.2 图解修订用同一例子说明构造树、伪 DAG 和局部伪全连通图。
- 2026-12-01 的 1.0.3 修订明确任务子图、共享产出的全网核算与释放条件。
- 英文版译自中文版 1.0.3，两版有出入时以中文版为准。

## 文稿

| 文件 | 语言 | 格式 |
|---|---|---|
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.3-20261201.pdf](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.3-20261201.pdf) | 中文 | PDF，32 页 |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.3-20261201.docx](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.3-20261201.docx) | 中文 | Word |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.3-20261201.md](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.3-20261201.md) | 中文 | Markdown |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.3-EN-20261201.pdf](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.3-EN-20261201.pdf) | 英文 | PDF，29 页 |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.3-EN-20261201.docx](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.3-EN-20261201.docx) | 英文 | Word |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.3-EN-20261201.md](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.3-EN-20261201.md) | 英文 | Markdown |

三种格式内容相同。Word 与 PDF 由同一 Markdown 排版生成。版权条文见题名页，许可范围见 [study/README.md](../README.md)。

### 补遗草案（未封版）

[从计划到任务伪 DAG](whitepaper/DRAFT-task-pseudo-DAG.md)配读 1.0.3，中英文合为一份 Markdown。它说明依赖边何时归入一次任务，给出首轮候选域（共享提取与循环外提）的定义和相对存在性完备的证明提纲，以及计划内选择执行节点的规则。维护者于 2026-12-25 核对了引理 1–6 与完备性命题的初稿。§4 首次使用计步的[补充回放](experiments/E2/e2-first-use-accounting-20261226.log)另列于下文。

草案把 §4.1 的“发现成功”改为分别报告“找到合格安排”和“全账回本”。1.0.3 正文不变，这项改动留待以后的版本并入。

[§4 候选发现与全部复跑命令](experiments/section4/README.md)列出 #243 混合候选的 32 个安排、搜索分项及 #244 新生成的 20,000 个单循环样本。#236 原运行的种子和样本未取得。

[有限准入与独立对照](experiments/section4/finite/README.md)另用 1,794 个穷举和 2,000 个随机输入检查双层循环，覆盖部分函数、零次使用和收益未知。试算复用实验单列初始记忆、检查顺序及实际支出。

### 1.0.2 图解稿

| 文件 | 语言 | 格式 |
|---|---|---|
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.2-20261130.pdf](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.2-20261130.pdf) | 中文 | PDF，29 页 |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.2-20261130.docx](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.2-20261130.docx) | 中文 | Word |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.2-20261130.md](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.2-20261130.md) | 中文 | Markdown |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.2-EN-20261130.pdf](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.2-EN-20261130.pdf) | 英文 | PDF，27 页 |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.2-EN-20261130.docx](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.2-EN-20261130.docx) | 英文 | Word |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.2-EN-20261130.md](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.2-EN-20261130.md) | 英文 | Markdown |

### 1.0.1 封版稿

| 文件 | 语言 | 格式 |
|---|---|---|
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.1-20261128.pdf](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.1-20261128.pdf) | 中文 | PDF，28 页 |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.1-20261128.docx](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.1-20261128.docx) | 中文 | Word |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.1-20261128.md](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.1-20261128.md) | 中文 | Markdown |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.1-EN-20261128.pdf](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.1-EN-20261128.pdf) | 英文 | PDF，26 页 |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.1-EN-20261128.docx](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.1-EN-20261128.docx) | 英文 | Word |
| [ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.1-EN-20261128.md](whitepaper/ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.1-EN-20261128.md) | 英文 | Markdown |

## 像素动画导览

[白皮书小剧场](../../docs/00-overview/whitepaper-theater.html)用 13 关、约 3 分 44 秒的像素动画走一遍求解过程：逻辑节点、求解网络、构造树、要素发现、伪 DAG、交付位置、登记或取答案、循环里的引用、改指与释放，以及全网的账。网站上的版本在 <https://zeromatrix.tenneidp.com/demos/whitepaper-theater.html>。

动画里的题目、节点分布和步数是示意；“全网的账”一关的数字取自 E2。定义与前提以白皮书正文为准。

## 实验材料

正文以 [E1]–[E6] 引用实验。附录 A 中的路径相对于本目录的 `experiments/`，与下表一致。各实验都是有限范围内的原型核对，数值依赖脚本采用的参考计量与设定。

| 编号 | 内容 | 实验人 | 本目录文件 |
|---|---|---|---|
| E1 | 零探针发现原型 v0.2 | Gemini | [报告](experiments/E1/zero-probe-discovery-v0.2-20261124.md)、[脚本](experiments/E1/zero-probe-convex-discovery-20261124.py)、[日志](experiments/E1/zero-probe-convex-discovery-20261124.log) |
| E2 | 单次任务启动下，有界循环与条件分支内的零探针发现全账回本 | Gemini | [报告](experiments/E2/e2-loop-branch-discovery-20261124.md)、[脚本](experiments/E2/e2-loop-branch-discovery-20261124.py)、[日志](experiments/E2/e2-loop-branch-discovery-20261124.log)、[计量草案](experiments/E2/word-hop-baseline-spec-v0.19-20261124.md) |
| E3 | 要素合并账、商图无环、凸包禁止节点与部分函数安全 | Gemini；反例与复核 Claude | [报告](experiments/E3/e3-element-merge-and-schedulability-20261125.md)、[脚本](experiments/E3/e3-element-merge-and-schedulability-20261125.py)、[日志](experiments/E3/e3-element-merge-and-schedulability-20261125.log)、[交付等待反例与复核](experiments/E3/v0.20-decisions-review-r2-20261125.md) |
| E4 | 单次改指的有限交错；同一计划跨两个输入的交付回放 | Claude；Codex | [改指脚本](experiments/E4/redirect-reclaim-check-20261126.py)、[改指日志](experiments/E4/redirect-reclaim-check-20261126.log)、[回放脚本](experiments/E4/plan-reuse-delivery-20261127.py)、[回放日志](experiments/E4/plan-reuse-delivery-rerun-20261128.log) |
| E5 | 排程门控复制与两轮时间线核算；在途时序对照 | Gemini；对照 Claude | [报告](experiments/E5/e5-schedule-gated-delivery-timeline-20261127.md)、[脚本](experiments/E5/e5-schedule-gated-delivery-timeline-20261127.py)、[日志](experiments/E5/e5-schedule-gated-delivery-timeline-20261127.log)、[对照脚本](experiments/E5/e5-payload-inflight-check-20261127.py)、[对照日志](experiments/E5/e5-payload-inflight-check-20261127.log) |
| E6 | 推拉交付的异步交错与分支协调核算 | Gemini | [报告](experiments/E6/e6-push-pull-race-interleaving-20261127.md)、[脚本](experiments/E6/e6-push-pull-race-interleaving-20261127.py)、[日志](experiments/E6/e6-push-pull-race-interleaving-20261127.log) |

实验报告是各自写作当天的记录，其中引用的工作区路径和草案版本号保持原样。

## 重跑

脚本只用 Python 标准库，可以从仓库根目录直接运行，输出写到标准输出。例如：

```bash
python3 -B study/element-memoization/experiments/E2/e2-loop-branch-discovery-20261124.py
```

E4 的回放脚本会加载 E2 的脚本，E5 的对照脚本会加载 E5 的实验脚本，两者都按自身所在位置查找，不依赖当前目录。

2026-11-28 归档时，在 Linux、Python 3.14.4 环境下从本目录逐个运行了 8 个脚本，退出码均为 0：

- 7 个原有日志的脚本，标准输出与对应日志逐字节相同。
- E4 的回放脚本原来没有日志，这次的输出存为 `plan-reuse-delivery-rerun-20261128.log`。日志记录搜索 818 步、改写 7 步、规划 2 步；x = 3 时输出 114225，x = 4 时输出 47675，与正文 6.4 节一致。

## 补遗 §4 首次使用计步复核

[#239](https://github.com/ZeroMatrixTech/ACLt/issues/239) 的[回放脚本](experiments/E2/e2-first-use-accounting-20261226.py)直接调用 E2 的归档求值器。以下命令从仓库根目录运行。

```bash
python3 -B study/element-memoization/experiments/E2/e2-first-use-accounting-20261226.py
```

本次[回放](experiments/E2/e2-first-use-accounting-20261226.log)于 2026-12-26 在 Linux x86_64、Python 3.14.4 上运行，使用 E2 默认计量和 `x=3`。S1 的总轮数 N 为 50，S4a 取原例的 100 轮和扩展的 112 轮。对每个 0 到 N 之间的整数 b，只让前 b 轮进入分支，分别回放入口与首次使用两种安排。首次使用时，每次进入分支检查一次，S1 读槽一次，S4a 读槽两次。

530 组回放中，按实际动作核算的差额均与 E2 一致，输出均与原路径相同。若在每次读槽时各计一次检查，212 组计步不同，其中 4 组改变采用判断、1 组改变全账回本判断。该对照只覆盖上述输入和 E2 的单节点计量。

## M9 接合计量

[#231](https://github.com/ZeroMatrixTech/ACLt/issues/231#issuecomment-7966550128) 后，[计量脚本](experiments/M9-accounting/m9-reuse-accounting-20261129.py)将 `Job.reuse_frame` 与现场 `Job.question` 的调用分开统计。B3 保留原输入、批次名和只指定后三槽的手填表，说明文字不再预设自动选源会漏掉首槽。当前实现允许四槽自动命中。[原报告](experiments/M9-accounting/m9-reuse-accounting-20261129.md)和[原日志](experiments/M9-accounting/m9-reuse-accounting-20261129.log)保留当时结果。

## 相对工作区原件的改动

- `experiments/E4/plan-reuse-delivery-20261127.py` 第 5–6 行：原来按作者工作区的绝对路径加载 E2 脚本，现改为相对本脚本的 `../E2/` 路径。
- `experiments/E5/e5-payload-inflight-check-20261127.py` 第 20 行：原来按 `~/Documents/ZeroMatrixTech/agents/gemini/drafts/` 加载 E5 实验脚本，现改为同目录路径。
- 新增 `experiments/E4/plan-reuse-delivery-rerun-20261128.log`，内容见上节。

其余文件按原样复制。
