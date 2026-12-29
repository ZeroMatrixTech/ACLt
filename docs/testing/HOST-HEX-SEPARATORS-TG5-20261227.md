# TG-5 空白密集的宿主报告减少重复解码

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [上一轮超限时的内存使用](HOST-HEX-LIMIT-TG5-20261227.md)

## 行为和适用条件

[宿主报告导入](../../experiments/aclt-minimal-verifier-baseline/recorded_resources.py)仍接收完整报告，按已检查的原额度决定如何读 `output_hex`。以 `0f17bba` 为对照，上一轮在空白密集、实际大小恰好等于额度时，可能先还原全部正文计数，再从头还原一遍写入规范 CBOR 结果。

- 仅按字符数已能确认容得下时，仍直接解码。否则先在 ASCII 文本中逐段找分隔符。一段中只有一种空白时直接计数。混用时取最先两个空白的位置间隔，逐一确认这个间隔上的字符均属于允许的六种 ASCII 空白。段间不要求排列相同。
- 只有确实出现的空白才能从字符总数中扣除。剩余字符每两位至多产生一个字节。这一上界已在额度内时，跳过原来的试解码计数。即使发现等距空白，也必须用原始文本完成格式检查。
- 如果继续按当前间距检查也不足以确认能装下，或遇到无法确认的排布，就回到原分段预检。实际超限时检查到末尾，不缓存正文。间距推测不能拒绝输入。
- 原始字符数提示可能超限、检查后允许写入时，先解码最后一段并保留这一段。切点按右侧到第一个空白或结尾的字符数对齐，避免拆开字节。按原顺序写完前缀后复用末段。这样末段出错时能在写入前发现，前缀中的错误仍可能在写入过程中才被发现。
- 继续按十六进制格式、gas、输出额度、宿主调用记录的顺序报告错误。多处格式同时有误时，底层 `ValueError` 所指的段内位置可能变化，外层仍为 `CodecError("invalid output hex")`。公开调用方式、规范结果、记录推导范围和未知状态保持原样。[当前政策](../development-policy.md)下摘要只作记录，未验证摘要绑定、来源真实性或历史记录完整性。

## 实测

Linux x86_64、CPython 3.14.4、Unicode 16.0.0。[测量脚本](../../experiments/aclt-minimal-verifier-baseline/measure_record_imports.py)分四个进程按旧版、本轮、本轮、旧版的顺序运行。每个 CPU 时间是九次导入的中位数，字符计数和 `tracemalloc` 峰值分别测量。预备工件、报告与原有十六进制文本不计入峰值，成功返回的规范结果计入。同期有其他回归运行，用时只说明本地样例。

### 额度足够时

输出均为 4,800,000 个零字节，额度恰好相等，分 37 次写出。每次导入都核对规范字节和调用数。下表的解码量为实际交给 `bytes.fromhex` 的字符数，不含查找、计数和核对空白的工作。两轮解码量和峰值一致。

| 样例 | 解码字符数 旧版 → 本轮 | 初测 CPU ms 旧版 → 本轮 | 复测 CPU ms 旧版 → 本轮 | 新增峰值 B 旧版 → 本轮 |
| --- | ---: | ---: | ---: | ---: |
| 连续 | 9,600,000 → 9,600,000 | 26.829 → 27.317 | 27.793 → 28.776 | 5,153,744 → 5,153,928 |
| 一个前导空格 | 9,600,001 → 9,600,001 | 29.211 → 28.232 | 29.084 → 28.492 | 5,153,744 → 5,153,928 |
| 三个前导空白 | 9,665,540 → 9,665,540 | 28.147 → 29.999 | 28.305 → 28.558 | 5,153,743 → 5,186,728 |
| 密集空格 | 28,734,464 → 14,367,232 | 75.397 → 55.026 | 73.812 → 57.612 | 4,957,174 → 4,979,236 |
| 六种空白等距混用 | 28,800,000 → 14,400,000 | 70.230 → 64.413 | 69.089 → 62.131 | 4,944,887 → 4,967,141 |
| 每行 16 字节 | 29,400,000 → 29,400,000 | 69.883 → 72.682 | 69.481 → 71.604 | 5,447,910 → 5,469,526 |

密集空格、混合空白和前导空白沿用[上一轮样例](HOST-HEX-LIMIT-TG5-20261227.md#480-万字节输出的导入)。跨行组每行 16 个字节，字节间有空格，行末为回车加换行。这种间距变化的输入仍需两遍解码。保留末段会增加部分合规样例的临时分配。

### 拒绝时

超限组将额度减至 4,799,999 字节。坏尾将最后一个十六进制字符替换为 `z`，仍优先得到格式错误。两轮峰值一致。

| 样例 | 初测 CPU ms 旧版 → 本轮 | 复测 CPU ms 旧版 → 本轮 | 新增峰值 B 旧版 → 本轮 |
| --- | ---: | ---: | ---: |
| 超限，连续 | 24.698 → 27.272 | 25.161 → 28.695 | 102,850 → 102,850 |
| 超限，一个前导空格 | 24.260 → 27.775 | 26.145 → 28.125 | 102,883 → 102,883 |
| 超限，密集空格 | 35.588 → 36.482 | 36.894 → 36.492 | 102,883 → 102,883 |
| 超限，六种空白等距混用 | 33.429 → 34.385 | 33.788 → 34.978 | 102,883 → 102,883 |
| 超限，每行 16 字节 | 36.280 → 36.996 | 38.023 → 37.926 | 102,883 → 102,883 |
| 额度少一字节，密集空格且坏尾 | 36.131 → 37.012 | 37.741 → 36.896 | 102,883 → 102,883 |
| 额度足够，密集空格且坏尾 | 35.979 → 19.569 | 36.168 → 20.511 | 102,883 → 103,785 |
| 额度少一字节，连续且坏尾 | 25.439 → 28.726 | 25.096 → 28.847 | 102,882 → 102,882 |
| 额度足够，连续且坏尾 | 27.959 → 26.567 | 27.336 → 27.670 | 5,153,776 → 5,153,960 |

两轮中密集空格和等距混用的合规报告都只解码一次，核对空白仍要花时间。相比旧版，这两组合规报告的峰值分别多 22,062 和 22,254 字节。连续文本和仅有一个前导空格的超限组多做了空白搜索，两轮用时均增加。

在只检查空白、未提前核对末段的中间版本中，密集空格且额度足够的坏尾报告曾分配到 4,957,206 字节。复用末段后，该组峰值为 103,785 字节。连续文本在长度检查时已能确定容得下，沿用顺序解码，末尾出错仍可能保留大部分正文。这些峰值只描述实测输入的新增分配，未测量进程总内存。

另对照[上轮三个输出规模](HOST-HEX-LIMIT-TG5-20261227.md#输出规模和空白位置)，额度少一字节，在开头加一个空格或末尾加 120 万个空白。131,072、1,048,576 和 4,800,000 字节三种输出的六个样例，本轮新增峰值为 102,787 至 102,978 字节。

## 实际检查

- [13 项十六进制专项](../../experiments/aclt-minimal-verifier-baseline/tests/test_host_hex.py)中，单字节空格分组、双字节制表分组和六种空白等距混用的解码字符数在旧版均为原文两倍，本轮均等于原文长度。另检查尾部少两个空白、多一个输出字节时的拒绝，以及末段格式错误时未写入正文。
- 将六种间隔写法放在三个位置，组合八种段长和四档额度，共 6,912 组。3,456 组结果与整串解码后生成的规范结果一致，3,456 组输出超限。另有 4,352 组短文本和切点，顺序解码、先读末段两种方式分别与整串解码对照。
- 上一轮 5,780 份切点和额度报告与旧版及整串解码对照，1,304 份通过、1,304 份超限、3,172 份格式错误，结果字节或拒绝原因逐项一致。2,756 个额度查询和 64 份异常调用报告也与旧版一致。
- 对 `9027ce4`、`83f8633`、`a85fa3c`、`80fb450` 分别用五元素样例和 131,072 字节输出检查测量脚本兼容性。旧版缺少相应计数入口时，报告中将解码字符数记为 `null`。
- 固定种子 122 生成七种长度的非周期输出，用五种排版核对 35 份规范结果和收紧一字节时的长度，防止全零样例掩盖分段错序。
- 157 项针对性回归通过。另有 Rust 1.93.1 参与的独立 RIR 检查 161 个用例通过。

## 复跑

按[上一轮复跑](HOST-HEX-LIMIT-TG5-20261227.md#复跑)运行原回归。下列 Bash 命令从 `experiments/aclt-minimal-verifier-baseline` 运行，`TMPDIR` 可按本地工作区调整。四份 JSON 中，`work.hex_chars_decoded` 记录解码字符数，`hex_cases` 给出不同排布和错误的对照。

```bash
set -eo pipefail
export TMPDIR="$(realpath ../../../../tmp)"
ref=$(mktemp -d "$TMPDIR/tg5-122-gaps-XXXXXX")
echo "$ref"
base=experiments/aclt-minimal-verifier-baseline
git -C ../.. archive 0f17bba tools/check_policy.py tools/verification_profile/{__init__,codec}.py tools/formal_migration/{__init__,s2_transport}.py \
    "$base"/*.py experiments/aclt-rir-stats-probe/{independent,runtime,wasm}.py \
    experiments/aclt-rir-stats-probe/{independent-contract.json,tests/independent-vectors.json} | tar -xf - -C "$ref"
python3 -B tests/test_host_hex.py -v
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

保留上述 `ref` 和 `base`，可直接运行[上一轮](HOST-HEX-LIMIT-TG5-20261227.md#复跑)中后两段的规模和边界对照，以及[导入对照](RECORD-IMPORTS-TG5-20261227.md#复跑)第二段的 `for root` 循环。另在当前实验目录对照分隔组合。

```bash
python3 -B - <<'PY'
from collections import Counter
from itertools import product
from unittest.mock import patch
import recorded_resources as r
from tools.verification_profile import codec
checked = Counter()
for width in (1, 2, 3, 5, 8, 13, 16, 31):
    with patch.object(r, "_HEX_CHARS", width):
        for a,b,c in product(("", " ", "\r\n", "\t", "\v\f", " \t "), repeat=3):
            text = (a + "Af" + b + "bC11" + c + "03") * 3 + c
            data = bytes.fromhex(text)
            outcome = codec.encode(dict(outcome="OK", gas_used=8192, output=data))
            value = dict(outcome="OK", gas_used=8192, output_hex=text)
            for cap in (0, len(data)-1, len(data), len(data)+1):
                bound = r._hex_size_bound(text, cap)
                assert len(data) <= bound <= max(cap, len(data))
                try:
                    actual = r._reported_outcome(value, dict(gas_limit=8192, output_limit=cap))
                except codec.CodecError as error:
                    assert str(error) == "invalid output" and len(data) > cap
                    checked["over"] += 1
                else:
                    assert len(data) <= cap and actual == (outcome, len(data))
                    checked["fits"] += 1
print(checked)
PY
```

用固定种子生成非周期输出，核对末段写回的顺序。

```bash
python3 -B - <<'PY'
from random import Random
import recorded_resources as r
from tools.verification_profile import codec
random = Random(122)
for n in (32768, 32769, 65535, 65536, 65537, 131072, 524289):
    data = random.randbytes(n)
    expected = codec.encode(dict(outcome="OK", gas_used=8192, output=data))
    spaced = data.hex(" ")
    for text in (spaced, data.hex("\t", 2), spaced.upper() + "\r\n",
                 spaced[:65536] + spaced[65536:].replace(" ", "\f"), " \n" + data.hex()):
        row = dict(outcome="OK", gas_used=8192, output_hex=text)
        assert r._reported_outcome(row, dict(gas_limit=8192, output_limit=n)) == (expected, n)
        assert r._hex_size_bound(text, n - 1) == n
print("35 nonuniform round trips and tight bounds")
PY
```

## 下一步

可继续检查按行排版的报告，特别是行内空格与行末回车、换行共同出现时，怎样减少预检中的重复解码。保留实际超限、间距变化和末段损坏的对照。
