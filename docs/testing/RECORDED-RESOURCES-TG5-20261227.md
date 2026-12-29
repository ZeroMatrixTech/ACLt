# TG-5 改变资源上限时，旧执行能说明什么

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [实现](../../experiments/aclt-minimal-verifier-baseline/recorded_resources.py) · [专项回归](../../experiments/aclt-minimal-verifier-baseline/tests/test_recorded_resources.py)

**一次成功执行可以回答多组额度问题。能回答哪些，取决于记录里留下了哪些步骤。** 例如五元素样例按块大小 2 处理 `[3, -1, 5, 8, -2]`，成功输出 144 字节，已用 9,425 gas。最后一次写出前已用 9,392，写出需要 17，写完还有指令要执行。

下表保持原工件、输入、两页内存和调用深度上限不变。数字为目标执行规则下的 `gas_used`。表中的“未知”只表示这一份材料不足，仍可使用[固定工件计量依据](STATS-FAILURE-PATHS-TG5-20261227.md)或另一次执行。

| gas 上限 | 输出上限 | 只有最终结果 | 另有旧宿主调用记录 | 有逐步记录 |
| ---: | ---: | --- | --- | --- |
| 9,408 | 143 | 未知 | gas 耗尽 9,392 | gas 耗尽 9,392 |
| 9,409 | 143 | 未知 | 输出超限 9,409 | 输出超限 9,409 |
| 9,424 | 144 | 未知 | 未知 | gas 耗尽 9,424，丢弃全部 144 字节 |
| 9,425 | 144 | 成功 9,425 | 成功 9,425 | 成功 9,425 |

## 三种记录的适用条件

限于 `aclt.exp.rir-stats-exact@1` 的[独立执行子集](../../experiments/aclt-rir-stats-probe/independent-contract.json)和[现有单步语义](../../experiments/aclt-minimal-verifier-baseline/SEMANTICS.md)。程序无法直接查询剩余 gas、输出额度或深度上限。内存固定两页，初始状态、导入函数、计量和 trap 顺序保持原样。以下用法都要求调用方已知原执行对应的规则、工件原文、输入原文和原上限，并且执行环境能够正常工作。

- `from_trusted_outcome` 接收已有的规范 CBOR 结果。成功时输出只追加，所以只要目标能容纳最终输出、覆盖已用 gas，且深度上限不收紧，即可沿用该结果。失败时看不到已丢弃的输出，要求目标 gas 至少覆盖已用量，输出和深度上限都不收紧。若原因为 gas 耗尽，目标 gas 还须在已用量与原上限之间，含两端。若原因为输出或深度超限，出错的那一项保持原限。其他任务 trap 及 `ABORT` 保留原原因、实耗和适用的终止码。这些只是本入口采用的充分检查。
- `from_trusted_host_report` 读取旧 [execute.py](../../experiments/aclt-rir-stats-probe/execute.py) 的成功报告。用导入调用的名称、实参和扣费后的累计 gas 定位扣费区间，按原顺序累计输出。额度落在某次导入的扣费区间内时，返回扣费前的实耗。付得起才可能触发该次写出的输出限制。普通指令间隙及更低的调用深度上限缺少依据。只读取成功路径，以免把参数错误的调用当成一次有效写出。
- `record_execution` 在一次普通求值中选择开启记录。[Python 执行器](../../experiments/aclt-rir-stats-probe/runtime.py)留下每次尝试扣费所需的累计 gas、通过参数检查的累计写出长度与对应扣费位置、每个模块调用深度第一次尝试进入的位置。最后一次付不起的费用只记要求，不算已付。查询时按记录的先后次序取第一个能付费却超出输出或深度上限的位置。若在此前或该步已经付不起费用，则取上一笔已付的累计值。若通过所有已知检查，只有旧记录已观察到成功、主动终止或其他非资源 trap 时才沿用其结果。跨过原资源停点后没有观察到的效果保留未知。

`predict` 对目标重新做 `ask` 的静态检查，逐字节比较原工件和输入。返回候选的规范 `Outcome` 字节或 `None`。无效题目仍由 `QuestionRejected` 报告，记录结构错误由 `CodecError` 报告。宿主故障没有任务结果。旧报告单独缺少原始字节和上限，调用方需另有这些材料。读取入口检查字段、范围和已记录的费用次序，依赖调用方已掌握正确的执行对应关系。[当前政策](../development-policy.md)下摘要只作记录，本实验不证明记录完整性、来源真实性或摘要绑定。

## 从失败记录放宽上限

若旧执行在 9,392 gas 停下，逐步记录显示下一笔至少要累计到 9,409。调到 9,408 仍能确定 gas 耗尽，调到 9,409 就缺少这一步扣费后的观察。另做整题对照，输出上限 143 时是输出超限。再把 gas 放到 9,425、输出上限调到 144 才成功。若把输出收紧到 96，原停点之前已有一次要求累计写到 104 字节的调用，可以直接定位到 9,284 gas 的输出超限。

最终实耗相同也会隐藏扣费差别。仓库的 `multiply` 和连续六条 `nop` 是两份不同工件，充足时都返回空输出，已用 8,198。把 gas 调到 8,196，乘法前只付了 8,194，下一步要付 3。另一工件能逐条付到 8,196。两者都报 gas 耗尽，完整结果字节不同。另测[依赖输入次序的工件](RESOURCE-OUTCOMES-TG5-20261227.md)，调换首块两值后 9,460 gas 从耗尽变为足够。对照使用各自的整题记录，未对这些工件套用统计分片公式。

## 复跑与结果

下列命令从仓库根目录开始。第一段直接读取[仓库历史向量](../../experiments/aclt-rir-stats-probe/tests/independent-vectors.json)，无需重新求值。四元素记录可确认 9,126 gas 和 96 字节下的成功结果。只看这一份终态，把 gas 改为 9,125 后返回 `UNKNOWN`。另一个 `gas-short` 向量有该次实际结果，第一段没有读它来补齐。

```sh
cd experiments/aclt-minimal-verifier-baseline
PYTHONPATH=tests python3 -B - <<'PY'
from baseline import RULE
from recorded_resources import from_trusted_outcome
from test_baseline import VECTORS, fixture
from tools.verification_profile import codec

artifact, data, old = fixture("stats")
outcome = bytes.fromhex(VECTORS["stats"]["expected"]["canonical_outcome_hex"])
record = from_trusted_outcome(artifact, data, old, outcome, rule=RULE)
for gas in (9126, 9125):
    raw = record.predict(artifact, data, dict(old, gas_limit=gas, output_limit=96))
    print(gas, codec.decode(raw)["outcome"] if raw is not None else "UNKNOWN")
PY
```

继续在同一目录运行，第二段对五元素输入执行一次，分别保留终态和逐步记录。已有旧版成功报告时，可用 `from_trusted_host_report(artifact, data, source, report, rule=RULE)` 直接传入该次报告的 JSON 对象，`source` 须为该次的真实上限。

```sh
python3 -B - <<'PY'
from baseline import RULE
from dualhost import fixture
from recorded_resources import record_execution, from_trusted_outcome
from tools.verification_profile import codec

artifact, data, source = fixture()
record = record_execution(artifact, data, source)
brief = from_trusted_outcome(artifact, data, source, record.outcome, rule=RULE)
for gas, size in [(9408, 143), (9409, 143), (9424, 144), (9425, 144)]:
    limits = dict(source, gas_limit=gas, output_limit=size)
    for label, saved in [("terminal", brief), ("steps", record)]:
        raw = saved.predict(artifact, data, limits)
        result = codec.decode(raw) if raw is not None else {}
        print(gas, size, label, result.get("outcome", "UNKNOWN"), result.get("gas_used"))
PY
python3 -B tests/test_recorded_resources.py -v
python3 -B tests/test_resource_outcomes.py -v
make -C ../.. test-rir-independent
```

本次在 Linux x86_64、Python 3.14.4、rustc 1.93.1 上运行。新增 14 项、[原资源专项](../../experiments/aclt-minimal-verifier-baseline/tests/test_resource_outcomes.py) 19 项、独立执行回归 161 个用例均通过。未做虚拟机、物理双机或生产验证。

| 固定对照 | 查询数 | 终态可确定 | 旧宿主报告可确定 | 逐步记录可确定 | 逐步记录仍未知 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 五元素成功记录，逐档改变单项上限 | 1,378 | 1 | 663 | 1,378 | 0 |
| 四份递归失败记录，各查 300 组上限 | 1,200 | 13 | 不适用 | 964 | 236 |

- 第一行原上限为 9,425 gas、144 字节、深度 1。输出上限固定 144 时遍历 8,192 至 9,425 gas，再固定 9,425 gas 遍历输出上限 0 至 143。含原题一次。旧宿主报告覆盖 518 个导入扣费区间内的 gas 取值、144 个输出不足的目标及原题。三种记录独立作答，再与固定工件计量入口对照。原资源专项对同样的 1,378 个目标逐个执行 Python 与独立 Rust，核对完整规范字节。记录查询期间禁止调用 `Runner.run`。
- 第二行中每层写 1 字节再调用自身。来源分别在未付调用费、第二次写出、首次进入第 4 层、首次进入第 5 层时停止。每份记录取 15 个 gas 边界值、0 至 4 字节、深度 1 至 4 的组合，包含来源自身。逐个目标另做 Python 与 Rust 对照。测试按四个停点分别列出哪些查询有足够记录，检查可确定项的结果字节和其余项的未知状态。
- 另外逐份读取历史向量中 12 份任务结果，各选一组与原题不同且可沿用结果的上限，分别独立核对来源与目标。旧宿主报告由原有命令在本轮生成，历史向量未改动。上述计数限于所列样例和查询分布，不能解释成生产环境命中率。

## 兼容影响与下一步

逐步记录在本地内存中按需开启，普通 `solve` 默认不开启。五元素成功样例实测保留 706 个扣费位置、18 个累计写出长度、18 个写出扣费位置。这三组数组的有效数据共 2,968 字节，另有一项深度记录。该数值不含容器开销、额外容量、工件、输入与结果。长路径的记录占用随尝试步数增加。调用 `predict` 仍有静态检查、查找和构造结果的实际工作。目标 `gas_used` 描述在新上限下执行程序的结果。来源实际求解、查询开销和实验中的独立复核各自发生，本轮未把预测值计作新增求解支出，也未测量净节省。

未改动固定工件分配、派发、M9 接纳与结算。候选不会自动获准交付。仍需研究能否在缺少后续记录时利用其他已知条件缩小未知范围，以及保存哪些信息足以支持预期查询。通用性质见 [#122](https://github.com/ZeroMatrixTech/ACLt/issues/122)，跨部署交付仍按 [#214](https://github.com/ZeroMatrixTech/ACLt/issues/214) 的声明核对。
