# TG-5 导入已有结果和宿主报告时直接使用额度快照

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [三种记录的适用条件](RECORDED-RESOURCES-TG5-20261227.md) · [上一轮单次查询](SINGLE-PREDICTION-TG5-20261227.md)

## 已实现行为

[两个导入入口](../../experiments/aclt-minimal-verifier-baseline/recorded_resources.py)现在与 [`ask`](../../experiments/aclt-minimal-verifier-baseline/baseline.py) 共用 `_checked_limits`。先检查规则与原始材料的类型和长度，再复制并检查四项额度的字段与类型，检查工件，最后按普通执行条件检查额度范围。通过后直接用同一份快照核对结果和建立记录，省去构造、解码题目以及为工件和输入生成记录字段的工作。

- `from_trusted_outcome` 继续读取规范 CBOR 结果，按结果种类核对字段、已用 gas 和输出长度等条件。
- `from_trusted_host_report` 继续只接收成功报告。用十六进制输出还原结果并核对原上限，再依次检查宿主调用的参数、扣费次序、读写范围和总写出长度。普通指令间隙仍可能缺少推导依据。
- `record_execution` 也使用同一个记录构造函数。它继续通过 `ask` 和 `solve` 实际求值，用传给求解器的题目还原原额度，避免读回调用方后来修改的字典。

适用范围仍是 `aclt.exp.rir-stats-exact@1`。调用方须独立掌握原执行的规则、工件原文、输入原文、上限和记录之间的对应关系。导入不重新执行任务，也不触发验收、计费或交付。原题不合法时仍先抛出 `QuestionRejected`，结果或报告格式错误由 `CodecError` 报告，宿主故障继续向外传播。遵循[当前政策](../development-policy.md)，未验证摘要绑定、来源真实性或历史记录完整性。

## 实测

[测量脚本](../../experiments/aclt-minimal-verifier-baseline/measure_record_imports.py)分进程运行于上一提交 `80fb450` 和本轮工作树。Linux x86_64、CPython 3.14.4、Unicode 16.0.0。实验预先生成成功报告和逐步求值的参考结果，分别测量调用次数、九次导入的 CPU 时间中位数和单次导入的 Python 新增分配峰值。初测先旧版，复测先本轮。两轮峰值相同。

| 样本 | 导入材料 | 初测旧版 → 本轮 ms | 复测旧版 → 本轮 ms | 峰值旧版 → 本轮 B |
| --- | --- | ---: | ---: | ---: |
| 空输入 | 最终结果 | 0.963 → 0.970 | 1.044 → 0.744 | 7,710 → 7,710 |
| 空输入 | 宿主报告 | 1.026 → 0.963 | 1.006 → 0.879 | 7,582 → 7,582 |
| 大输入 | 最终结果 | 13.987 → 0.981 | 14.468 → 0.762 | 7,550 → 7,550 |
| 大输入 | 宿主报告 | 15.396 → 1.151 | 15.491 → 0.835 | 7,550 → 7,550 |
| 五个整数 | 最终结果 | 3.309 → 3.387 | 4.429 → 3.691 | 8,713 → 8,713 |
| 五个整数 | 宿主报告 | 4.092 → 3.946 | 4.117 → 4.298 | 10,265 → 10,054 |
| 大输出 | 最终结果 | 1.494 → 1.315 | 1.893 → 1.400 | 1,054,490 → 1,053,884 |
| 大输出 | 宿主报告 | 6.603 → 6.149 | 6.387 → 6.470 | 4,199,805 → 4,199,506 |

- 空输入和大输入均使用 287 字节的单条 `nop` 工件，后者输入为 2,000,000 个 `x`。统计样例为 835 字节工件、56 字节输入、144 字节输出。大输出用 360 字节工件和空输入，连续八次各写出两页内存，共 1,048,576 字节。四组均用 50,000,000 gas、4,800,000 输出字节、调用深度 8 和两页内存。
- 每次导入仍检查一次工件。构造题目从一次降至零次，生成记录字段从两次降至零次，`codec.decode` 从两次降至一次，保留结果解码。工件自身另用 `decode_checked`。统计和大输出报告分别仍检查 32 次和 8 次宿主调用。
- 大输入组省去了为生成题目而遍读输入的开销。统计样例两轮用时变化方向不同。同期有其他回归运行，未设置耗时门槛，不能据此推断普遍加速。
- 峰值用 `tracemalloc` 在回收垃圾后分别测量，返回值仍存活，预备材料和解释器常驻量不计。大输出报告单独测量时，十六进制还原、把结果编码为规范 CBOR 和核对结果分别新增 1,048,609、3,147,233 和 1,050,332 字节。每步从备好该步输入后开始测量，各步峰值不能相加。

## 实际检查

- [五项专项](../../experiments/aclt-minimal-verifier-baseline/tests/test_record_imports.py)验证两个导入入口不再生成题目或重新求解。工件检查中清空原额度字典，结果检查仍使用通过校验的同一份快照。另覆盖实际求解前修改字典、题目与载荷同时有误、宿主异常、结果超出原上限与调用记录缺失的报错顺序。
- 两版分别导入五元素样例的最终结果和成功宿主报告，原上限为 9,425 gas、144 字节、深度 1 和两页内存。两种材料各查询 1,378 组额度。最终结果可确定 1 组，宿主报告可确定 663 组。两版的原结果、保留的调用信息、全部 2,756 个查询的状态和候选字节逐项相同。
- 对 32 次调用逐一把累计 gas 改为 9,426，或额外添加一个实参。两版都拒绝全部 64 份报告，分别得到 32 次扣费不一致和 32 次调用参数错误。
- 本轮通过 139 项针对性回归，含上述 5 项和[上轮的 134 项](SINGLE-PREDICTION-TG5-20261227.md#实际检查)。1,200 组递归查询中，逐步记录仍可推导 964 组，236 组未知。另有 Rust 1.93.1 参与的独立 RIR 检查 161 个用例通过。

## 复跑

按[上轮说明](SINGLE-PREDICTION-TG5-20261227.md#复跑)运行已有测试。下列 Bash 命令从 `experiments/aclt-minimal-verifier-baseline` 目录执行，`TMPDIR` 可按本地工作区调整。

```bash
set -eo pipefail
export TMPDIR="$(realpath ../../../../tmp)"
ref=$(mktemp -d "$TMPDIR/tg5-122-imports-XXXXXX")
base=experiments/aclt-minimal-verifier-baseline
git -C ../.. archive 80fb450 tools/check_policy.py tools/verification_profile/{__init__,codec}.py tools/formal_migration/{__init__,s2_transport}.py \
    "$base"/*.py experiments/aclt-rir-stats-probe/{independent,runtime,wasm}.py \
    experiments/aclt-rir-stats-probe/{independent-contract.json,tests/independent-vectors.json} | tar -xf - -C "$ref"
cp measure_record_imports.py "$ref/$base/"
python3 -B tests/test_record_imports.py -v
(cd "$ref/$base" && python3 -B measure_record_imports.py)
python3 -B measure_record_imports.py
python3 -B measure_record_imports.py
(cd "$ref/$base" && python3 -B measure_record_imports.py)
```

在同一终端逐项核对导入记录和查询结果，再单独测量大输出的三个步骤。

```bash
for root in "$ref/$base" "$PWD"
do
    (cd "$root" && python3 -B - <<'PY'
from collections import Counter
import sys
from baseline import RULE
from dualhost import fixture
from recorded_resources import from_trusted_outcome, from_trusted_host_report, record_execution
from runtime import load_candidate
from tools.verification_profile import codec
raw, data, _ = fixture()
cap = dict(gas_limit=9425, output_limit=144, call_depth_limit=1, memory_pages_limit=2)
runner = load_candidate(raw, [data], **cap)
report = dict(status="TASK_OUTCOME", result=runner.run(), host_trace=runner.host.trace)
outcome = record_execution(raw, data, cap).outcome
targets = [dict(cap, gas_limit=g) for g in range(8192, 9426)]
targets.extend(dict(cap, output_limit=n) for n in range(144))
for build, source in ((from_trusted_outcome, outcome), (from_trusted_host_report, report)):
    saved = build(raw, data, cap, source, rule=RULE)
    print(build.__name__, saved.outcome.hex(), saved._calls)
    batch = list(saved.predict_many(raw, data, targets))
    assert len(batch) == len(targets)
    print(build.__name__, Counter(v.status for v in batch), file=sys.stderr)
    for i, v in enumerate(batch):
        print(i, v.status, v.rejection, None if v.outcome is None else v.outcome.hex())
errors = Counter()
for i, call in enumerate(runner.host.trace):
    for change in (dict(gas_used=9426), dict(args=call["args"] + [0])):
        trace = runner.host.trace.copy()
        trace[i] = dict(call, **change)
        try:
            from_trusted_host_report(raw, data, cap, dict(report, host_trace=trace), rule=RULE)
        except codec.CodecError as e:
            errors[str(e)] += 1
            print(i, str(e))
        else:
            raise ValueError("invalid trace accepted")
print(errors, file=sys.stderr)
PY
    ) > "$ref/actual.txt"
    if test "$root" = "$ref/$base"; then
        cp "$ref/actual.txt" "$ref/before.txt"
    else
        cmp "$ref/before.txt" "$ref/actual.txt"
    fi
done

python3 -B - <<'PY'
from dualhost import fixture
from general_vm import artifact_module, program
from measure_cbor_check import measure_peak
from recorded_resources import _check_outcome
from runtime import load_candidate
from tools.verification_profile import codec
_, _, caps = fixture()
raw = program(artifact_module(), [(0x41, 0), (0x41, 131072), (0x10, 3)] * 8)
r = load_candidate(raw, [b""], **caps).run()
output, unpack = measure_peak(bytes.fromhex, r["output_hex"])
value = dict(outcome="OK", gas_used=r["gas_used"], output=output)
wire, encode = measure_peak(codec.encode, value)
result, check = measure_peak(lambda w: _check_outcome(w, caps), wire)
assert result == value
print(len(output), len(wire), unpack, encode, check)
PY
```

## 下一步

可以继续核对两处输出复制。已有规范结果的输出字段只用来检查长度，可尝试借用原字节。宿主报告仍需构造规范结果，可单独测量减少编码中间副本的办法。两处都要保留对实际输出内容、规范编码和原额度的检查。
