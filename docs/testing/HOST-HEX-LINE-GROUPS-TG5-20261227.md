# TG-5 交替行宽的十六进制宿主报告

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [上一轮按行排版对照](HOST-HEX-LINES-TG5-20261227.md)

## 已实现行为和适用条件

[导入入口](../../experiments/aclt-minimal-verifier-baseline/recorded_resources.py)仍接收完整宿主报告。上一轮在行宽交替变化时，经常要逐段数空格、CR 和 LF，发现超限后还要分段解码至末尾。本轮先找可能重复的一组行，据此选择检查路径。

- 若单看字符数仍可能超限，并且 ASCII 原文有 CR 或 LF，取开头至多 32,768 个字符。在这段副本里把十六进制数字统一替换为 `0`，找前半段再次出现的位置。由此得到的行组可以有一行或多行。找不到合适的行组时沿用分段检查。
- 一个计数块容纳尽可能多的完整行组，至多 65,536 个字符。最后一块单独清点实际空白，保留短末行和行尾差异。若推测其余块照此排版会超限，跳过逐块数空白，直接用原文分段解码预检。推测本身不能拒绝报告。
- 若推测能装下，逐块核对。只有一种行内空白时直接清点这种字符，另按位置核对 CR、LF。行内混用多种空白时逐列核对所有预计的分隔位置。只扣掉确实核对过的空白。某块不符合预期时，从该块恢复分段计数，保留此前已核对的前缀和末块。
- 最终仍用 `bytes.fromhex` 读取原始分段。实际超限时检查至末尾，不缓存输出正文。公开接口、规范 CBOR 结果与推导范围保持原样。报错顺序仍为十六进制格式、gas、输出额度、宿主调用记录。依[当前政策](../development-policy.md)，摘要只作记录。本次未验证摘要绑定、来源真实性或历史记录完整性。

## 实测

对照版本为 `220f194`。Linux x86_64、CPython 3.14.4、Unicode 16.0.0。[测量脚本](../../experiments/aclt-minimal-verifier-baseline/measure_record_imports.py)分四个进程按旧版、本轮、本轮、旧版的顺序运行。每项 CPU 时间取九次导入的中位数，解码量和 `tracemalloc` 峰值另测。峰值不含已有工件和完整报告，包含成功返回的规范结果。同期有其他回归运行，用时只说明这些本地输入。

### 额度足够

输出为 4,800,000 个零字节，分 37 次写出。交替组每三行依次有 12、20、16 字节，字节间为空格，行末依次为 CRLF、LF、CRLF。改变排版的样例只在正文中间的一组互换前两行的行尾，字符数和输出字节数均不变。其他样例见[上一轮](HOST-HEX-LINES-TG5-20261227.md#额度恰好够用)。

| 样例 | 解码字符数，两版相同 | 初测 CPU ms 旧版 → 本轮 | 复测 CPU ms 旧版 → 本轮 | 新增峰值 B 旧版 → 本轮 |
| --- | ---: | ---: | ---: | ---: |
| 交替行宽 | 14,600,000 | 82.057 → 61.896 | 84.801 → 63.779 | 5,419,195 → 5,419,195 |
| 中途移动一次 CRLF | 14,600,000 | 81.116 → 71.279 | 84.105 → 73.986 | 5,419,195 → 5,419,291 |
| 每行 16 字节 | 14,700,000 | 57.442 → 58.539 | 59.825 → 57.533 | 5,469,558 → 5,469,526 |
| 每行 7 字节，末行较短 | 15,085,713 | 58.280 → 60.207 | 66.546 → 61.070 | 5,332,390 → 5,332,358 |
| 六种空白等距混用 | 14,400,000 | 60.729 → 57.641 | 64.341 → 59.132 | 4,967,141 → 4,966,949 |
| 密集空格 | 14,367,232 | 57.133 → 57.498 | 59.229 → 59.256 | 4,979,236 → 4,979,236 |
| 连续十六进制 | 9,600,000 | 25.215 → 26.985 | 30.315 → 27.647 | 5,153,928 → 5,153,928 |

表内各组都只解码一次，解码字符数不含查找与核对分隔符的工作。交替组和中途改行组两次均节省了 CPU 时间。中途改行组的新增峰值多 96 字节。固定行宽两次计时的变化方向不一致。

### 超限和格式错误

收紧额度时只减一字节。坏尾将最后一个十六进制字符改成 `z`，保留 CRLF。两档额度都得到 `invalid output hex`，格式正确而超限时得到 `invalid output`。

| 样例 | 初测 CPU ms 旧版 → 本轮 | 复测 CPU ms 旧版 → 本轮 | 新增峰值 B 旧版 → 本轮 |
| --- | ---: | ---: | ---: |
| 超限，交替行宽 | 78.299 → 39.489 | 80.760 → 38.517 | 102,883 → 102,883 |
| 超限，中途移动一次 CRLF | 81.211 → 40.581 | 75.791 → 37.989 | 102,883 → 102,883 |
| 额度少一字节，交替行宽且坏尾 | 79.127 → 39.668 | 79.993 → 38.356 | 102,883 → 102,883 |
| 额度足够，交替行宽且坏尾 | 43.630 → 22.810 | 44.413 → 23.848 | 103,787 → 103,787 |
| 超限，每行 16 字节 | 36.215 → 37.473 | 34.827 → 36.404 | 102,883 → 102,883 |
| 超限，末行较短 | 36.039 → 37.882 | 37.600 → 38.234 | 102,883 → 102,883 |
| 超限，六种空白等距混用 | 32.950 → 34.607 | 33.556 → 35.146 | 102,883 → 102,883 |
| 超限，密集空格 | 37.841 → 39.187 | 41.199 → 39.925 | 102,883 → 102,883 |
| 超限，连续十六进制 | 28.695 → 30.826 | 30.432 → 31.434 | 102,850 → 102,850 |

交替行宽和中途改行的超限样例，两次用时都降至约一半，新增峰值不变。每行 16 字节、末行较短和六种空白等距混用的超限样例，两次均慢了约 1 至 2 毫秒。另复跑[三个输出规模](HOST-HEX-LIMIT-TG5-20261227.md#输出规模和空白位置)的六组超限样例，本轮新增峰值为 102,787 至 102,946 字节。这些测量不代表进程总内存上限。

## 反例和检查结果

- 在 245,780 个字符的报告中，把中间一组的 `44` 换成两个空格。实际输出从 73,734 降至 73,733 字节。按 73,733 字节额度导入时，首尾排版仍提示超限。本轮分段预检后允许写入，规范结果正确，解码字符数从旧版的 245,780 增至 491,560。将同样的变化放在末块则可以直接计入实际空白。
- [20 项十六进制专项](../../experiments/aclt-minimal-verifier-baseline/tests/test_host_hex.py)包括逐行数字内容变化、中间空白计数、保留已核对前缀、末块缩短、替换 CRLF 或两个行内空格后超限、格式错误与无效 gas 同时出现。测试观察到旧版交替行宽超限时在正文中点对空格、LF 和 CR 各计数一次，本轮均未在该处计数。
- [原 504 组排版和分块](HOST-HEX-LINES-TG5-20261227.md#复跑)两版均只解码一次，累计各 5,917,251 个字符。另在四档块长下核对可识别行组长度的边界，864 组中两版均为 288 组成功、288 组超限、288 组格式错误，与整串解码对照一致。
- [6,912 个分隔组合和 35 个非周期输出](HOST-HEX-SEPARATORS-TG5-20261227.md#复跑)通过。5,780 份切点和额度报告中，1,304 份通过、1,304 份超限、3,172 份格式错误，规范结果或拒绝原因与旧版及整串解码一致。另有 2,756 个额度查询、64 份异常调用报告与旧版逐项一致。
- 含十六进制专项的 164 项针对性回归通过。另有 Rust 1.93.1 参与的独立 RIR 检查 161 个用例通过，范围限于受限 stats-core。

## 复跑

按[上一轮复跑](HOST-HEX-LINES-TG5-20261227.md#复跑)的说明运行原回归。下列 Bash 从 `experiments/aclt-minimal-verifier-baseline` 执行，按本机工作区调整 `TMPDIR`。以这里的第一段建立对照目录和四份测量结果。JSON 的 `hex_cases.varied` 和 `hex_cases.changed` 分别对应交替行宽和中途改行，`reject_cpu_us`、`reject_peak_bytes` 记录拒绝样例。

```bash
set -eo pipefail
export TMPDIR="$(realpath ../../../../tmp)"
ref=$(mktemp -d "$TMPDIR/tg5-122-pattern-XXXXXX")
echo "$ref"
base=experiments/aclt-minimal-verifier-baseline
git -C ../.. archive 220f194 tools/check_policy.py tools/verification_profile/{__init__,codec}.py tools/formal_migration/{__init__,s2_transport}.py \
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

沿用这里的 `ref` 和 `base`，可运行[上一轮复跑](HOST-HEX-LINES-TG5-20261227.md#复跑)第二段和末尾引用的对照。下列循环分别打印输出字节数、原文字符数和实际解码字符数，顺序为不改动、增加空白、减少空白。

```bash
for root in "$ref/$base" "$PWD"
do
    (cd "$root" && python3 -B - <<'PY'
from unittest.mock import patch
import recorded_resources as r
from tools.verification_profile import codec
group = "00 11\r\n22 33 44\n55\r\n"
decode = r._hex_chunk
def observe(text, start, *args):
    global consumed
    end, block = decode(text, start, *args)
    consumed += end - start
    return end, block
for mid in (group, group.replace("44", "  "), group.replace("\r\n", "ff", 1)):
    text = group * 8192 + mid + group * 4096
    data = bytes.fromhex(text)
    limit = dict(gas_limit=8192, output_limit=len(data))
    expected = codec.encode(dict(outcome="OK", gas_used=8192, output=data))
    consumed = 0
    with patch.object(r, "_hex_chunk", observe):
        value = dict(outcome="OK", gas_used=8192, output_hex=text)
        assert r._reported_outcome(value, limit) == (expected, len(data))
    print(len(data), len(text), consumed)
PY
    )
done
```

再核对分组长度处于块长四分之一附近的样例，覆盖相同长度的替换、行尾变化、错误字符和截断字节。

```bash
for root in "$ref/$base" "$PWD"
do
    (cd "$root" && python3 -B - <<'PY'
from collections import Counter
from random import Random
from unittest.mock import patch
import recorded_resources as r
from tools.verification_profile import codec
random = Random(122)
counts = Counter()
for block in (32, 67, 255, 65536):
    with patch.object(r, "_HEX_CHARS", block):
        for delta in (-1, 0, 1):
            width = block // 4 + delta
            # One CRLF, and a leading blank only for odd group widths.
            def group():
                return " " * (width % 2) + random.randbytes((width - 2) // 2).hex() + "\r\n"
            groups = [group() for _ in range(17)]
            head, mid, tail = "".join(groups[:10]), groups[10], "".join(groups[11:])
            assert len(mid) == width
            for part in (mid, mid[:-2] + "ff", mid[:-4] + "  \r\n",
                         mid[:-2] + "\n\r", mid[:-3] + "z\r\n", mid + "0 f"):
                for ending in ("", "FF\t", "  \r\n"):
                    text = head + part + tail + ending
                    try:
                        data = bytes.fromhex(text)
                    except ValueError:
                        data = None
                    size = len(data) if data is not None else len(bytes.fromhex(head + mid + tail))
                    for cap in (0, size - 1, size, size + 1):
                        if data is not None:
                            bound = r._hex_size_bound(text, cap)
                            assert size <= bound <= max(size, cap)
                        limits = dict(gas_limit=8192, output_limit=cap)
                        value = dict(outcome="OK", gas_used=8192, output_hex=text)
                        try:
                            result = r._reported_outcome(value, limits)
                        except codec.CodecError as e:
                            assert data is None or size > cap
                            assert str(e) == ("invalid output hex" if data is None else "invalid output")
                            counts[str(e)] += 1
                        else:
                            assert data is not None and size <= cap
                            expected = codec.encode(dict(outcome="OK", gas_used=8192, output=data))
                            assert result == (expected, size)
                            counts["OK"] += 1
print(counts)
PY
    )
done
```

## 下一步

继续区分首尾排版可以代表中间部分的报告与局部多出空白的报告。曾在内存中尝试对疑似超限的输入再数一次行内空格，发现额外空格时重数六种空白。单测 `_reported_outcome` 时，交替行宽超限的九次 CPU 中位数从 34.791 毫秒增至 47.226 毫秒，未采用这一路径。后续可检查如何缩小需要重查的范围，同时保留末尾格式检查和超限时的低内存表现。
