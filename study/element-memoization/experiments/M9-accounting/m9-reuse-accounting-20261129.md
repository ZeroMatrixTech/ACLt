# M9 接合（三）：同批次复用与原路径的实际工作账目

- 对应工单：[#224](https://github.com/ZeroMatrixTech/ACLt/issues/224)（自动候选入口来源：[#223](https://github.com/ZeroMatrixTech/ACLt/issues/223) / PR [#227](https://github.com/ZeroMatrixTech/ACLt/pull/227) `feat/m9-bound-reuse`）
- 日期：2026-11-29
- 回放脚本：[`m9-reuse-accounting-20261129.py`](m9-reuse-accounting-20261129.py)
- 确定性日志：[`m9-reuse-accounting-20261129.log`](m9-reuse-accounting-20261129.log)
- 资源单位换算研究：沿用 [#124](https://github.com/ZeroMatrixTech/ACLt/issues/124)（本文全部未知/异构单位分列报告，不做换算与加总）

---

## 1. 观察位置、口径划分与可观测范围

### 1.1 观察位置与测量方式

观察点位于**可信宿主机协调器进程内**，直接驱动 `experiments/aclt-minimal-verifier-baseline/general_vm.py` 的 `run(...)` 与 `source_journal(...)`，通过进程内 `exchange(role, raw) -> general_job.handle(raw, independent_executor)` 调用 Python 端 `baseline.solve` 与 Rust 独立执行器二进制 `independent_executor`（由 `experiments/aclt-rir-stats-probe/src/independent_executor.rs` 编译）。

回放脚本在进程内以临时包装器记录：

1. `exchange` 边界的 `SOLVE` / `VERIFY` 派发次数、精确 CBOR 请求/响应字节数与载荷字节数；
2. `Journal.add` 提交次数、文件/目录 `fsync` 次数、每次重写 `journal.cbor` 的累计字节数与最终文件大小；
3. `Journal.apply_event`、`Journal.apply_reuse` 在 `Journal.add` 增量重放与最终单遍重放中的精确调用次数及 `apply_reuse` 扫描 `source.events` 的线性步数；
4. `Job.question` 与 `baseline.ask` / `baseline.solve` / `baseline.verify`（含 Rust 复核子进程）调用次数，按调用上下文分桶；
5. PR #227 新增 `general_vm.original_reuse_index` 与 `general_vm.reuse_key` 的扫描事件数、CBOR 解码/编码字节数、唯一键数、重复键跳过数与键载荷字节数。

本实验**不修改**任何 M9 运行时源码。所有默认输出指标均为确定性整数计数、字节数或 `gas`，重跑与 `.log` 逐字节一致（墙钟耗时仅在显式传 `--timing` 时作为非确定性参考输出，不作为验收指标）。

### 1.2 三层统计口径（是否包含源历史支出与源记录加载）

| 口径 | 包含范围 | 是否含源历史执行（Phase 0a） | 是否含源记录加载与重验（Phase 0b） | 适用场景 |
| :--- | :--- | :---: | :---: | :--- |
| **口径 S1（目标入口内）** | 仅 `run(target, ...)` 内部工作 | 否 | 否 | `verified_source` 已作为初始可用对象常驻内存（或跨多次复用后的单次增量视角） |
| **口径 S2（含一次冷加载）** | 目标 `run(target, ...)` + 复用路径加计 1 次 `source_journal(...)` | 否 | 是（复用路径计 1 次） | 冷进程加载磁盘 `source.cbor` 并执行单次目标作业（`K = 1`） |
| **口径 S3（全链汇总）** | Phase 0a 源作业执行 + Phase 0b 源加载重验（若复用）+ Phase 1 目标作业执行 | 是 | 是（复用路径计 1 次） | 包含首次生成源记录在内的全周期对比 |

### 1.3 可观测范围与限定条件

- **包含**：M9 `integer-vector/1` 作业族（`literal` / `double`）的协议 `charged_gas`、`SOLVE`/`VERIFY` 派发与 CBOR 线缆字节、Python 求解调用与 Rust 独立复核子进程数、`Journal.add` 写盘/双 `fsync`/增量重放与单遍校验重放、`apply_reuse` 线性扫描、`Job.question`/`baseline.ask` 调用、`auto_reuse` 索引构建与槽位查找、槽间依赖传递与 `PUBLISH` 归并、以及单独列报的 Phase 0a / Phase 0b。
- **不包含**：
  1. 一次性 `rustc` 编译 `independent_executor.rs` 的构建开销；
  2. 多来宾 QEMU / TCP `serve()`、`ServingBoot` 的 `BOOT` 握手帧与内核网络栈（本对照使用 `dispatch=None` 的本地 `exchange` 路径，与 `test_m9_contract.py` 的 `ReuseTests` 一致）；
  3. 手填表 `manual_reuse` 中 `reuse={...}` 映射在带外由人工或上层规划器编制的成本；
  4. Python 解释器对象头/分配器开销与操作系统文件系统内部页缓存行为；
  5. 任何跨单位换算（`gas`、子进程数、CBOR 字节、提交/fsync 次数、扫描步数、调用次数均分列，换算研究见 `#124`）。
- **政策与语义前提**：当前仓库 `SHA_CONSISTENCY_STATUS = "DISABLED"`（`docs/development-policy.md` §2）。摘要函数仍在代码中计算并记录字段，但 `digest_consistency(...)` 返回 `True`；因此本报告对 `B3` 单独说明手填表与自动查找在 `cap` 变化时的行为差异。

---

## 2. 固定输入、源记录、初始可用对象与目标计划

全部批次共享同一组角色与固定源记录：

- 角色与落位：`ROLES = ("A", "B", "C")`，`assignments(ROLES, 4) = [("A","B"), ("B","C"), ("C","A"), ("A","B")]`；
- 源作业 `source_job`（Phase 0a）：
  - `tasks = [{"literal": 2}, {"literal": 2}, {"double": 0}, {"literal": 11}]`
  - `tree = [[0, 1], [2, 3]]`（二叉树，`flat=False`），`dependencies = {2: 0}`
  - `caps = [8232, 8232, 8242, 8232]`，`budget = 41170 gas`，`nonce = b"a" * 32`，执行顺序 `order = (0, 1, 2, 3)`
  - 源执行 ID：`d3b9e57ddb5c8a90e3f25109348af46c405c7ddd45ba0cdc61ed9f3aaa9bf3f5`，最终输出 `[2, 2, 4, 11]`
- 初始可用对象：同一份落盘 `source.cbor`（`7285 B`，14 条事件）经 `source_journal(source_job, source.cbor, executor)` 校验后得到的 `verified_source`，以及同一目标 `Job` 对象与同一编译好的 `independent_executor`。
- 三个固定目标批次（均使用平坦归并树 `tree = [0, 1, 2, 3]`、`order = (2, 0, 1, 3)`；因槽 2 依赖槽 0，实际就绪执行序均为 **`0 → 2 → 1 → 3`**）：
  - **批次 B1（主对照，同声明换计划，与 `ReuseTests` 一致）**：`tasks` 与 `caps` 同源（`declaration_id` 相同、`plan_id` 不同），`nonce = b"b" * 32`，期望输出 `[2, 2, 4, 11]`。对照 `no_reuse`、`manual_reuse({0: 1, 1: 0, 2: 2, 3: 3})`、`auto_reuse=True`。
  - **批次 B2（首输入变更与依赖级联，与 PR #227 第二组一致）**：槽 0 改为 `literal(3)`，带动依赖槽 2 `double(0)` 变为 `6`，`nonce = b"d" * 32`，期望输出 `[3, 2, 6, 11]`。对照 `no_reuse`、`manual_reuse({1: 0, 3: 3})`、`auto_reuse=True`。
  - **批次 B3（单槽上限变更，与 PR #227 第三组一致）**：`tasks` 不变，仅槽 0 `cap` 由 `8232` 增至 `8233`，`nonce = b"c" * 32`，期望输出 `[2, 2, 4, 11]`。对照 `no_reuse`、`manual_reuse_cap_aligned({1: 0, 2: 2, 3: 3})`、`auto_reuse=True`。

---

## 3. Phase 0a（源历史支出）与 Phase 0b（源记录加载重验）

| 阶段 | 协议计费 (`gas`) | Python `solve` (次) | Rust 复核子进程 (次) | 线缆 CBOR 字节 (`B`) | 磁盘读写 (`B`) | `Journal.add` 提交 / 双 `fsync` (次) | `apply_event` 调用 (次) | `Job.question` / `baseline.ask` (次) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Phase 0a：源作业历史执行** (`order=(0,1,2,3)`) | `32938` | `4` | `4` | `6508`（SOLVE `2634+588`，VERIFY `3054+232`） | 累计写 `54794` / 终态 `7285` | `14`（14 文件 + 14 目录） | live `105` / 单遍 `14` | live `68` / 单遍 `8` |
| **Phase 0b：源记录加载与重验** (`source_journal`) | `0` | `0` | **`4`** | `0`（无远端派发；本地复验 `3054 B` 请求 / `232 B` 响应） | 读 `7285`（14 事件） | `0` | 重放 `14` | 重放 `8` |

> **关键事实（源加载包含与否的影响）**：`general_vm.source_journal` 在返回 `verified_source` 前，会对源日志中的**全部 4 条 `ACCEPT` 事件**逐一调用 `handle(event["request"], executor)`，触发 **`4` 次 Rust `independent_executor` 子进程复核**（且 `charged_gas = 0`）。因此下表均将 Phase 0b 从目标单次表（口径 S1）中分离，并在第 7 节给出 S1 / S2 / S3 三口径对照。

---

## 4. 批次 B1 主对照：同声明换计划（全命中，输出 `[2, 2, 4, 11]`）

固定条件：`declaration_id` 与源相同、`plan_id` 不同（`tree=[0,1,2,3]`）、`order=(2,0,1,3)`（实际执行序 `0 → 2 → 1 → 3`）、口径 S1（不含 Phase 0a / 0b）。

| 账目维度（原始单位分列，不换算） | `no_reuse`（原路径） | `manual_reuse`（`{0:1, 1:0, 2:2, 3:3}`） | `auto_reuse=True`（#227） |
| :--- | :---: | :---: | :---: |
| **目标协议计费** `charged_gas` (`gas`) | `32938` | `0` | `0` |
| **实际派发**：`SOLVE` / Python `solve` (次) | `4` / `4` | `0` / `0` | `0` / `0` |
| **实际派发**：`VERIFY` / Rust 复核子进程 (次) | `4` / `4` | `0` / `0` | `0` / `0` |
| **实际派发**：线缆 CBOR 字节 (`B`) | `6508`（`2634+588+3054+232`） | `0` | `0` |
| **实际接纳**：`ACCEPT` / `REUSE` 事件 (条) | `4` / `0` | `0` / `4` | `0` / `4` |
| **实际接纳**：复用来源映射 (`target -> source`) | `{}` | `{0: 1, 2: 2, 1: 0, 3: 3}` | `{0: 0, 2: 2, 1: 0, 3: 3}` |
| **日志持久化**：总事件 / `Journal.add` 提交 / 双 `fsync` | `14` / `14` / `14+14` | `6` / `6` / `6+6` | `6` / `6` / `6+6` |
| **日志持久化**：累计写盘 / 终态 `journal.cbor` (`B`) | `55070` / `7285` | `3508` / `893` | `3508` / `893` |
| **接纳重放**：live `apply_event` / 单遍 `apply_event` (次) | `105` / `14` | `21` / `6` | `21` / `6` |
| **接纳重放**：live `apply_reuse` / 单遍 `apply_reuse` (次) | `0` / `0` | `14` / `4` | `14` / `4` |
| **接纳重放**：`apply_reuse` 扫描 `source.events` (live / 单遍 步) | `0` / `0` | `113` / `34` | **`98` / `31`** |
| **接纳重放**：`apply_reuse` 解码源请求 CBOR (live / 单遍 `B`) | `0` / `0` | `10712` / `3054` | `10712` / `3054` |
| **题目构造**：`Job.question` = `baseline.ask` (live 总次) | `68`（live 帧 `8` + 增量重放帧 `60`） | `18`（run 准备 `4` + 重放 `apply_reuse` `14`） | **`22`**（run 查找+准备 `8` + 重放 `apply_reuse` `14`） |
| **候选索引构建**：`original_reuse_index` 扫描事件 / 索引 `ACCEPT` | `0` / `0` | `0` / `0` | `14` 事件 / `4` 条 `ACCEPT`（解码 `3054 B`） |
| **候选索引结构**：唯一键 / 跳过重复键 / 键载荷字节 | `0` / `0` / `0 B` | 手填表 `4` 项（带外） | `3` 唯一键 / `1` 重复（源槽 1）/ `1266 B` |
| **候选查找**：`reuse_key` 调用 (建索引 / 目标查找 次) | `0` / `0` | `0` / `0` | `4` / `4`（各解码 `question` `816 B`、编码 `limits` `264 B`） |
| **候选查找**：字典探测 (命中 / 未命中 次) | `0`（`0` / `0`） | `4`（`4` / `0`） | `4`（`4` / `0`） |
| **依赖交付**：槽 0 → 槽 2（`8 B` 输出 + `32 B` 证据）通道 | 经线缆随槽 2 `SOLVE`+`VERIFY` 发送（`80 B`） | 协调器内存本地读取，线缆 `0 B` | 协调器内存本地读取，线缆 `0 B` |
| **最终归并**：`PUBLISH` 归并叶子数 / 输入字节 / 证据列表字节 | `4` 槽 / `32 B` / `128 B` | `4` 槽 / `32 B` / `128 B` | `4` 槽 / `32 B` / `128 B` |

---

## 5. 批次 B2 对照：首输入变更与依赖级联（2 命中 / 2 未命中，输出 `[3, 2, 6, 11]`）

槽 0 由 `literal(2)` 改为 `literal(3)`；槽 0 与依赖槽 2 `double(0)` 未命中并重新派发，槽 1 与槽 3 命中复用（口径 S1）。

| 账目维度（原始单位分列） | `no_reuse` | `manual_reuse`（`{1:0, 3:3}`） | `auto_reuse=True` |
| :--- | :---: | :---: | :---: |
| 目标协议计费 `charged_gas` (`gas`) | `32938` | `16474`（`8232 + 8242`） | `16474`（`8232 + 8242`） |
| 派发：`SOLVE` / `VERIFY` (Rust 子进程) | `4` / `4` | `2` / `2` | `2` / `2` |
| 线缆 CBOR 总字节 (`B`) | `6508` | `3300`（`1340+294+1550+116`） | `3300`（`1340+294+1550+116`） |
| 接纳：`ACCEPT` / `REUSE` / 复用映射 | `4` / `0` / `{}` | `2` / `2` / `{1: 0, 3: 3}` | `2` / `2` / `{1: 0, 3: 3}` |
| `Journal.add` 提交 / 累计写盘 / 终态 `cbor` | `14` / `55070 B` / `7285 B` | `10` / `25473 B` / `4135 B` | `10` / `25473 B` / `4135 B` |
| live `apply_event` / live `apply_reuse` (扫描步) | `105` / `0` (`0`) | `55` / `5` (`38` 步；单遍 `17` 步) | `55` / `5` (`38` 步；单遍 `17` 步) |
| `Job.question` = `baseline.ask` (live 总次) | `68` | `37`（run `2` + 帧 `4+26` + reuse `5`） | **`41`**（run `6` + 帧 `4+26` + reuse `5`） |
| 候选建索引 + 查找：`reuse_key` / 探测 (命中/未命中) | `0` / `0` | `0` / `4` (`2`/`2`) | `4+4`（建索引 `14` 事件/`3054 B`）/ `4` (`2`/`2`) |
| 槽 0 → 槽 2 依赖交付通道 | 线缆（`80 B`） | 线缆（`80 B`，槽 0 与槽 2 均派发） | 线缆（`80 B`，槽 0 与槽 2 均派发） |

---

## 6. 批次 B3 对照：单槽上限变更（1 未命中 / 3 命中，输出 `[2, 2, 4, 11]`）

任务不变，仅槽 0 上限由 `8232` 变为 `8233`（口径 S1）。

| 账目维度（原始单位分列） | `no_reuse` | `manual_reuse_cap_aligned`（`{1:0, 2:2, 3:3}`） | `auto_reuse=True` |
| :--- | :---: | :---: | :---: |
| 目标协议计费 `charged_gas` (`gas`) | `32938` | `8232` | `8232` |
| 派发：`SOLVE` / `VERIFY` (Rust 子进程) | `4` / `4` | `1` / `1` | `1` / `1` |
| 线缆 CBOR 总字节 (`B`) | `6508` | `1604`（`647+147+752+58`） | `1604`（`647+147+752+58`） |
| 接纳：`ACCEPT` / `REUSE` / 复用映射 | `4` / `0` / `{}` | `1` / `3` / `{2: 2, 1: 0, 3: 3}` | `1` / `3` / `{2: 2, 1: 0, 3: 3}` |
| `Journal.add` 提交 / 累计写盘 / 终态 `cbor` | `14` / `55070 B` / `7285 B` | `8` / `13295 B` / `2468 B` | `8` / `13295 B` / `2468 B` |
| live `apply_event` / live `apply_reuse` (扫描步) | `105` / `0` (`0`) | `36` / `9` (`78` 步；单遍 `27` 步) | `36` / `9` (`78` 步；单遍 `27` 步) |
| `Job.question` = `baseline.ask` (live 总次) | `68` | `26`（run `3` + 帧 `2+12` + reuse `9`） | **`30`**（run `7` + 帧 `2+12` + reuse `9`） |
| 候选建索引 + 查找：`reuse_key` / 探测 (命中/未命中) | `0` / `0` | `0` / `4` (`3`/`1`) | `4+4`（建索引 `14` 事件/`3054 B`）/ `4` (`3`/`1`) |
| 槽 0 → 槽 2 依赖交付通道 | 线缆（`80 B`） | 槽 0 派发产出 `2`，槽 2 本地复用（线缆 `0 B`） | 槽 0 派发产出 `2`，槽 2 本地复用（线缆 `0 B`） |

> **与 `SHA_CONSISTENCY_STATUS = "DISABLED"` 下的手填表对比**：在 `test_m9_contract.py` 的 `test_changed_cap_and_dependency_input_reject`（L79–L82）中，因为题目摘要一致性停用，手工指定 `reuse={0: 0}` 不会被 `Journal.apply_reuse` 拒绝；而 `auto_reuse=True` 在 `reuse_key` 中显式纳入 `c.encode(question["limits"])`，因此槽 0 因 `gas_limit=8233 != 8232` 未命中并重新派发。派发后槽 0 输出仍为 `2`，随后就绪的槽 2 绑定输入 `INT.pack(2)` 且上限仍为 `8242`，因此自动命中源槽 2，无须派发槽 2。

---

## 7. 三口径对比汇总（S1 / S2 / S3，分单位列报，不换算）

下表将三个批次的 `charged_gas`、Python `solve`、Rust 复核子进程、线缆 CBOR 字节、磁盘源读取与 `Journal.add` 提交次数按口径并列（`manual_reuse` 与 `auto_reuse` 在此五项粗粒度指标上一致；两者在 `Job.question`、候选索引/查找与 `apply_reuse` 扫描步数上的精确差异见第 4–6 节）：

| 批次与路径 | S1 仅目标 `run` (`gas` / `solve` / `rust_v` / `wire` / `commits`) | S2 目标 + 1 次冷加载 `source_journal` (`gas` / `solve` / `rust_v` / `src_read`) | S3 源历史 + 1 次加载 + 目标 (`gas` / `solve` / `rust_v` / `wire` / `commits`) |
| :--- | :--- | :--- | :--- |
| **B1 `no_reuse`** | `32938` / `4` / `4` / `6508 B` / `14` | `32938` / `4` / `4` / `0 B` | `65876` / `8` / `8` / `13016 B` / `28` |
| **B1 `manual_reuse` / `auto_reuse`** | `0` / `0` / `0` / `0 B` / `6` | `0` / `0` / **`4`** / `7285 B` | `32938` / `4` / **`8`** / `6508 B` / `20` |
| **B2 `no_reuse`** | `32938` / `4` / `4` / `6508 B` / `14` | `32938` / `4` / `4` / `0 B` | `65876` / `8` / `8` / `13016 B` / `28` |
| **B2 `manual_reuse` / `auto_reuse`** | `16474` / `2` / `2` / `3300 B` / `10` | `16474` / `2` / **`6`** / `7285 B` | `49412` / `6` / **`10`** / `9808 B` / `24` |
| **B3 `no_reuse`** | `32938` / `4` / `4` / `6508 B` / `14` | `32938` / `4` / `4` / `0 B` | `65876` / `8` / `8` / `13016 B` / `28` |
| **B3 `manual_reuse_cap_aligned` / `auto_reuse`** | `8232` / `1` / `1` / `1604 B` / `8` | `8232` / `1` / **`5`** / `7285 B` | `41170` / `5` / **`9`** / `8112 B` / `22` |

---

## 8. 实测观察与分析（严格限于上述输入与实现）

1. **协议计费与实际工作分离**：`target.charged` 仅记录经复核接纳的 `SOLVE` gas（以及失败时的 `NO_REPLY` cap）。在 B1 的 `auto_reuse` 中，目标协议计费为 `0 gas`、派发与线缆字节均为 `0`，但协调器仍完成了 `1` 次索引构建（扫描 `14` 条源事件、解码 `3054 B` 请求、构建 `3` 个唯一键）、`4` 次目标查找、`22` 次 `Job.question` / `baseline.ask`、`6` 次 `Journal.add` 落盘写（累计 `3508 B`、`6+6` 次 `fsync`）及 live `98` 步（单遍 `31` 步）`apply_reuse` 扫描。
2. **源记录加载重验在冷启动 `K = 1` 下决定复核子进程账目**：由于 `source_journal` 会对源日志内全部 `4` 条 `ACCEPT` 预先重跑 Rust 复核器，若进程冷加载后仅执行 `K = 1` 次目标作业（口径 S2）：
   - 按 Rust 复核子进程单维计数：B1 与原路径持平（`4 vs 4`），B2 多 `+2` 次（`6 vs 4`），B3 多 `+1` 次（`5 vs 4`）；
   - 按 `charged_gas`、Python `solve`、线缆 CBOR 字节和 `Journal.add` 提交次数：三批次在 `K = 1` 即均低于原路径；
   - 若同一 `verified_source` 驻留内存被复用于 `K` 次同构目标作业，仅按 Rust 复核子进程单维计数，B1 与 B3 在 `K ≥ 2` 时低于原路径（`0·K + 4 < 4K`、`1·K + 4 < 4K`），B2 在 `K ≥ 3` 时低于原路径（`2·K + 4 < 4K`）。上述多维增减之间缺少共同单位，不做综合折算（见 `#124`）。
3. **`auto_reuse` 相对 `manual_reuse` 的精确额外工作**：
   - 在全部三个批次中，`auto_reuse` 的候选发现开销完全固定为：索引期 `14` 条事件扫描 + `4` 次请求解码（`3054 B`）+ `4` 次 `reuse_key`（`816 B` 问题解码、`264 B` 限制编码）+ `3` 唯一键（载荷 `1266 B`）；查找期 `4` 次 `reuse_key`（`816 B` 解码、`264 B` 编码）+ `4` 次字典探测。
   - 此外，因 `general_vm.py` 在查找处调用 `bound = job.question(slot, journal.accepted)` 后，命中分支又再次调用 `job.question(slot, journal.accepted)["question"]`（未复用 `bound["question"]`），导致 `auto_reuse` 在 B1/B2/B3 均比 `manual_reuse` 多出恰好 **`+4` 次 `Job.question` / `baseline.ask`**（每槽 +1 次；命中槽为重复调用，未命中槽为查找前一次调用）。
   - 在 B1 中，`auto_reuse` 采用 `setdefault` 保留源日志首个 `ACCEPT`（槽 0 位于 `source.events[3]`），因此目标槽 0 和槽 1 均指向源槽 `0`，使 `apply_reuse` 线性扫描步数由 `manual_reuse`（`{0:1, 1:0, ...}`）的 live `113` 步 / 单遍 `34` 步降至 live `98` 步 / 单遍 `31` 步（单遍少 `3` 步、live 少 `15` 步）。
4. **`Journal.add` 增量重放放大的写盘与校验成本**：当前 `Journal.add` 每次提交都会从头重放全部已有事件并重写完整 `journal.cbor`（见 `general_job.py:371-382`）。`REUSE` 将单槽日志由 `RESERVE + ANSWER + ACCEPT` 3 条缩为 1 条，使 B1 累计写盘从 `55070 B` 降至 `3508 B`、`apply_event` 从 `105` 次降至 `21` 次；同时需要注意，B1 `no_reuse`（执行序 `0→2→1→3`）的累计写盘（`55070 B`）比 Phase 0a（执行序 `0→1→2→3`，`54794 B`）多 `276 B`，正是因为较大的 `double` 槽（`1696 B` vs `1604 B`，差 `92 B`）提前了 3 次提交进入全量重放写盘。

---

## 9. 可复跑命令与验收方式

在包含 PR #227（`feat/m9-bound-reuse`）或已合并该入口的仓库根目录执行：

```bash
# 1. 运行确定性账目回放，并与归档日志逐字节比对
python3 -B study/element-memoization/experiments/M9-accounting/m9-reuse-accounting-20261129.py \
  | cmp -s - study/element-memoization/experiments/M9-accounting/m9-reuse-accounting-20261129.log

# 2. 可选：导出确定性 JSON 数据
python3 -B study/element-memoization/experiments/M9-accounting/m9-reuse-accounting-20261129.py --json

# 3. 可选：附加非确定性墙钟毫秒参考（仅作机器相关观察，不参与 cmp 验收）
python3 -B study/element-memoization/experiments/M9-accounting/m9-reuse-accounting-20261129.py --timing
```

验收条件：命令 1 退出码为 `0`（标准输出与 `m9-reuse-accounting-20261129.log` 逐字节一致），且全部批次路径均通过脚本内置的 `PUBLISHED` 终态、目标输出等值及最终 `Journal` 单遍重放核对。

限定条件：脚本依赖本地 `rustc` 编译 `experiments/aclt-rir-stats-probe/src/independent_executor.rs`（或通过 `--executor PATH` 指定预编译二进制），并要求 `general_vm.run` 已具备 PR #227 的 `auto_reuse` 参数；结果仅适用于本实验固定的 4 槽 `integer-vector/1` 作业、单机可信宿主机 `exchange` 路径与当前 `SHA_CONSISTENCY_STATUS = "DISABLED"` 实现。
