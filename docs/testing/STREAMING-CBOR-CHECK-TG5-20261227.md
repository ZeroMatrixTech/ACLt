# TG-5 工件外层 CBOR 的逐段检查

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [单件 Wasm 检查](STREAMING-ARTIFACT-CHECK-TG5-20261227.md) · [现有工件范围](../../experiments/aclt-rir-stats-probe/independent-contract.json)

## 已实现行为

[Python 工件入口](../../experiments/aclt-rir-stats-probe/independent.py)原来先解码 CBOR，再把整个对象重新编码，用回写结果核对输入。现在使用[共享编解码器](../../tools/verification_profile/codec.py)的 `decode_checked`，按规范编码产生的片段依次比较，最后检查比较位置恰好到达输入末尾。调用方无须更改提问、复用或批量查询参数。

- 继续先解码完整输入，保留最短编码、整数范围、UTF-8、NFC、键类型、键顺序、重复键及尾随字节检查。然后逐段核对容器头、键、标量、文本和字节串。映射按已核对的输入顺序遍历，并再次检查规范编码后的键严格递增。头部及标量沿用原有编码规则。
- 只检查工件时，`view_key="body"` 让顶层 `body` 字节串使用只读视图。字节串的规范编码由长度头和内容组成，先核对头，再从当前位置比较整段内容。原始工件是不可变的 `bytes`。其他字段、嵌套同名字段和非字节串值保持原有类型。
- [Wasm 检查器](../../experiments/aclt-rir-stats-probe/wasm.py)直接在同一份输入上读取代码节和各函数体。读操作码时按位置取单字节，文本名称仍按原规则解码。批查每批仍只检查一次，返回第一项前释放这些临时视图。使用 `decode_checked` 单独取出视图时，持有视图会保留整份输入。
- 构造可执行模块时也逐段检查外层，正文保留为独立的 `bytes`，仍构造完整指令树。普通 `encode` 和 `decode` 的调用方式及返回类型不变。任务准入、复用条件、资源计量和结果内容均沿用现有约定。

**范围。** 此处的流式处理针对规范回写和比较。原始工件已在内存中，解码后的映射、数组和文本仍需空间。文件或网络分片输入、任意 CBOR 对象的内存上限、实际求解与 Rust 执行的内存限制均在本轮范围之外。

## 测量

本机 Linux x86_64，CPython 3.14.4，Unicode 16.0.0，Rust 1.93.1。[测量脚本](../../experiments/aclt-minimal-verifier-baseline/measure_cbor_check.py)沿用[上一轮样本生成器](../../experiments/aclt-minimal-verifier-baseline/measure_function_parse.py)。提前生成不可变工件，单次调用前回收垃圾并开启 `tracemalloc`，返回值仍在时读峰值。下表均为本次调用期间的 Python 新增分配，单位为字节，不包括原始工件和解释器常驻量。

### 哪一步减少了复制

| 样本 | 工件字节 | 完整回写 | 逐段比较，复制正文 | 逐段比较，借用正文 |
| --- | ---: | ---: | ---: | ---: |
| 单函数 | 33,059 | 135,295 | 35,211 | 2,531 |
| 128 层嵌套 | 33,443 | 136,831 | 35,595 | 2,531 |
| 局部变量交替 | 8,486 | 37,003 | 10,638 | 2,531 |
| 函数体上限 | 524,579 | 2,101,373 | 526,729 | 2,531 |
| 工件上限 | 1,048,576 | 4,197,361 | 1,050,726 | 2,531 |

完整回写使用原来的 `decode` 和 `encode` 并逐字节比较。后两列分别使用 `decode_checked(raw)` 和 `decode_checked(raw, view_key="body")`。三者对同一份原始字节解码，核对结果内容一致。第三种另核对视图指向原始输入。

### 从外层检查到实际入口

| 样本 | `check_artifact` | `query_limits` 单项批查 | `ask` 提问 |
| --- | ---: | ---: | ---: |
| 单函数 | 8,015 | 8,783 | 37,455 |
| 128 层嵌套 | 23,647 | 24,695 | 48,727 |
| 局部变量交替 | 57,301 | 58,349 | 57,469 |
| 函数体上限 | 7,503 | 8,535 | 528,975 |
| 工件上限 | 9,939 | 10,971 | 1,053,004 |

- 前两行是 32,768 条 `nop`，第二行包在 128 层无返回值控制块里。第三行声明 4,096 个交替类型的局部变量。最后两行分别达到 524,288 字节的函数体上限和 1,048,576 字节的工件上限，沿用受限 stats-core 的现有条件。
- 单项批查和提问都使用空输入、8,192 gas、零输出字节、调用深度 1 和两页内存，只检查准入。提问还要生成题目字节，现有 `domain_hash` 记录函数会临时拼接标签与工件。该路径仍会产生随工件长度增长的分配。
- [上一轮](STREAMING-ARTIFACT-CHECK-TG5-20261227.md)的两个上限样本，完整检查分别新增分配 2,101,373 和 4,197,361 字节。本次为 7,503 和 9,939 字节。局部变量交替的较小样本仍要 57,301 字节。不能据此把工件长度当作内存上限。

### 外层检查用时

| 样本 | 完整回写 µs | 逐段比较，复制正文 µs | 逐段比较，借用正文 µs |
| --- | ---: | ---: | ---: |
| 单函数 | 182.01 | 171.31 | 161.97 |
| 128 层嵌套 | 190.68 | 178.50 | 191.00 |
| 局部变量交替 | 206.21 | 176.62 | 154.39 |
| 函数体上限 | 688.71 | 366.40 | 268.81 |
| 工件上限 | 1061.32 | 483.74 | 228.42 |

单独关闭分配跟踪，用 `process_time_ns` 计时，五轮中交替调换三种方式的顺序，表中为中位数。测量期间同机有其他回归运行，未设置时间门槛。

## 回归与对照

- 本轮针对性回归共 126 项通过。新增[编解码器 6 项](../../tests/verification_profile/test_streaming_codec.py)和[工件入口 6 项](../../experiments/aclt-minimal-verifier-baseline/tests/test_cbor_check.py)。原有编解码器非摘要专项 6 项、单件和并发检查 19 项、记录推导 18 项、批查与分块缓存 35 项、整题资源 19 项、M9 复用 13 项、解析与拒绝专项 4 项通过。另有 RIR 独立检查 161 个用例通过。
- 遍历 106 份现有 CBOR 向量，比较原始字节的解码与回写，不据此判断上层 Schema。另检查整数和长度边界、混合键顺序、NFC、重复键及截断。故意替换解码正文的首、中、末字节，或让回写末尾与输入不符，都触发编码拒绝。单独检查超过 1 MiB 的通用 CBOR 字节串和文本，不给通用编解码器增加工件上限。
- 将上一提交 `3bf0f00` 与当前代码分进程对照。38 份已有工件，加上对一份 287 字节工件的所有严格前缀、逐位置翻转最低位及追加一个字节，共 613 份。另有上一轮 1,280 份操作码和控制流输入。共 1,893 份，两版的检查和完整解析入口均得到相同的接受与最大栈高度，或相同的拒绝类别与原因。164 份通过，670 份编码拒绝、553 份无效、498 份未支持、8 份超限。此结果限于这些样本。
- 成功与拒绝时，关闭 CPython 循环回收，借助弱引用检查正文、代码节和函数体视图均在批查第一次返回前释放。模拟宿主异常时异常继续向外传播，解析名额仍释放。输入参数的外层条件、每行额度格式、工件编码、字段、Wasm、输入元数和具体额度的拒绝顺序沿用原规则。
- [原批查计数](../../experiments/aclt-minimal-verifier-baseline/measure_batch.py)六组均每批检查一次。1,378 组额度与 1,200 组递归查询通过。递归组仍有 964 项可推导、236 项未知。原八线程实验的 4,098 条指令组，在不限名额、4、2、1 个名额下，查询期间的分配峰值分别为 108,486、80,934、71,119、66,428 字节。每批独立比对未压缩记录的查询结果。
- 遵循[当前政策](../development-policy.md)，未核验摘要绑定、来源真实性或历史记录完整性。结果适用于本地受限 stats-core，不扩展到一般 Wasm 或完整 ADR-0006。

## 复跑

从仓库根目录执行以下命令。

```sh
python3 -B -m unittest -v tests.verification_profile.test_streaming_codec
python3 -B -m unittest -v \
  tests.verification_profile.test_codec.ClaimCodecTests.test_resource_domain_follows_input_structure \
  tests.verification_profile.test_codec.ClaimCodecTests.test_unicode_nfc_and_key_byte_order \
  tests.verification_profile.test_codec.ClaimCodecTests.test_unknown_types_fail_closed \
  tests.verification_profile.test_codec.ClaimCodecTests.test_view_rejects_wrong_types_and_noncanonical_strings \
  tests.verification_profile.test_codec.ClaimCodecTests.test_declared_contract_types_and_import_identity \
  tests.verification_profile.test_codec.ClaimCodecTests.test_view_json_rejects_duplicates_and_invalid_constants
make test-rir-independent
cd experiments/aclt-minimal-verifier-baseline
for test in cbor_check function_parse parse_limit recorded_resources batch_predictions meter_blocks block_cache block_pool resource_outcomes m9_auto_reuse
do
    python3 -B "tests/test_$test.py" -v || exit 1
done
python3 -B ../aclt-rir-stats-probe/tests/test_stats.py -v \
  StatsTests.test_candidate_binding_and_encoding StatsTests.test_parser_rejects_unknown_op_and_bad_types
python3 -B ../aclt-rir-stats-probe/tests/test_independent.py -v \
  IndependenceTests.test_type_validator_rejects_unsafe_indices_and_stack \
  IndependenceTests.test_rejection_classes_have_no_task_bytes
python3 -B measure_cbor_check.py
python3 -B measure_parse_limit.py
python3 -B measure_batch.py
```

若本地有 `3bf0f00`，在上述实验目录继续执行。临时目录使用本机 Codex 工作区布局，其他环境可调整目录。旧版只读导出所需模块，两个进程读同一份输入。

```bash
set -eo pipefail
refdir=$(mktemp -d "$HOME/Documents/ZeroMatrixTech/agents/codex/tmp/tg5-122-cbor-ref-XXXXXX")
git -C ../.. archive 3bf0f00 tools/check_policy.py tools/verification_profile/__init__.py tools/verification_profile/codec.py experiments/aclt-rir-stats-probe/{independent,runtime,wasm}.py | tar -xf - -C "$refdir"
python3 -B - <<'PY' > "$refdir/cases.json"
import json,sys
sys.path.insert(0,"tests")
from test_cbor_check import samples
from test_function_parse import module_variants, artifact
data = [(k,raw.hex()) for k,raw in samples()]
data += [(f"op-{i}", artifact(raw).hex()) for i,raw in enumerate(module_variants())]
print(json.dumps(data))
PY
for root in "$refdir" "$(realpath ../..)"
do
    PYTHONPATH="$root:$root/experiments/aclt-rir-stats-probe" python3 -B - "$refdir/cases.json" "$root" <<'PY' > "$refdir/actual.json"
from collections import Counter
import json,sys
from pathlib import Path
import independent,wasm
from tools.verification_profile import codec
root=Path(sys.argv[2])
assert all(Path(m.__file__).resolve().is_relative_to(root) for m in (independent,wasm,codec))
def result(reader,raw):
    try:
        info=reader(raw)
    except independent.CoreReject as exc:
        return exc.code,str(exc.__cause__)
    return "OK",info.max_stack
out=[]
for case,wire in json.loads(Path(sys.argv[1]).read_text()):
    raw=bytes.fromhex(wire)
    checked=result(independent.check_artifact,raw)
    full=result(independent.validate_artifact,raw)
    if checked!=full:raise ValueError((case,checked,full))
    out.append((case,*checked))
print(root,len(out),Counter(row[1] for row in out),file=sys.stderr)
print(json.dumps(out))
PY
    if test "$root" = "$refdir"; then
        cp "$refdir/actual.json" "$refdir/before.json"
    else
        cmp "$refdir/before.json" "$refdir/actual.json"
    fi
done

```

## 下一步

`ask` 在外层编码检查完成后还要生成记录字段。下一步可以单独测量并减少这一阶段的大字节串拼接，保留现有记录格式、停用的摘要判定及当前任务验收规则。
