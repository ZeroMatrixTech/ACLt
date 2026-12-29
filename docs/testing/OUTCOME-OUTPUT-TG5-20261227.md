# TG-5 借用已有结果的输出，减少宿主报告的编码副本

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [上一轮记录导入](RECORD-IMPORTS-TG5-20261227.md) · [CBOR 逐段检查](STREAMING-CBOR-CHECK-TG5-20261227.md)

## 已实现行为

[记录入口](../../experiments/aclt-minimal-verifier-baseline/recorded_resources.py)沿用 `aclt.exp.rir-stats-exact@1`。以原工件、输入、原额度和对应结果均已知为前提。

- 已有规范结果必须是不可变的 `bytes`。检查时用 [`decode_checked`](../../tools/verification_profile/codec.py) 逐段核对规范 CBOR，顶层 `output` 为字节串时，取得原字节上的只读视图。成功结果用视图长度核对原上限。暂存的视图随检查结束释放，记录只保留原结果及推导所需信息。普通求解的 `record_execution` 也共用这一步。
- 成功宿主报告继续按 `bytes.fromhex` 还原输出，再检查 gas 的整数类型。按规范键序 `output`、`outcome`、`gas_used` 交给现有的 CBOR 分段编码逻辑。它核对键序，把长度头与正文分别放入片段列表，最后一次拼合。保留原始输出长度，随后核对结果上限、每次调用及累计写出长度。还原时的正文副本无需保留到逐条检查调用时。
- 两种入口仍返回带完整 `Outcome` 字节的记录。普通 `codec.encode` 和 `codec.decode`、题目准入和交付条件均未改变。调用方仍须独立掌握实际执行与结果的对应关系。[当前政策](../development-policy.md)下摘要只作记录，本轮未验证摘要绑定、来源真实性或历史记录完整性。

## 实测

在 Linux x86_64、CPython 3.14.4、Unicode 16.0.0 上用[同一脚本](../../experiments/aclt-minimal-verifier-baseline/measure_record_imports.py)分进程测量上一提交 `a85fa3c` 和本轮代码。初测先旧后新，复测先新后旧。表中时间是每轮九次单独导入的 CPU 时间中位数，单位为毫秒。调用计数和峰值另测，两轮峰值相同。

| 样本 | 导入材料 | 初测旧版 → 本轮 ms | 复测旧版 → 本轮 ms | 峰值旧版 → 本轮 B |
| --- | --- | ---: | ---: | ---: |
| 空输入 | 最终结果 | 0.884 → 0.850 | 0.702 → 0.890 | 7,710 → 7,710 |
| 空输入 | 宿主报告 | 0.865 → 0.849 | 0.915 → 0.991 | 7,582 → 7,582 |
| 200 万字节输入 | 最终结果 | 0.788 → 0.749 | 0.867 → 0.947 | 7,550 → 7,550 |
| 200 万字节输入 | 宿主报告 | 0.894 → 0.838 | 0.903 → 0.962 | 7,550 → 7,550 |
| 五个整数 | 最终结果 | 3.525 → 3.351 | 3.811 → 3.791 | 8,713 → 8,713 |
| 五个整数 | 宿主报告 | 4.137 → 4.352 | 3.880 → 4.080 | 10,054 → 9,877 |
| 1 MiB 输出 | 最终结果 | 1.611 → 1.370 | 1.368 → 1.333 | 1,053,884 → 7,766 |
| 1 MiB 输出 | 宿主报告 | 6.712 → 5.965 | 7.007 → 5.937 | 4,199,506 → 2,101,842 |
| 480 万字节输出 | 最终结果 | 3.389 → 2.915 | 3.258 → 3.177 | 4,805,436 → 7,895 |
| 480 万字节输出 | 宿主报告 | 26.176 → 23.199 | 25.859 → 22.774 | 19,205,330 → 9,604,818 |

前三组沿用[上轮样例](RECORD-IMPORTS-TG5-20261227.md#实测)，输出分别为 0、0 和 144 字节。两个大输出工件分别为 360 和 594 字节，使用空输入、8 次和 37 次写出，每次最多写两页内存。五组均为 50,000,000 gas、4,800,000 输出字节、深度 8 和两页内存。每次导入都检查工件和结果，宿主报告还会逐项核对调用。同期有其他回归运行。统计样例导入宿主报告两轮用时均增加，不能据此推断普遍加速。

`tracemalloc` 在预备好输入和记录、回收垃圾后启动，读取峰值时导入结果仍存活。数字表示单次导入新增的 Python 分配，不含已有的规范结果、报告中的十六进制文本或解释器常驻量。已有结果仍需保存完整字节。宿主报告拼合时，已还原的正文与最终 CBOR 会同时存活。

## 实际检查

- [导入专项](../../experiments/aclt-minimal-verifier-baseline/tests/test_record_imports.py)将 0、1、23、24、255、256、65,535、65,536、65,537 字节与四个 gas 值组合。36 份结果与通用编码器逐字节一致。另核对视图的只读属性、所属原始对象和释放情况，检查非最短编码、类型错误、无效十六进制、额度超限及调用记录错误的处理顺序。
- [独立求值对照](../../experiments/aclt-minimal-verifier-baseline/tests/test_recorded_resources.py)对两个大输出工件分别给出恰好够用和少一个字节的输出额度，深度 1。Python 与 Rust 1.93.1 的完整结果字节一致。导入后把额度收紧一个字节，宿主报告能推导出同一输出超限结果，只有最终结果时保留未知。
- 两版分别检查 12 份[现有结果](../../experiments/aclt-rir-stats-probe/tests/independent-vectors.json)的原文、所有严格前缀、逐位置翻转最低位及追加一个零字节的变体。1,300 个样本中，227 个通过格式和原额度检查，1,073 个拒绝。两版解析出的字段或拒绝原因逐项一致。改变输出正文仍可能满足格式和长度要求，这项检查无法据此确认实际执行结果。
- 两种记录的 2,756 个历史查询和 64 份异常调用报告继续与上一版逐项一致。共通过 144 项针对性回归，含上轮的 139 项与本轮新增的 5 项。另有独立 RIR 检查 161 个用例通过。

## 复跑

从仓库根目录按 [CBOR 检查报告](STREAMING-CBOR-CHECK-TG5-20261227.md#复跑)的第一段命令运行到两组探针专项结束。继续在 `experiments/aclt-minimal-verifier-baseline` 目录执行下列 Bash 命令。可按本地工作区调整 `TMPDIR`。

```bash
set -eo pipefail
export TMPDIR="$(realpath ../../../../tmp)"
ref=$(mktemp -d "$TMPDIR/tg5-122-output-XXXXXX")
base=experiments/aclt-minimal-verifier-baseline
git -C ../.. archive a85fa3c tools/check_policy.py tools/verification_profile/{__init__,codec}.py tools/formal_migration/{__init__,s2_transport}.py \
    "$base"/*.py experiments/aclt-rir-stats-probe/{independent,runtime,wasm}.py \
    experiments/aclt-rir-stats-probe/{independent-contract.json,tests/independent-vectors.json} | tar -xf - -C "$ref"
cp measure_record_imports.py "$ref/$base/"
python3 -B tests/test_question_recording.py -v
python3 -B tests/test_single_prediction.py -v
python3 -B tests/test_record_imports.py -v
(cd "$ref/$base" && python3 -B measure_record_imports.py)
python3 -B measure_record_imports.py
python3 -B measure_record_imports.py
(cd "$ref/$base" && python3 -B measure_record_imports.py)
```

在同一终端对照结果检查。查询与异常报告对照沿用[上轮复跑](RECORD-IMPORTS-TG5-20261227.md#复跑)中第二段的 `for root` 循环，使用上面导出的 `ref`。

```bash
for root in "$ref/$base" "$PWD"
do
    (cd "$root" && python3 -B - <<'PY'
from collections import Counter
import json, sys
from baseline import PROBE
from recorded_resources import _check_outcome
from tools.verification_profile import codec
def cases(raw):
    yield raw
    yield raw + b"\x00"
    for i, b in enumerate(raw):
        yield raw[:i]
        yield raw[:i] + bytes([b ^ 1]) + raw[i + 1:]
counts = Counter()
for row in json.loads((PROBE / "tests/independent-vectors.json").read_bytes())["vectors"]:
    if row["expected"]["status"] != "TASK_OUTCOME":
        continue
    for i, raw in enumerate(cases(bytes.fromhex(row["expected"]["canonical_outcome_hex"]))):
        try:
            value = _check_outcome(raw, row["limits"])
            print(row["id"], i, value["outcome"], value["gas_used"],
                  value.get("abort_code"), value.get("output", b"").hex())
            counts["checked"] += 1
        except codec.CodecError as error:
            print(row["id"], i, str(error))
            counts["rejected"] += 1
print(counts, file=sys.stderr)
PY
    ) > "$ref/results.txt"
    if test "$root" = "$ref/$base"; then
        cp "$ref/results.txt" "$ref/old.txt"
    else
        cmp "$ref/old.txt" "$ref/results.txt"
    fi
done
```

## 下一步

剩余的大块临时分配来自宿主报告的十六进制还原。可单独对照分段还原和现有 `bytes.fromhex`，先核对大小写、字节之间的空白、跨段位置和错误优先级，再评估峰值与耗时。
