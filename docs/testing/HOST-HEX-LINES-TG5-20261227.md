# TG-5 按行排版的十六进制宿主报告

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [上一轮空白分隔对照](HOST-HEX-SEPARATORS-TG5-20261227.md)

## 已实现行为和适用条件

[宿主报告导入](../../experiments/aclt-minimal-verifier-baseline/recorded_resources.py)仍接收完整报告。上一轮在每行 16 字节、行内空格、行末 CRLF 的样例中先解码计数，再解码写入。本轮能先从原文确认空白数，跳过第一次解码。行宽、行尾和分隔符都没有成为新的输入要求。

- 仅凭原文长度已知能装下时直接解码。否则在 ASCII 文本中查找 LF 或 CR。若前两个同类换行字符提示行宽相同，先按首行推测完整行的长度，另数实际尾段的空白。推测会超限时直接走原有的分段预检。推测只决定是否值得继续数空白，不能据此接受或拒绝。
- 含换行的文本仍按 65,536 个字符分段。段内除 CR 和 LF 外至多有一种允许的空白时，分别核对各类空白。对等距的 CR 或 LF，逐个核对预期位置上的字符。位置不齐时在段内计数。只扣掉确实核对过的空白，未计入的额外空白最多影响能否省去预检。CRLF 跨段时，两个字符各算一次。其他混排沿用原有的间距检查。
- 剩余字符数已足以确认输出放得下时，按原有方式先查末段，保留末段供稍后写入。仍用 `bytes.fromhex` 读取原始分段，按原顺序生成规范 CBOR。无法确认时回到分段预检，实际超限时检查到末尾，不缓存输出正文。
- 公开接口和记录推导范围保持原样。错误仍按十六进制格式、gas、输出额度、宿主调用记录的顺序处理。依[当前政策](../development-policy.md)，摘要只作记录。本次未验证摘要绑定、来源真实性或历史记录完整性。

## 实测

对照版本为 `d07cb1f`。Linux x86_64、CPython 3.14.4、Unicode 16.0.0。[测量脚本](../../experiments/aclt-minimal-verifier-baseline/measure_record_imports.py)按旧版、本轮、本轮、旧版的顺序分别启动进程，每个 CPU 时间取九次导入的中位数。解码量和 `tracemalloc` 峰值另测，两轮分别一致。新增峰值不含预先准备的工件和完整报告，包含成功返回的规范结果。同期另有回归运行，计时只描述这些本地输入。

### 额度恰好够用

输出均为 4,800,000 个零字节，分 37 次写出。每次导入都核对规范结果与调用数。解码量只计交给 `bytes.fromhex` 的字符数，查找和核对空白仍会读取原文。

| 样例 | 解码字符数 旧版 → 本轮 | 初测 CPU ms 旧版 → 本轮 | 复测 CPU ms 旧版 → 本轮 | 新增峰值 B 旧版 → 本轮 |
| --- | ---: | ---: | ---: | ---: |
| 每行 16 字节 | 29,400,000 → 14,700,000 | 78.831 → 63.549 | 72.589 → 58.816 | 5,469,526 → 5,469,558 |
| 每行 7 字节，末行较短 | 30,171,426 → 15,085,713 | 80.351 → 73.694 | 76.881 → 66.282 | 5,332,358 → 5,332,390 |
| 交替行宽和行尾 | 29,200,000 → 14,600,000 | 72.782 → 92.046 | 76.143 → 83.748 | 5,419,195 → 5,419,195 |
| 连续十六进制 | 9,600,000 → 9,600,000 | 27.087 → 27.512 | 27.538 → 27.876 | 5,153,928 → 5,153,928 |
| 密集空格 | 14,367,232 → 14,367,232 | 56.515 → 56.701 | 54.568 → 59.992 | 4,979,236 → 4,979,236 |
| 六种空白等距混用 | 14,400,000 → 14,400,000 | 61.382 → 60.997 | 59.362 → 64.891 | 4,967,141 → 4,967,141 |

16 字节行用空格分隔、CRLF 结尾。7 字节行用制表符分隔、CRLF 换行，末行只剩 2 字节且无换行。交替组依次循环 12、20、16 字节行，行内用空格，行末依次为 CRLF、LF、CRLF。其余三组沿用[上轮样例](HOST-HEX-SEPARATORS-TG5-20261227.md#额度足够时)。

三种按行排版的解码量都减半。前两组两次均节省了 CPU 时间，新增峰值各多 32 字节。交替组在多个块中需要分别数空格、CR 和 LF，两次总耗时均增加。

### 超限和格式错误

收紧额度时只减一字节。坏尾样例把最后一个十六进制字符改为 `z`，保留末尾 CRLF。两档额度都得到 `invalid output hex`，格式正确而超限的样例得到 `invalid output`。

| 样例 | 初测 CPU ms 旧版 → 本轮 | 复测 CPU ms 旧版 → 本轮 | 新增峰值 B 旧版 → 本轮 |
| --- | ---: | ---: | ---: |
| 超限，每行 16 字节 | 34.699 → 39.384 | 36.426 → 37.509 | 102,883 → 102,883 |
| 超限，末行较短 | 34.112 → 41.924 | 36.881 → 39.842 | 102,883 → 102,883 |
| 超限，交替行宽和行尾 | 35.961 → 80.459 | 37.604 → 82.978 | 102,883 → 102,883 |
| 额度少一字节，16 字节行坏尾 | 34.690 → 36.410 | 36.104 → 37.055 | 102,883 → 102,883 |
| 额度足够，16 字节行坏尾 | 34.299 → 24.984 | 34.658 → 23.179 | 102,883 → 103,819 |
| 超限，连续十六进制 | 28.897 → 35.819 | 30.439 → 30.616 | 102,850 → 102,850 |
| 超限，密集空格 | 34.961 → 40.358 | 35.753 → 40.643 | 102,883 → 102,883 |
| 超限，六种空白等距混用 | 33.309 → 33.423 | 33.642 → 34.535 | 102,883 → 102,883 |

三种按行排版的超限样例新增峰值都保持在 102,883 字节。交替组无法从前两行推测超限，先核对空白，随后仍需分段解码至末尾，耗时超过旧版两倍。无换行的超限样例也多了查找换行符的开销。

另对照[三个输出规模](HOST-HEX-LIMIT-TG5-20261227.md#输出规模和空白位置)，在开头加一个空格或末尾加 120 万个空白。131,072、1,048,576 和 4,800,000 字节输出超限一字节时，六组新增峰值均与旧版相同，介于 102,787 和 102,978 字节之间。这些数值不代表进程总内存上限。

## 检查结果

- [十六进制专项 17 项](../../experiments/aclt-minimal-verifier-baseline/tests/test_host_hex.py)包括 CRLF 跨段、短末行、首行不能代表后文、末尾出错与无效 gas 并存。将中间一处 CRLF 换成 `ff` 时，文本总长与首尾均未变化，实际多一个输出字节。按原额度拒绝，未写入正文。
- 固定种子 122 生成 4,099 字节，交叉组合 7 种行宽、3 种行内分隔、4 种行尾、末行是否换行、3 种段长。504 组中只解码一次的从 252 组增加到 504 组，默认段长下从 84 组增加到 168 组。累计解码字符数从 8,983,619 降至 5,917,251。每组均对照整串解码、规范结果和收紧一字节时的超限长度。
- 中间版本有 15 组仍重复解码。它用首行同长度的前缀估计短末行，在行内无空格且末行带 CRLF 时高估了数字个数。本轮改查实际尾段。这些有限输入的结果不保证所有混排都只解码一次。
- [短分隔与非周期样例](HOST-HEX-SEPARATORS-TG5-20261227.md#复跑)复跑得到 3,456 组成功、3,456 组超限，另有 35 份非周期结果及其收紧额度对照通过。
- 5,780 份切点和额度报告中，1,304 份通过、1,304 份超限、3,172 份格式错误，规范结果或拒绝原因与旧版及整串解码一致。另对照 2,756 个额度查询和 64 份异常调用报告，均与旧版一致。
- 含十六进制专项的 161 项针对性回归通过。另有 Rust 1.93.1 参与的独立 RIR 检查 161 个用例通过，范围限于受限 stats-core。

## 复跑

从仓库根目录按[流式 CBOR 检查](STREAMING-CBOR-CHECK-TG5-20261227.md#复跑)第一段运行至两组探针专项结束。以下 Bash 命令从 `experiments/aclt-minimal-verifier-baseline` 运行，按本机工作区调整 `TMPDIR`。四份 JSON 中，`cases.output_limit.host` 对应连续文本，`hex_cases` 给出其他排版与拒绝样例，`work.hex_chars_decoded` 记录解码字符数。

```bash
set -eo pipefail
export TMPDIR="$(realpath ../../../../tmp)"
ref=$(mktemp -d "$TMPDIR/tg5-122-row-XXXXXX")
echo "$ref"
base=experiments/aclt-minimal-verifier-baseline
git -C ../.. archive d07cb1f tools/check_policy.py tools/verification_profile/{__init__,codec}.py tools/formal_migration/{__init__,s2_transport}.py \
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

在同一终端依次对照旧版与当前代码。输出中 `once` 统计全部段长下只解码一次的组数，`usual` 只统计默认段长。

```bash
for root in "$ref/$base" "$PWD"
do
    (cd "$root" && python3 -B - <<'PY'
from collections import Counter
from itertools import product
from random import Random
from unittest.mock import patch
import recorded_resources as r
from tools.verification_profile import codec
data = Random(122).randbytes(4099)
expected = codec.encode(dict(outcome="OK", gas_used=8192, output=data))
limit = dict(gas_limit=8192, output_limit=len(data))
checked = Counter()
decode = r._hex_chunk
def observe(text, start, *args):
    global consumed
    end, block = decode(text, start, *args)
    consumed += end - start
    return end, block
for width, sep, eols, final in product((1, 2, 5, 7, 16, 31, 64), ("", " ", "\t"),
                                     (("\n",), ("\r",), ("\r\n",), ("\r\n", "\n")), (False, True)):
    parts = []
    for i in range(0, len(data), width):
        row = data[i:i+width]
        parts.append(row.hex(sep) if sep else row.hex())
        if final or i+width < len(data):
            parts.append(eols[(i//width) % len(eols)])
    text = "".join(parts)
    assert bytes.fromhex(text) == data
    for block in (37, 127, 65536):
        with patch.object(r, "_HEX_CHARS", block):
            consumed = 0
            value = dict(outcome="OK", gas_used=8192, output_hex=text)
            with patch.object(r, "_hex_chunk", observe):
                assert r._reported_outcome(value, limit) == (expected, len(data))
            assert r._hex_size_bound(text, len(data) - 1) == len(data)
            checked["total"] += 1
            checked["once"] += consumed == len(text)
            checked["decoded"] += consumed
            checked["source"] += len(text)
            if block == 65536:
                checked["usual"] += consumed == len(text)
print(checked)
PY
    )
done
```

沿用上述 `ref` 和 `base`，依次运行[超限复跑](HOST-HEX-LIMIT-TG5-20261227.md#复跑)后两段、[记录导入对照](RECORD-IMPORTS-TG5-20261227.md#复跑)第二段中的 `for root` 循环，以及[空白分隔对照](HOST-HEX-SEPARATORS-TG5-20261227.md#复跑)后两段。

## 下一步

优先减少交替行宽超限时的额外扫描。继续分别统计实际解码量、总 CPU 时间和新增峰值，并保留行中途变化与错误优先级的对照。
