# TG-5 单次查询直接使用已检查的额度快照

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [上一轮题目记录](QUESTION-RECORDING-TG5-20261227.md) · [批量查询](BATCH-RESOURCE-QUERIES-TG5-20261227.md)

## 已实现行为

[`record.predict`](../../experiments/aclt-minimal-verifier-baseline/recorded_resources.py) 原先调用 `ask` 构造规范 CBOR 题目，再解码取回四项额度。现在它和 [`ask`](../../experiments/aclt-minimal-verifier-baseline/baseline.py) 共用 `_checked_limits`，直接将通过检查的那份字典交给结果推导。单查省去了生成工件和输入的记录字段、编码题目和解码题目三个步骤。

1. 先检查规则、工件和输入的字节类型及长度。复制调用方的额度字典，检查四个字段名和值的类型及无符号整数范围。
2. 再检查工件的规范 CBOR、Wasm 和输入元数，最后检查额度是否在支持范围内。每次单查独立检查工件。非法题目仍抛出 `QuestionRejected`，宿主故障继续向外传播。
3. 只有通过上述检查，才比较实际工件和输入与记录中的原始字节。材料不同或缺少推导所需的执行信息时返回 `None`。能推导时返回规范 `Outcome` 候选字节，包括任务 trap。查询不执行任务，也不触发验收、交付或计费。

单查适用 `aclt.exp.rir-stats-exact@1` 的普通执行额度。M9 复用已有答案仍可通过 `describe_reuse` 描述零求解预算。两个题目入口继续生成原有记录，`predict_many` 仍在批内共用工件检查。遵循[当前政策](../development-policy.md)，摘要只作记录，未验证摘要绑定、来源真实性或历史记录完整性。
## 实测

[同一脚本](../../experiments/aclt-minimal-verifier-baseline/measure_single_prediction.py)在上轮 `b1fca4d` 和本轮工作树中分进程运行。Linux x86_64、CPython 3.14.4、Unicode 16.0.0。先准备记录和输入，分别观测调用次数、单查分配峰值和 CPU 用时。初测先旧后新，复测先新后旧。每个时间值是九次单查的 `process_time_ns` 中位数，单位为毫秒。每次均核对完整候选字节或 `None`。

| 查询 | 结果 | 初测旧版 → 本轮 ms | 复测旧版 → 本轮 ms | 新增分配峰值旧版 → 本轮 B |
| --- | --- | ---: | ---: | ---: |
| 1 条 `nop`、空输入 | 成功 | 0.879 → 0.706 | 0.968 → 0.710 | 7,710 → 7,710 |
| 32,768 条 `nop`、空输入 | 成功 | 147.619 → 158.599 | 156.213 → 158.971 | 7,583 → 7,583 |
| 大输入，同一对象 | 成功 | 14.103 → 0.756 | 14.704 → 0.785 | 7,550 → 7,550 |
| 大输入，等值副本 | 成功 | 15.272 → 1.189 | 15.296 → 1.269 | 7,550 → 7,550 |
| 大输入，仅末字节不同 | 未知 | 15.001 → 1.097 | 15.010 → 1.192 | 7,550 → 7,550 |
| 五个整数，逐步记录 | gas 耗尽 | 3.873 → 4.029 | 4.576 → 3.556 | 29,204 → 28,929 |
| 五个整数，仅有最终结果 | 未知 | 3.290 → 3.558 | 4.503 → 3.430 | 8,713 → 8,713 |

- 七组中，每次工件检查均为一次。构造题目从一次降到零次，生成记录字段从两次降到零次，解码题目从一次降到零次。检查工件时仍要读取 CBOR，推导 trap 仍需编码结果。计数和计时分开进行。
- 两个空输入工件分别为 287 和 33,059 字节。大输入组沿用 287 字节工件，原始输入为 2,000,000 个 `x`，最后一组不匹配输入将末字节换成 `y`。五组均为 50,000,000 gas、零输出字节、调用深度 1、两页内存。后两组为 835 字节统计工件和 56 字节输入，查询额度降至 9,424 gas，其他额度沿用原值。
- 等值副本和末字节不同的输入仍要比较内容。省去的是为生成记录而额外读取工件和输入的工作。长工件配空输入两轮用时均增加，统计工件两轮变化方向不同。同期有其他回归运行，未设置用时门槛，不能据此推断普遍加速。
- 峰值是回收垃圾后开启 `tracemalloc`、查询返回值仍存活时观测的 Python 新增分配，不含既有记录、预备输入或解释器常驻量。两轮峰值相同。上一轮已消除正文临时拼接，本轮六组峰值不变。

## 实际检查

- [四项专项](../../experiments/aclt-minimal-verifier-baseline/tests/test_single_prediction.py)覆盖成功、trap、材料不匹配、记录不足、拒绝顺序和宿主故障。工件检查中将调用方的 gas 上限从 9,425 改到 9,424，检查额度与推导结果收到同一份独立快照。本次返回成功，下次才返回 gas 耗尽。只给旧成功结果时，下调 1 gas 仍不够确定首个失败与已用额度。
- 从 38 份[现有向量](../../experiments/aclt-rir-stats-probe/tests/independent-vectors.json)中排除依赖测试宿主设置的两份，两版分进程遍历其余 36 份。每份做十次查询，包括原额度与逆序字段、缺字段、布尔值、三种 gas 上限、改变输入、可变输入和未知规则。逐项比较 360 份输出，51 份候选字节、13 份未知、296 份拒绝码均相同。
- 1,378 组统计额度下，逐步记录、宿主报告、仅有最终结果分别可推导 1,378、663、1 组。1,200 组递归查询中，逐步记录可推导 964 组，236 组未知。
- 本轮通过 134 项针对性回归，含单查专项 4 项、题目记录 4 项、编解码与工件入口 18 项、记录推导 18 项、批查与分块缓存 35 项、单件和并发解析 19 项、整题资源 19 项、M9 复用 13 项、探针专项 4 项。另有 Rust 1.93.1 参与的独立 RIR 检查 161 个用例通过。六组[单查与批查对照](../../experiments/aclt-minimal-verifier-baseline/measure_batch.py)结果一致，单查逐次解析，批查每批解析一次。

## 复跑

从仓库根目录按 [CBOR 检查报告](STREAMING-CBOR-CHECK-TG5-20261227.md#复跑)的第一段命令运行到两组探针专项结束。另在 `experiments/aclt-minimal-verifier-baseline` 目录执行下列 Bash 命令。按本机工作区设置 `TMPDIR`，其他环境可调整目录。旧版源码只读导出到临时目录。

```bash
set -eo pipefail
export TMPDIR="$(realpath ../../../../tmp)"
ref=$(mktemp -d "$TMPDIR/tg5-122-single-XXXXXX")
base=experiments/aclt-minimal-verifier-baseline
git -C ../.. archive b1fca4d tools/check_policy.py tools/verification_profile/{__init__,codec}.py tools/formal_migration/{__init__,s2_transport}.py \
    "$base"/*.py experiments/aclt-rir-stats-probe/{independent,runtime,wasm}.py \
    experiments/aclt-rir-stats-probe/{independent-contract.json,tests/independent-vectors.json} | tar -xf - -C "$ref"
cp measure_single_prediction.py "$ref/$base/"
python3 -B tests/test_question_recording.py -v
python3 -B tests/test_single_prediction.py -v
python3 -B measure_batch.py
(cd "$ref/$base" && python3 -B measure_single_prediction.py)
python3 -B measure_single_prediction.py
python3 -B measure_single_prediction.py
(cd "$ref/$base" && python3 -B measure_single_prediction.py)
```

在同一终端逐项核对两版输出。只写向量名、查询序号和候选结果或状态。

```bash
for root in "$ref/$base" "$PWD"
do
    (cd "$root" && python3 -B - <<'PY'
from collections import Counter
import json, sys
from pathlib import Path
import baseline as b
from recorded_resources import record_execution
assert Path(b.__file__).resolve().parent == Path.cwd()
rows = json.loads((b.PROBE / "tests/independent-vectors.json").read_text())["vectors"]
def args(row):
    return (bytes.fromhex(row["artifact_hex"]), bytes.fromhex(row["input_hex"]),
            {k: row["limits"][k] for k in b.LIMITS})
saved = record_execution(*args(next(row for row in rows if row["id"] == "stats")))
counts = Counter()
for row in rows:
    status = row["expected"]["status"]
    if status == "HOST_FAULT":
        continue
    a, d, cap = args(row)
    record = record_execution(a, d, cap) if status == "TASK_OUTCOME" else saved
    targets = [cap, dict(reversed(cap.items())), {}, dict(cap, gas_limit=False),
               dict(cap, gas_limit=0), dict(cap, gas_limit=8192), dict(cap, gas_limit=50000000)]
    for i, (data, limits, rule) in enumerate([(d, t, b.RULE) for t in targets] +
            [(d + b"x", cap, b.RULE), (bytearray(d), {}, b.RULE), (d, {}, "other")]):
        try:
            value = record.predict(a, data, limits, rule=rule)
            result = "UNKNOWN" if value is None else value.hex()
            counts["UNKNOWN" if value is None else "CANDIDATE"] += 1
        except b.QuestionRejected as exc:
            result = str(exc)
            counts[result] += 1
        print(row["id"], i, result)
print(sum(counts.values()), counts, file=sys.stderr)
PY
    ) > "$ref/actual.txt"
    if test "$root" = "$ref/$base"; then
        cp "$ref/actual.txt" "$ref/before.txt"
    else
        cmp "$ref/before.txt" "$ref/actual.txt"
    fi
done
```

## 下一步

导入已有 `Outcome` 和宿主报告时，`from_trusted_outcome`、`from_trusted_host_report` 还会生成题目，再由 `_record` 取回额度。可单独核对这两个入口是否也能共用额度快照，保留对原结果、宿主调用和适用条件的检查。实际求解仍需生成题目。
