# M9 · 四个槽位的候选来源与接纳依据

> 状态：[#222](https://github.com/ZeroMatrixTech/ACLt/issues/222) 的交付，2026-11-29。本文只描述 `origin/main` 在 `20d4acc` 的代码，以及在本机上跑的本地实测，不改代码。并行的 [#223](https://github.com/ZeroMatrixTech/ACLt/issues/223)（PR [#227](https://github.com/ZeroMatrixTech/ACLt/pull/227)，尚未合入）只改候选的产生方式，接纳仍走下文的 `apply_reuse`。本文不提出通用键规范。

文中的行号指以下三个文件：

- `general_job.py`：[experiments/aclt-minimal-verifier-baseline/general_job.py](../../experiments/aclt-minimal-verifier-baseline/general_job.py)
- `general_vm.py`：[experiments/aclt-minimal-verifier-baseline/general_vm.py](../../experiments/aclt-minimal-verifier-baseline/general_vm.py)
- `test_m9_contract.py`：[experiments/aclt-minimal-verifier-baseline/tests/test_m9_contract.py](../../experiments/aclt-minimal-verifier-baseline/tests/test_m9_contract.py)

## 结论

- **目标槽 0 需要的值是 2。** 源槽 0 和源槽 1 都给出 2，它们的冻结帧与目标槽 0 的帧逐字节相同（copy 程序、输入 2、gas 上限 8232），两条证据都会被接纳。源槽 2 和源槽 3 的输出分别是 4 和 11，族输出检查会拒绝。
- **摘要停用以后，接纳只看两件事：** 记录查找是否通过，输出值是否与目标槽要求的值相符。源帧和目标帧之间的冻结题目比较已经停用（`general_job.py:356-357`、`:142`），代码里也没有其他地方比较两帧的程序、输入或 gas 上限。
- **改变 cap，复用仍被接纳。** 测试里的 8233 是这样，降到 8231 也是这样，尽管 8231 低于源答案实际用掉的 8232 gas，同一计划现场执行时反而会失败。只有 cap 落到执行器支持域外才会被拒，例如 cap=1。
- **改变依赖值会被拒绝。** 目标槽 0 改成 literal 3 以后，槽 2 要的是 6，源槽 2 给的是 4，族输出检查拒绝。依赖证据换了但依赖值没变时照样接纳：测试里目标槽 0 取自源槽 1，槽 2 仍然接纳源槽 2。
- **“同一声明换计划”是测试覆盖的条件，不是代码强制的条件。** `apply_reuse` 不检查声明身份。换了声明，只要逐槽的值相符，复用照样接纳。

## 用例与条件

基线是 `test_m9_contract.py:36-104` 的 `ReuseTests`：

- **源执行：** `fixture(bytes(32), DEFAULT_BUDGET)` 换成任务 `[literal 2, literal 2, double 0, literal 11]`，nonce 为 `a`×32，树形计划 `[[0,1],[2,3]]`，caps 为 `[8232, 8232, 8242, 8232]`，预算 41,170。现场派发后发布 `[2,2,4,11]`，计费 32,938（`test_m9_contract.py:48-53`）。
- **源证据：** 由 `source_journal` 加载（`general_vm.py:631-638`，前置检查见下文）。
- **目标执行：** 同一声明，平铺计划 `[0,1,2,3]`，nonce 为 `b`×32，caps、依赖和工件不变（`test_m9_contract.py:54-55`）。
- **接纳入口：** 测试辅助函数 `reuse` 直接写 `REUSE` 事件（`test_m9_contract.py:57-62`）；`run(..., source=, reuse={目标槽: 源槽})` 按表写同样的事件（`general_vm.py:378-385`）。两条路都经 `Journal.add` → 重放 → `apply_reuse`（`general_job.py:363-386`、`:337-361`）。

源执行四个 `ACCEPT` 的冻结帧（本地实测）：

| 源槽 | 任务 | 程序 | 输入 | gas 上限 | dependency 字段 | 答案输出 | gas_used |
| ---: | --- | --- | ---: | ---: | --- | ---: | ---: |
| 0 | literal 2 | copy | 2 | 8232 | 空 | 2 | 8232 |
| 1 | literal 2 | copy | 2 | 8232 | 空 | 2 | 8232 |
| 2 | double 0 | double | 2 | 8242 | 源槽 0 的接纳记录值 | 4 | 8242 |
| 3 | literal 11 | copy | 11 | 8232 | 空 | 11 | 8232 |

运行环境：Linux 7.0.0-44-generic，Ubuntu 26.04.1 LTS，Python 3.14.4，rustc 1.93.1。执行器由 `experiments/aclt-rir-stats-probe/src/independent_executor.rs` 现场编译。单进程本地运行，不起来宾，不走网络。

## 四个槽位

目标帧由 `Job.question` 生成（`general_job.py:126-136`）。冻结题目只包含规则、工件摘要、输入摘要和 limits（`baseline.py:76-81`）。dependency 字段只写在请求帧里，不进入冻结题目。

| 目标槽 | 任务 | 目标输入（冻结帧） | 全部可用来源（本地实测） | 目标接纳处 | 摘要停用后实际起作用的检查 |
| ---: | --- | --- | --- | --- | --- |
| 0 | literal 2 | copy 程序；输入 i64 `2`；gas 上限取 `caps[0]`=8232；dependency 为空 | 源槽 0、源槽 1：帧与目标逐字节相同，接纳。也可以不复用，照常派发。源槽 2、源槽 3 被 R11 拒绝 | `accepted[0]`：output 取自源接纳记录，evidence 为本条 `REUSE` 的记录值（`general_job.py:361`） | R1–R7、R10–R12；R11 的期望值是 2 |
| 1 | literal 2 | 同槽 0；gas 上限取 `caps[1]`=8232 | 同槽 0。测试使用交叉映射 0←1、1←0（`test_m9_contract.py:67`） | `accepted[1]` | 同槽 0 |
| 2 | double 0 | double 程序；输入取目标 `accepted[0].output`；gas 上限 8242；dependency 取目标 `accepted[0].evidence` | 目标槽 0 接纳后才轮到它（R2）。不管槽 0 来自源槽 0、源槽 1 还是现场派发，只要输出是 2，源槽 2 就会被接纳。此时目标帧的 dependency 与源帧不同，代码不比较这个字段。源槽 0、1、3 被 R11 拒绝 | `accepted[2]` | R1–R7、R10–R12；R11 的期望值是 2×`accepted[0]` 的值 |
| 3 | literal 11 | copy 程序；输入 i64 `11`；gas 上限 8232；dependency 为空 | 只有源槽 3。源槽 0、1、2 被 R11 拒绝 | `accepted[3]` | R1–R7、R10–R12；R11 的期望值是 11 |

4×4 接纳矩阵（槽 2 一行先以源槽 0 接纳目标槽 0）：

| 目标槽 \ 源槽 | 0 | 1 | 2 | 3 |
| ---: | --- | --- | --- | --- |
| 0 | 接纳 | 接纳 | `output violates task family` | `output violates task family` |
| 1 | 接纳 | 接纳 | `output violates task family` | `output violates task family` |
| 2 | `output violates task family` | `output violates task family` | 接纳 | `output violates task family` |
| 3 | `output violates task family` | `output violates task family` | `output violates task family` | 接纳 |

以下几类不能作为来源：

- 源日志里由 `REUSE` 接纳的槽：拒绝原因为 `source must be an original verified acceptance`（R6，本地实测：以一次全复用的目标执行作为第三次执行的来源）。
- 目标执行自身（R3）。
- 目标槽已经有过尝试：哪怕只是 `RESERVE` 之后得到 `NO_REPLY`，也会因 `slot cannot accept reused evidence` 被拒（R2，本地实测）。

## 接纳时实际执行的检查

所有检查都在 `apply_reuse`（`general_job.py:337-361`）中执行，顺序与下表相同。“停用”指该检查被 `digest_consistency` 包裹后恒为真（`general_job.py:4-8`）。

| 编号 | 检查 | 位置 | 状态 | 拒绝信息 | 证据 |
| --- | --- | --- | --- | --- | --- |
| R1 | 事件字段集合恰好是 `kind, slot, source_execution, source_slot, source_evidence, question_id` | `:338` | 执行 | codec 字段错误 | — |
| R2 | 目标槽在 `ready()` 中（未接纳且依赖已接纳），且该槽没有任何尝试 | `:340-341`，`ready` 在 `:218-221` | 执行 | `slot cannot accept reused evidence` | `test_m9_contract.py:103-104`；NO_REPLY 后复用，本地实测 |
| R3 | `source_execution` 等于已加载源日志的 `execution_id`，且不等于目标自身的 | `:342-343` | 执行；比较的取值是摘要 | `wrong source execution` | `test_m9_contract.py:94-95` |
| R4 | 目标与来源都是 `Job` | `:344-345` | 执行 | `unsupported evidence reuse family` | — |
| R5 | 源槽在源日志中有接纳记录，且 `source_evidence` 等于该记录的 evidence | `:346-349` | 执行；比较的取值是摘要 | `missing or wrong source acceptance` | `test_m9_contract.py:96-99` |
| R6 | 该源槽的接纳来自原始 `ACCEPT`，不是 `REUSE` | `:350-352` | 执行 | `source must be an original verified acceptance` | 本地实测 |
| R7 | 目标冻结题目能够生成。`ask` 调用 `validate`，要求 gas 上限在 8192 到 50,000,000 之间、页数为 2 等 | `:354` → `baseline.py:60-81` → `experiments/aclt-rir-stats-probe/independent.py:54-55` | 执行 | `RIR_REJECT_LIMITS` 等 | cap=1，本地实测 |
| R8 | 源题目摘要等于目标题目摘要；事件的 `question_id` 等于目标题目摘要 | `:355-357` | **停用** | （原为 `frozen question mismatch`） | `test_m9_contract.py:82`；`question_id` 填 `z`×32 仍被接纳，本地实测 |
| R9 | 源答案里的 `question_id` 等于目标题目摘要 | `:358` → `:142` | **停用** | （原为 `answer is for another question`） | — |
| R10 | 源答案能解出 `outcome`、`gas_used`，`output` 可缺省 | `:358` → `:143-144` | 执行 | codec 字段错误 | — |
| R11 | 族输出检查：`outcome` 为 `OK`，`output` 为 8 字节，等于按**目标**任务算出的期望值（literal 取字面值，double 取目标 `accepted[依赖]` 的值乘 2，并要求在 i64 范围内） | `:359` → `:147-154` | 执行 | `output violates task family`、`task did not return a composable value` | `test_m9_contract.py:88-89`；上面的矩阵 |
| R12 | 源答案输出等于源接纳记录的 output | `:360` | 执行 | `source output differs from accepted result` | — |

以下检查在复用路径上**不调用**，也没有对应代码：

- `check_answer`：`gas_used ≤ caps[slot]`（`:156-157`）。现场执行在 `ANSWER` 时调用它（`:311`），`apply_reuse` 不调用。
- `check_verdict`（`:159-161`）。源端的 verdict 已在源日志重放时检查过。
- 源帧与目标帧的 `artifact`、`data`、`limits`、`dependency` 逐项比较。`apply_reuse` 从源请求中只读两个字段（`:353`）：`question` 只用于已停用的 R8，`answer` 用于 R9–R12（`:358`）。

重复提交和持久化的行为：

- 逐字节相同的 `REUSE` 事件再提交一次时，`add` 返回 `None`，不追加事件（`:368-369`，`test_m9_contract.py:100-102`）。
- 每次 `add` 都先用一份新的 `Journal` 重放全部事件，通过后才写盘（`:370-377`）。被拒绝的事件不会落盘。
- 含 `REUSE` 的日志重放时同样要传入 `source`（`test_m9_contract.py:76`）。

## 源证据的前置检查

`run` 只要求 `reuse` 与 `source` 同时出现（`general_vm.py:367`），不负责检查来源。来源由调用方用 `source_journal` 加载（`general_vm.py:631-638`）。`ReuseTests` 在 `test_m9_contract.py:53` 加载，来宾路径在 `guest_multivm.py:632` 加载。加载时做以下检查：

1. 用 `Journal` 重放源日志的全部事件。源端每个 `ACCEPT` 都要通过以下检查：请求帧与重算帧整帧字节相等（`general_job.py:321-323`，帧内含 `execution_id`、dependency 等摘要取值的字段）；验证角色与求解角色不同；verdict 为 `ACCEPT`；按**源**任务的族输出检查；`gas_used ≤` 源 cap。
2. 源执行已经发布（`general_vm.py:634`）。
3. 对每个 `ACCEPT` 的请求重新运行 `handle`，结果须与记录的应答逐字节相同（`general_vm.py:637`）。`handle` 会调用 `verify`，也就是用 Rust 执行器在请求帧自带的程序和输入上、按冻结题目里的 limits 重算 outcome，再与答案比较（`baseline.py:113-127`）。`verify` 内部对题目与程序、输入的摘要绑定同样已经停用（`baseline.py:96-100`、`:121`）。

因此，源证据现在能说明的是：源请求帧里的这个程序，在这个输入和这组 limits 下，执行器重算得到的 outcome 与答案一致。

## 改变 cap

只改目标槽 0 的 cap，其余不变（声明相同，计划不同）：

| 目标 `caps[0]` | 复用 0←0 | 同一计划现场执行槽 0 | 依据 |
| ---: | --- | --- | --- |
| 8233 | 接纳 | 输出 2，计费 8232 | `test_m9_contract.py:79-82`；本地实测 |
| 8232（原值） | 接纳 | 输出 2，计费 8232 | 本地实测 |
| 8231 | 接纳 | 在 `ACCEPT` 处被 R11 拒绝：`task did not return a composable value` | 本地实测 |
| 1 | R7 拒绝：`RIR_REJECT_LIMITS` | 生成题目时同样拒绝 | 本地实测 |

现有代码的处理方式：

- cap 只通过 `limits.gas_limit` 进入目标冻结题目（`general_job.py:135`）。题目摘要比较 R8 已停用，`apply_reuse` 又不调用 `check_answer`，所以只要题目还能生成（R7），任何 cap 都会被接纳。
- 8231 低于源答案实际用掉的 8232 gas：复用接纳了一个按目标 cap 现场执行得不到的结果。
- 在 #219 之前，8233 会被 `frozen question mismatch` 拒绝（`git show 496cc7f -- experiments/aclt-minimal-verifier-baseline/tests/test_m9_contract.py`）。[M9 验收报告](MULTIVM-CONTRACT-CLOSURE-20261114.md)第 17 行记的“资源上限变化被拒绝”是当时的结果，原文保留，本文记录的是当前行为。
- `REUSE` 不改变 `charged` 和 `reserved`，目标执行的计费为 0（`test_m9_contract.py:72`）。`Job` 构造时仍然要求预算不少于 `sum(caps)`（`general_job.py:96`）。

**研究依赖：** 如果要说“cap 调大后复用的结果与现场执行相同”，需要执行器在更大的 gas 上限下给出同一 outcome 这一性质。本文只有 8233 一个点的实测，没有建立这个性质。资源上限与陷阱次序的研究见 [#122](https://github.com/ZeroMatrixTech/ACLt/issues/122)。

## 改变依赖值

| 情形 | 现有代码的行为 | 依据 |
| --- | --- | --- |
| 目标槽 0 改为 literal 3（声明随之改变），槽 0 现场派发，然后复用槽 2←源槽 2 | 目标槽 2 的期望值为 2×3=6，源输出为 4，R11 拒绝：`output violates task family` | `test_m9_contract.py:84-89` |
| 同上，在同一目标日志里复用槽 1←源槽 0、槽 3←源槽 3 | 接纳（声明身份不同，R1–R12 中没有检查声明身份的项） | 本地实测 |
| 同上，改用 `run(..., reuse={1: 0, 2: 2, 3: 3})` | 槽 0 派发，槽 1 复用，槽 2 的 `REUSE` 被拒。`run` 直接抛出 `output violates task family`，不回退到派发，也不发布。磁盘上的事件为 `START, RESERVE, ANSWER, ACCEPT, REUSE`，即槽 2 之前的事件 | 本地实测 |
| 依赖证据换了，依赖值不变：目标槽 0 取自源槽 1，再复用槽 2←源槽 2 | 接纳。目标帧的 dependency 是目标槽 0 的 `REUSE` 记录值，源帧是源槽 0 的 `ACCEPT` 记录值，两者不同，代码不比较 | `test_m9_contract.py:64-75`（映射 `{0:1, 1:0, 2:2, 3:3}`）；本地实测 dependency 字段不等 |

拒绝的位置从 R8 移到了 R11：#219 之前这个用例由 `frozen question mismatch` 拒绝（输入摘要不同），#219 之后由族输出检查拒绝（`git show 496cc7f` 中 `test_m9_contract.py` 的断言改动）。

在 integer-vector/1 族中，只要依赖值变了，R11 就会拒绝。前提是：double 的期望值按 `2·v` 精确计算并限定在 i64 范围内（`general_job.py:151-154`）；v 不同，2·v 也不同。这一点由族输出检查保证，与摘要无关。其他任务族是否有同样的效果，取决于各自 `check_output` 的写法，本文不作推论。

## 值可复用与来源证据可接纳

先看两个例子：

- **同一计算：** 目标槽 0 要 2，源槽 0 给的是 copy 程序在输入 2、gas 8232 下的结果，两帧在 question、artifact、data 上逐字节相同。这条证据说明的正是目标槽要算的那件事。
- **同值不同计算：** 把目标槽 0 改成 literal 4，用源槽 2 来复用。源槽 2 的输出也是 4，但那是 double 程序在输入 2、gas 8242 下的结果。现有代码同样接纳（本地实测）。

据此区分两个概念：

- **某值可复用：** 目标任务按族规则要求的值，等于某条源接纳记录的输出。这对应 R11 和 R12。
- **某来源证据可接纳：** `REUSE` 事件通过了 `apply_reuse` 中所有仍在执行的检查。按当前代码，可接纳等于以下三项同时成立：记录查找通过（R1–R6）、目标题目能够生成（R7）、值可复用（R10–R12）。

摘要停用以前，R8 和 R9 要求源题目与目标题目一致，所以能把“同一计算”和“同值不同计算”分开。停用以后代码不再区分这两者。`ReuseTests` 中被接纳的源帧与目标帧在 question、artifact、data 上恰好逐字节相同（本地实测，只有槽 2 的 dependency 字段不同），所以这组测试本身分不出两个概念；上面 literal 4 的例子和下一节的工件互换能分出来。

## 同一声明换计划的适用范围

`Job` 构造时对计划字段的约束（`general_job.py:55-96`），以及这些字段对复用的影响：

| 计划字段 | 同一声明下能否改变 | 是否进入目标冻结帧 | 对复用接纳的影响 | 依据 |
| --- | --- | --- | --- | --- |
| `tree` | 能，但叶序必须是 `0..n-1`（`:65`），只能改变分组 | 否 | 无。归并输出的顺序不变 | `test_m9_contract.py:64-76`：嵌套改平铺，输出 `[2,2,4,11]`，计费 0，没有尝试，重放结果与发布一致 |
| `caps` | 能，每项为正且总和不超过预算（`:66-68`、`:96`） | 进入 `gas_limit` | 只要 R7 能生成题目就接纳，低于源 gas_used 也接纳 | 见“改变 cap” |
| `dependencies` | 不能：必须与声明一致（`:80-85`，`plan changes declared dependencies`） | 进入方式是依赖输出决定输入 | — | — |
| `artifacts` | 计划里的摘要映射与 `Job.artifacts` 的比较已停用（`:70-71`），工件字节可以不同 | 进入 artifact 字段 | 不比较。把 copy 与 double 的工件字节互换后，四槽复用全部接纳；同一计划现场执行槽 0 时，被 R11 拒绝：`task did not return a composable value` | 本地实测 |
| `family` | 不能（`:62`） | — | — | — |

按当前代码，适用范围分三档：

- **测试实际覆盖的范围：** 同一声明，计划只改 `tree`，`caps`、`dependencies`、`artifacts` 不变，每个被接纳的源帧与目标帧在冻结题目、工件和输入上逐字节相同。在这个范围内，复用发布的结果与源执行现场发布的结果一致，都是 `[2,2,4,11]`。
- **代码接纳、但不在上述范围内的：** 改 `caps`（包括低于源 gas_used）、换 `artifacts` 字节、换声明（逐槽按值匹配）。这些情况下，接纳依据只剩记录查找和值相符。
- **代码拒绝的：** 改 `dependencies`、改 `family`，`Job` 构造时就会报错。

[通用分布式作业契约](../07-roadmap/distributed-job-contract.md)第 30 行要求新实例检查“槽位、冻结题目、依赖输入、验证规则和来源条件”。当前实现与这句话的对应关系：

- 槽位：R2 检查。
- 冻结题目：比较已停用（R8、R9）。
- 依赖输入：只按值检查（R11）。
- 验证规则：两端都固定为 `RULE`（`baseline.py:62`、`:93`），`apply_reuse` 不单独比较。
- 来源条件：由 R3–R6 和 `source_journal` 检查。

[M9 来宾验收](MULTIVM-CONTRACT-CLOSURE-20261114.md)在 `c1a1190` 上运行，当时的接纳依据是冻结题目摘要相等，任务为 `[2,3,double 0,11]`，映射为恒等映射（`guest_multivm.py:627-633`）。这是历史结果，不能当作当前代码的结果。

## 复现

在仓库根目录运行。

1. 现有测试：

```bash
python3 -B -m unittest discover -s experiments/aclt-minimal-verifier-baseline/tests -p test_m9_contract.py -v
```

2. 本文“本地实测”各项。以下脚本只读仓库，临时文件放在系统临时目录：

```bash
python3 -B - <<'EOF'
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
sys.path[:0] = ["experiments/aclt-minimal-verifier-baseline", "experiments/aclt-minimal-verifier-baseline/tests"]
from baseline import PROBE, QUESTION_TAG
from general_job import Job, Journal, c, handle
from general_vm import DEFAULT_BUDGET, fixture, run, source_journal
from test_baseline import build_executor
from test_m9_contract import ROLES, change

tmp = TemporaryDirectory(); root = Path(tmp.name)
build_executor(PROBE / "src/independent_executor.rs", root / "x")
ex = lambda role, raw: handle(raw, root / "x")
TASKS = [{"literal": 2}, {"literal": 2}, {"double": 0}, {"literal": 11}]
old = change(fixture(bytes(32), DEFAULT_BUDGET), nonce=b"a" * 32, tasks=TASKS)
src = source_journal(old, run(old, ROLES, root / "s.cbor", ex, order=(0, 1, 2, 3))[0].path, root / "x")
new = change(fixture(bytes(32), DEFAULT_BUDGET, flat=True), nonce=b"b" * 32, tasks=TASKS)

def try_reuse(job, pairs, source=src):
    j = Journal(job, root / "j.cbor", source=source)
    j.add("START", execution=job.execution)
    for slot, s in pairs:
        try:
            j.add("REUSE", slot=slot, source_execution=source.job.execution_id, source_slot=s,
                  source_evidence=source.accepted[s]["evidence"],
                  question_id=c.domain_hash(QUESTION_TAG, job.question(slot, j.accepted)["question"]))
        except ValueError as e:
            return f"REJECT {e}"
    return "ADMIT"

print("matrix", [[try_reuse(new, ([(0, 0)] if t == 2 else []) + [(t, s)]) for s in range(4)] for t in range(4)])
for cap in (8233, 8231, 1):
    job = change(new, nonce=b"c" * 32, caps=[cap, *new.caps[1:]])
    try:
        fresh = run(job, ROLES, root / f"f{cap}.cbor", ex, order=(0, 1, 2, 3), checkpoint=1)[0].charged
    except ValueError as e:
        fresh = f"RAISE {e}"
    print("cap", cap, try_reuse(job, [(0, 0)]), "| fresh:", fresh)
dep = change(new, nonce=b"d" * 32, tasks=[{"literal": 3}, *TASKS[1:]])
try:
    run(dep, ROLES, root / "d.cbor", ex, order=(0, 1, 2, 3), source=src, reuse={1: 0, 2: 2, 3: 3})
except ValueError as e:
    print("dep 3: run raised", e, [k["kind"] for k in c.decode((root / "d.cbor").read_bytes())])
print("dep 3, slots 1/3:", try_reuse(dep, [(1, 0), (3, 3)]))
print("literal 4 <- double:", try_reuse(change(new, nonce=b"e" * 32, tasks=[{"literal": 4}, *TASKS[1:]]), [(0, 2)]))
swap = Job(new.declaration, new.plan, new.execution, {"copy": new.artifacts["double"], "double": new.artifacts["copy"]})
print("swapped artifacts:", try_reuse(swap, [(0, 0), (1, 1), (2, 2), (3, 3)]))
gen2 = run(new, ROLES, root / "g.cbor", lambda *_: None, order=(0, 1, 2, 3), source=src, reuse={i: i for i in range(4)})[0]
print("REUSE as source:", try_reuse(change(new, nonce=b"g" * 32), [(0, 0)],
                                     Journal(new, gen2.path, gen2.events, source=src)))
EOF
```

本机在 `20d4acc` 上的输出（退出码 0），矩阵一行已按目标槽折行：

```text
matrix [['ADMIT', 'ADMIT', 'REJECT output violates task family', 'REJECT output violates task family'],
        ['ADMIT', 'ADMIT', 'REJECT output violates task family', 'REJECT output violates task family'],
        ['REJECT output violates task family', 'REJECT output violates task family', 'ADMIT', 'REJECT output violates task family'],
        ['REJECT output violates task family', 'REJECT output violates task family', 'REJECT output violates task family', 'ADMIT']]
cap 8233 ADMIT | fresh: 8232
cap 8231 ADMIT | fresh: RAISE task did not return a composable value
cap 1 REJECT RIR_REJECT_LIMITS | fresh: RAISE RIR_REJECT_LIMITS
dep 3: run raised output violates task family ['START', 'RESERVE', 'ANSWER', 'ACCEPT', 'REUSE']
dep 3, slots 1/3: ADMIT
literal 4 <- double: ADMIT
swapped artifacts: ADMIT
REUSE as source: REJECT source must be an original verified acceptance
```

以下几项另用逐项探测脚本核对过（与上面同一夹具），结果已写进正文：

- 源帧各字段的取值；
- 目标帧与源帧逐字段相等与否；
- NO_REPLY 之后再复用；
- `question_id` 填 `z`×32。

## 待处理（交维护者）

1. R3、R5 仍以摘要取值是否相等作为拒绝条件（`general_job.py:342-343`、`:348-349`，测试 `test_m9_contract.py:94-99`）。这两处起的是按记录取源的作用。它们是否属于[开发政策](../development-policy.md) §2 列出的“`execution` 等业务路径中以摘要相等或不等为条件的拒绝”，需要维护者判断。本文没有改动。
2. `test_m9_contract.py:78` 的测试名 `test_changed_cap_and_dependency_input_reject` 与 `:82` 的实际行为不符：改 cap 的那一半现在是接纳。这个文件不在本单的独占范围内，所以没有改。
3. 复用接纳既不比较源帧与目标帧（程序、输入、limits），也不检查源 gas_used ≤ 目标 cap。cap 8231、literal 4、工件互换三例在本地都被接纳。要不要在接纳处加帧级比较或 gas 检查、比较哪些字段，由维护者决定。[#223](https://github.com/ZeroMatrixTech/ACLt/issues/223) 的候选侧（PR [#227](https://github.com/ZeroMatrixTech/ACLt/pull/227)）按操作、程序、输入、规则和 limits 选源，被选中的候选仍然经过上面的 R1–R12。
4. 用手填复用表时，只要某槽被拒，`run` 就直接抛出，不回退派发。自动路径命中后若被拒是否也这样处理，由 [#223](https://github.com/ZeroMatrixTech/ACLt/issues/223) 和 [#225](https://github.com/ZeroMatrixTech/ACLt/issues/225) 落实。
5. cap 调大后复用结果与现场执行相同所依赖的执行器性质，见“改变 cap”一节的研究依赖说明，以及 [#122](https://github.com/ZeroMatrixTech/ACLt/issues/122)。
