# TG-5 十六进制报告中途多出空白时的补查范围

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [上轮反例](HOST-HEX-LINE-GROUPS-TG5-20261227.md#反例和检查结果)

把中间一组的 `44` 换成两个空格，原文仍是 245,780 个字符，实际输出只剩 73,733 字节。额度恰为 73,733 时，上轮参照两端的排版高估了输出，需要预检再写入。本轮按实有空白计算，交给十六进制解码器的字符从 491,560 减至 245,780。分隔符查找另计。

## 已实现行为和适用条件

[宿主报告入口](../../experiments/aclt-minimal-verifier-baseline/recorded_resources.py)仍接收完整报告。在 ASCII 正文可识别出重复行组、仅按文本长度又无法排除超限的情形下，按以下方式检查。

- 末块直接清点空白。样本中只有一种行内空白时，在其余各块合起来的范围内统计一次该字符，连同中途多出来的一起扣除。
- 对其余预期分隔符仍逐块核对位置。列错位时，只在该块补数尚未计入的空白。若下一块开头的排版是原行组的循环移位，按新的列位置继续逐项核对。计数块由完整行组组成，最多 65,536 个字符。若后续多块都变了，每个失配块都可能需要补查。
- 若按预期列数推算仍会超限，改在整个非末块范围查找尚未统计的各类空白。一旦已有计数足以确认能装下就停止。依据不足时仍用原文分段解码预检。只有实际核实的分隔符可以缩小上界。
- 为减少明显超限时的额外扫描，若调用记录是普通列表且行数不超过原文中完整的 65,536 字符块数，可先查看其中的 `output_write` 长度。提示超限只会转入分段预检。既不据此调整额度或分配正文空间，也不以提示决定接纳或拒绝。正式调用记录检查仍在原处。
- 超限时仍检查到末尾，不缓存整份解码结果。错误优先级仍依次为十六进制格式、gas、输出额度、宿主调用记录。公开接口、规范 CBOR 结果与查询适用范围保持原样。

## 实测

Linux x86_64，CPython 3.14.4。对照 `d852d3b` 与本轮，使用同一份[测量脚本](../../experiments/aclt-minimal-verifier-baseline/measure_record_imports.py)。工件用 37 次写入产生 4,800,000 个零字节，按每组 12、20、16 字节三行排版，行尾依次为 CRLF、LF、CRLF。依次跑旧、新、新、旧四轮。表内每个 CPU 时间是单轮 9 次进程 CPU 时间的中位数，单位为毫秒。解码字符数和内存另测。

| 额度恰好够用的输入 | 旧版解码字符 | 本轮解码字符 | 旧版 CPU 两轮 | 本轮 CPU 两轮 |
| --- | ---: | ---: | ---: | ---: |
| `gap` 中间一对数字换成空格，末尾补回这对数字 | 29,200,004 | 14,600,002 | 77.275 / 76.247 | 60.846 / 56.363 |
| `inserted` 中间插入一个空格，后面各列错位 | 14,600,001 | 14,600,001 | 70.291 / 71.050 | 58.913 / 58.821 |
| `changed` 仅一组交换前两个行尾 | 14,600,000 | 14,600,000 | 69.989 / 69.535 | 58.060 / 59.919 |
| `varied` 排版始终相同 | 14,600,000 | 14,600,000 | 58.254 / 59.415 | 58.566 / 60.813 |

`inserted` 和 `changed` 原先就只解码一次，变化在补查范围。排版始终相同的两轮 CPU 时间略增。机器同时有编译任务，以上测量不能用作跨机器速度保证。

| 输入 | 旧版新增峰值（B） | 本轮新增峰值（B） |
| --- | ---: | ---: |
| `gap` 成功，含返回的记录 | 5,419,196 | 5,419,196 |
| 上表四种输入，额度均少 1 字节 | 102,883 | 102,883 |
| `gap` 末字符换成 `z`，额度少 1 字节 | 102,883 | 102,883 |
| 同一错误末字符，额度足够 | 102,883 | 103,787 |
| 内部解码入口不提供调用记录，插入空格且额度少 1 字节 | 99,091 | 99,331 |

峰值取自 `tracemalloc`，排除事先存在的工件和报告，不能代表进程总内存。两种坏尾均先报格式错误。少 1 字节的 `gap` 旧版 CPU 时间为 39.079 / 38.172 毫秒，本轮为 37.607 / 36.595 毫秒。其他超限输入有升有降。

## 验证与边界

- [24 项专项测试](../../experiments/aclt-minimal-verifier-baseline/tests/test_host_hex.py)覆盖补查范围、连续错位、混合空白和调用记录与实际输出矛盾等情形。在 20 种替换或插入组合中，恰好只解码一次的由 4 种增至 20 种，规范结果和少 1 字节时的判定均与整串解码对照一致。
- 两版的 504 组排版各解码 5,917,251 个字符。864 组行组长度边界各有 288 组成功、288 组超限和 288 组格式错误。6,912 个分隔组合、35 个非周期输出通过。
- 5,780 份切点与额度报告中，1,304 份通过、1,304 份超限、3,172 份格式错误。另有 2,756 个额度查询和 64 份异常调用报告，逐项对照与改前一致。依[当前政策](../development-policy.md)，摘要只作记录，未验证摘要绑定、来源真实性或记录完整性。

## 复跑

从 `experiments/aclt-minimal-verifier-baseline` 运行以下 Bash，按本机布局调整 `TMPDIR`。第一段复核解码量和新增峰值，先输出旧版再输出本轮。

```bash
set -eo pipefail
export TMPDIR="$(realpath ../../../../tmp)"
ref=$(mktemp -d "$TMPDIR/tg5-122-local-gap-XXXXXX")
echo "$ref"
base=experiments/aclt-minimal-verifier-baseline
git -C ../.. archive d852d3b tools/check_policy.py tools/verification_profile/{__init__,codec}.py tools/formal_migration/{__init__,s2_transport}.py \
    "$base"/*.py experiments/aclt-rir-stats-probe/{independent,runtime,wasm}.py \
    experiments/aclt-rir-stats-probe/{independent-contract.json,tests/independent-vectors.json} | tar -xf - -C "$ref"
cp measure_record_imports.py "$ref/$base/"
python3 -B tests/test_host_hex.py -v
for root in "$ref/$base" "$PWD"
do
    (cd "$root" && python3 -B - <<'PY'
import measure_record_imports as m
from measure_cbor_check import measure_peak
from tools.verification_profile import codec
import recorded_resources as r
_, _, limits = m.fixture()
size = 4800000
m.REPEATS = 1
cases = m.hex_cases(m.write_artifact(size), limits)
for name in ("gap", "inserted", "changed", "varied"):
    print(name, cases[name]["work"]["hex_chars_decoded"], cases[name]["peak_bytes"],
          cases["reject_peak_bytes"][name + "_over"])
print("bad tail", cases["reject_peak_bytes"]["gap_bad_tail_over"],
      cases["reject_peak_bytes"]["gap_bad_tail"])
pattern = "00 " * 11 + "00\r\n" + "00 " * 19 + "00\n" + "00 " * 15 + "00\r\n"
middle = pattern * 50000
text = middle + " " + middle
result = dict(outcome="OK", gas_used=8192, output_hex=text)
tight = dict(gas_limit=8192, output_limit=size - 1)
def over(value):
    try:
        r._reported_outcome(value, tight)
    except codec.CodecError as error:
        return str(error)
    raise AssertionError("accepted oversize")
reason, peak = measure_peak(over, result)
assert reason == "invalid output"
print("no trace", peak)
PY
    )
done
```

同一终端继续复核 20 种组合，再作四轮独立计时。结果保留在上述临时目录的 JSON 文件里，见 `hex_cases` 和其中的 `reject_cpu_us`、`reject_peak_bytes`。其他边界和差分对照沿用[上轮复跑](HOST-HEX-LINE-GROUPS-TG5-20261227.md#复跑)及其中引用的命令，使用这里的对照目录。

```bash
for root in "$ref/$base" "$PWD"
do
    (cd "$root" && python3 -B - <<'PY'
from collections import Counter
from itertools import product
from unittest.mock import patch
import recorded_resources as r
from tools.verification_profile import codec
decode = r._hex_chunk
def log(text,start,*args):
    global consumed
    end, block = decode(text,start,*args)
    consumed += end-start
    return end,block
counts = Counter()
for sep, extra, kind in product((" ", "\t"), ("  ", "\t\t", "\r\n", " \t", "\v\f"), ("replace","insert")):
    row=f"00{sep}11\r\n22{sep}33{sep}44\n55\r\n"
    mid=row.replace("44",extra) if kind=="replace" else extra+row
    text=row*8192+mid+row*12288
    data=bytes.fromhex(text)
    size=len(data)
    outcome=codec.encode(dict(outcome="OK",gas_used=8192,output=data))
    value=dict(outcome="OK",gas_used=8192,output_hex=text)
    consumed=0
    with patch.object(r,"_hex_chunk",log):
        assert r._reported_outcome(value,dict(gas_limit=8192,output_limit=size))==(outcome,size)
    assert r._hex_size_bound(text,size-1)==size
    counts[(kind,consumed==len(text))]+=1
    print(repr((sep, extra, kind)),len(text),consumed)
print(counts)
PY
    )
done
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

## 下一步

单独测量没有可用短调用记录且排版多次改变的输入，区分查找分隔符、解码和写入耗时。现有结果没有给出任意排版都只解码一次的保证。
