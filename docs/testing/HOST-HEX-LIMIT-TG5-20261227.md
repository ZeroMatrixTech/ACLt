# TG-5 带空白的宿主报告超限时的内存使用

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [上一轮分段还原](HOST-HEX-TG5-20261227.md)

## 实现与适用条件

上一版 `9027ce4` 能在连续十六进制输出超限时跳过正文缓存。加入一个前导空格后，同样的 4,800,000 字节输出、4,799,999 字节额度会让程序先存下几乎全部正文，再拒绝报告。

[本轮导入入口](../../experiments/aclt-minimal-verifier-baseline/recorded_resources.py)仍接收完整的成功报告和已检查的原额度。只调整 `output_hex` 的缓存时机。

1. 先按每两字符最多还原一个字节估计上限。上限在额度内时直接写入，连续文本和仅多一个空格的合规报告都可走这条路径。
2. 可能超限时，预检与写入共用同一个分段解码器。每段按字节对齐，累计解出的字节数后释放本段。若已解出的字节数加上剩余文本最多能还原的字节数已在额度内，就结束预检，从原文开头写入结果。预检读过的前缀会再解码一次。
3. 实际超限时，预检解到末尾，不向结果缓冲区写入任何正文。即使中途已经超过额度，也要检查余下字符。报错顺序仍为十六进制格式、原 gas、原输出额度、宿主调用记录。导入被拒绝不产生任务 trap。
4. 保留 `bytes.fromhex` 原有的六种 ASCII 空白、大小写和字节内禁止插入空白的规则。公开接口、规范结果、调用记录与可推导范围不变。调用方仍须掌握原执行与报告的对应关系。[当前政策](../development-policy.md)下摘要只作记录，未验证摘要绑定、来源真实性或历史记录完整性。

## 实测

Linux x86_64、CPython 3.14.4、Unicode 16.0.0。[测量脚本](../../experiments/aclt-minimal-verifier-baseline/measure_record_imports.py)分进程运行，顺序为旧版、本轮、本轮、旧版。每个 CPU 时间是九次导入的中位数，计时与 `tracemalloc` 分开。新增分配峰值包含成功返回时的规范结果，排除已有工件、报告与十六进制文本。同期有其他回归运行，未设置用时或峰值门槛。

### 输出规模和空白位置

同一类写零工件，每次最多写两页。把输出额度设为比实际输出少一字节。两种写法都得到 `invalid output`。尾部按空格、制表、换行、回车、垂直制表、换页的顺序重复 200,000 次。

| 输出 B | 一个前导空格，峰值 B 旧版 → 本轮 | 尾部 120 万个空白，峰值 B 旧版 → 本轮 |
| ---: | ---: | ---: |
| 131,072 | 234,491 → 102,883 | 234,363 → 102,754 |
| 1,048,576 | 1,241,985 → 102,755 | 1,241,985 → 102,754 |
| 4,800,000 | 5,186,529 → 102,883 | 5,186,529 → 102,882 |

### 480 万字节输出的导入

下表均用 37 次写出。合规组额度为 4,800,000 字节，超限组少一字节。密集空格沿用[上轮样例](HOST-HEX-TG5-20261227.md#实测)，共 14,367,232 个字符。混合组在每个字节后循环插入上述六种空白，共 14,400,000 个字符。坏尾将最后一个十六进制字符改成 `z`，两版均优先报告 `invalid output hex`。

| 输入 | 初测 CPU ms 旧版 → 本轮 | 复测 CPU ms 旧版 → 本轮 | 新增峰值 B 旧版 → 本轮 |
| --- | ---: | ---: | ---: |
| 合规，连续 | 32.814 → 26.879 | 35.122 → 26.976 | 5,186,497 → 5,153,744 |
| 合规，一个前导空格 | 27.087 → 26.073 | 28.766 → 29.446 | 5,186,497 → 5,153,744 |
| 合规，开头三个空白 | 27.969 → 26.709 | 28.135 → 29.641 | 5,186,496 → 5,153,743 |
| 合规，密集空格 | 39.355 → 76.630 | 39.155 → 76.618 | 4,979,004 → 4,957,174 |
| 合规，六种混合 | 38.767 → 66.156 | 37.075 → 71.293 | 4,966,717 → 4,944,887 |
| 超限，连续 | 34.677 → 24.804 | 33.418 → 23.690 | 136,076 → 102,850 |
| 超限，一个前导空格 | 28.959 → 24.197 | 27.525 → 25.385 | 5,186,529 → 102,883 |
| 超限，密集空格 | 37.419 → 34.643 | 39.686 → 37.815 | 4,979,036 → 102,883 |
| 超限，六种混合 | 35.482 → 33.154 | 35.098 → 36.213 | 4,966,749 → 102,883 |
| 额度少一字节，密集空格且坏尾 | 36.337 → 37.192 | 37.802 → 38.024 | 4,979,036 → 102,883 |
| 额度少一字节，连续且坏尾 | 31.542 → 25.448 | 31.708 → 26.590 | 136,108 → 102,882 |
| 额度足够，连续且坏尾 | 28.218 → 27.700 | 28.129 → 27.611 | 5,186,529 → 5,153,776 |

各组的两轮峰值相同。超限的三种带空白文本都只需逐段检查一次。合规的密集空格和混合组在接近末尾时才能确定装得下，预检和写入会解码几乎全部文本两次。若额度足够且到末尾才发现格式错误，之前仍可能已缓存大部分正文。以上结果仅描述这些输入的增量分配，不代表总进程内存上限。小样本中五元素统计的新增峰值由 9,877 增至 9,949 字节。

曾试过逐段分别统计六种空白，再解码检查格式。该试验中，混合空白的超限组 CPU 中位数为 103.108 ms，合规密集空格组为 55.221 ms。最终选择让预检直接分段解码，优先保留超限报告只解码一次的行为。

## 实际检查

- [九项十六进制专项](../../experiments/aclt-minimal-verifier-baseline/tests/test_host_hex.py)中，新增用例用禁止写入的结果缓冲区检查 10 种带空白的超限报告。修改前 10 种均写入了部分正文，修改后均未写入，额度足够时结果与原执行逐字节相同。另查格式、gas、输出与调用记录同时有误时的顺序。
- 检查短文本的分段位置与上限。对于 131,072 字节真实读写报告，额度刚好足够时，连续文本无需预检，开头加空格、制表和换行只预检首段。跳过的后缀若含坏字符，正式写入时仍被拒绝。
- 144 字节五元素输出有 289 个十六进制文本切点。以十种插入方式和两档额度对照，两版与整串 `bytes.fromhex` 加额度检查逐项一致。共 5,780 份，1,304 份通过且规范结果字节一致，1,304 份输出超限，3,172 份格式错误。
- [原有的 2,756 个额度查询和 64 份异常调用报告](RECORD-IMPORTS-TG5-20261227.md#实际检查)也与上一版逐项一致。本轮另跑的 153 项针对性回归全部通过，另有 Rust 1.93.1 参与的独立 RIR 检查 161 个用例通过。

## 复跑

按[流式 CBOR 检查](STREAMING-CBOR-CHECK-TG5-20261227.md#复跑)第一段运行至两组探针专项结束。进入 `experiments/aclt-minimal-verifier-baseline` 后用下列 Bash 命令运行其余专项和对照，`TMPDIR` 可按本地工作区调整。两版各生成两份 JSON，`cases.output_limit.host` 对应连续文本，`hex_cases` 给出其余样例。

```bash
set -eo pipefail
export TMPDIR="$(realpath ../../../../tmp)"
ref=$(mktemp -d "$TMPDIR/tg5-122-space-XXXXXX")
echo "$ref"
base=experiments/aclt-minimal-verifier-baseline
git -C ../.. archive 9027ce4 tools/check_policy.py tools/verification_profile/{__init__,codec}.py tools/formal_migration/{__init__,s2_transport}.py \
    "$base"/*.py experiments/aclt-rir-stats-probe/{independent,runtime,wasm}.py \
    experiments/aclt-rir-stats-probe/{independent-contract.json,tests/independent-vectors.json} | tar -xf - -C "$ref"
for test in question_recording single_prediction record_imports host_hex
do
    python3 -B "tests/test_$test.py" -v
done
cp measure_record_imports.py "$ref/$base/"
for run in old1 current1 current2 old2
do
    case "$run" in
        old*) root="$ref/$base" ;;
        current*) root="$PWD" ;;
    esac
    (cd "$root" && python3 -B measure_record_imports.py) > "$ref/$run.json"
    printf "%s " "$run"
    python3 -B -c 'import json,sys; print(json.load(open(sys.argv[1]))["hex_cases"]["reject_peak_bytes"])' "$ref/$run.json"
done
```

保持上面的 `ref` 和 `base`，先测三个规模的超限峰值，依次输出旧版、本轮的输出长度、字符数与峰值字节数。

```bash
for root in "$ref/$base" "$PWD"
do
    (cd "$root" && python3 -B - <<'PY'
from baseline import RULE
from dualhost import fixture
from measure_cbor_check import measure_peak
from measure_record_imports import write_artifact
from recorded_resources import from_trusted_host_report
from runtime import load_candidate
from tools.verification_profile import codec
_, _, limits = fixture()
for n in (131072, 1048576, 4800000):
    raw = write_artifact(n)
    runner = load_candidate(raw, [b""], **limits)
    result = runner.run()
    text = result["output_hex"]
    assert len(text) == 2 * n
    tight = dict(limits, output_limit=n - 1)
    def read(report):
        try:
            from_trusted_host_report(raw, b"", tight, report, rule=RULE)
        except codec.CodecError as error:
            return str(error)
        raise ValueError("unexpected import")
    for value in (" " + text, text + " \t\n\r\v\f" * 200000):
        report = dict(status="TASK_OUTCOME", result=dict(result, output_hex=value),
                      host_trace=runner.host.trace)
        reason, peak = measure_peak(read, report)
        assert reason == "invalid output"
        print(n, len(value), peak)
PY
    )
done
```

再对照首段边界与整串解码。原有查询和异常调用报告沿用[导入对照](RECORD-IMPORTS-TG5-20261227.md#复跑)第二段中的 `for root` 循环。

```bash
for root in "$ref/$base" "$PWD"
do
    (cd "$root" && python3 -B - <<'PY'
from collections import Counter
import sys
from baseline import RULE
from dualhost import fixture
from recorded_resources import from_trusted_host_report
from runtime import load_candidate
from tools.verification_profile import codec
raw, data, limits = fixture()
runner = load_candidate(raw, [data], **limits)
result = runner.run()
text = result["output_hex"].upper()
n = len(bytes.fromhex(text))
counts = Counter()
for i in range(len(text) + 1):
    for j, gap in enumerate(("", " ", "\t", "\n", "\r", "\v", "\f", " \t\n\r\v\f", "!", "\xa0")):
        changed = " " * (65536 - i) + text[:i] + gap + text[i:]
        report = dict(status="TASK_OUTCOME", result=dict(result, output_hex=changed),
                      host_trace=runner.host.trace)
        for cap in (n - 1, n):
            try:
                output = bytes.fromhex(changed)
            except ValueError:
                expected = "invalid output hex"
            else:
                expected = "invalid output" if len(output) > cap else codec.encode(
                    dict(outcome="OK", output=output, gas_used=result["gas_used"]))
            try:
                saved = from_trusted_host_report(raw, data, dict(limits, output_limit=cap), report, rule=RULE)
                actual = saved.outcome
            except codec.CodecError as error:
                actual = str(error)
            if actual != expected:
                raise ValueError((i, j, cap, actual, expected))
            counts[actual if isinstance(actual, str) else "OK"] += 1
            print(i, j, cap, actual)
print(counts, file=sys.stderr)
PY
    ) > "$ref/cuts.txt"
    if test "$root" = "$ref/$base"; then
        cp "$ref/cuts.txt" "$ref/previous.txt"
    else
        cmp "$ref/previous.txt" "$ref/cuts.txt"
    fi
done
```

## 下一步

可继续测量接近输出额度且空白密集的合规报告，检查如何减少重复解码，并保留超限与坏尾对照。
