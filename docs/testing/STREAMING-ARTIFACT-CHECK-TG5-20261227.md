# TG-5 单件 Wasm 工件的逐条检查

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [上一轮并发解析实验](CONCURRENT-ARTIFACT-PARSING-TG5-20261227.md) · [受限入口的现有范围](../../experiments/aclt-rir-stats-probe/independent-contract.json)

## 已实现行为

[提问和批查入口](../../experiments/aclt-minimal-verifier-baseline/baseline.py)在只需确认工件能否使用时，逐个函数读入，逐条指令检查，不保留指令树。即使所有指令都集中在一个函数或嵌套块里，也使用这条路径。调用方式不变。

| 入口 | 检查和结果 |
| --- | --- |
| `ask`、`record.predict` | 检查工件和各项额度。单次预测仍从已有记录推导 |
| `describe_reuse` | 保留目标的实际 gas 上限，继续检查非 gas 条件。已有合格答案可按原条件复用 |
| `query_limits`、`record.predict_many` | 仍在本批首次遇到格式合格的额度字典时检查一次工件。解析名额、共享缓存及各项结果顺序沿用上一轮规则 |
| `independent.validate_artifact`、`validate`、`validate_static` | 继续返回带完整代码的 `Module`，可供执行或改写 |
| `solve`、创建带逐步计量的记录、Rust 验证 | 仍走相应执行路径。单件检查的测量不代表这些操作的内存开销 |

[Python 独立入口](../../experiments/aclt-rir-stats-probe/independent.py)的 `check_artifact` 返回不含原始字节和代码树的检查信息，可读出最大操作数栈高度。检查不会产生任务 Outcome，也不会改变求解时的资源计量。缺少记录覆盖的查询仍可返回未知。

### 如何保留全模块检查

1. [Wasm 解析器](../../experiments/aclt-rir-stats-probe/wasm.py)先读取声明，保留类型、导入、全部函数的签名索引、全局变量和导出等信息。跨函数调用按签名核对。所有定义的函数都要检查，包括入口没有调用的函数。
2. 完整解析与逐条检查共用同一个指令解码器和类型规则。检查路径按字节顺序处理指令、`else` 和结束符。当前切片只支持无返回值的控制块。进入时保存栈高度及外层的不可达状态，结束时核对高度并还原外层状态。块内不能弹出入口以下的值。
3. 规范检查核对模块头部各节、代码节的位置和长度、函数数目、各函数长度、局部声明和指令立即数。还检查规范回写会去掉的空 `else`。局部声明按相邻相同类型逐组写入，避免同时保存所有分组。需要完整代码的路径仍可规范回写整个模块。
4. 原先读完整个模块后检查规范编码，再按声明顺序检查类型。逐条检查提前遇到类型错误时只记首条原因，继续解码，读完本函数就释放其检查状态。后续语法错误仍先返回，语法通过后先报非规范编码，再报首个类型错误。之后才检查输入元数和具体额度。宿主异常仍向调用方传播。

例如，第一函数执行空栈 `drop`，后一函数的常量使用非最短的 LEB 编码，返回 `RIR_REJECT_ENCODING`。若再有一个函数使用本切片不支持的操作码 `0x43`，按原语法错误分类返回 `RIR_REJECT_UNSUPPORTED`。两种情况下都没有直接返回第一函数的 `RIR_REJECT_INVALID`。

## 实测内存和用时

本机 Linux x86_64，CPython 3.14.4，Rust 1.93.1。[测量脚本](../../experiments/aclt-minimal-verifier-baseline/measure_function_parse.py)对同一份工件分别调用 `validate_artifact` 与 `check_artifact`，核对最大栈高度。两种检查方式使用本轮同一版本的代码。

### 两个现有大小上限

单函数样本的函数体恰好 524,288 字节，包含一个空局部声明、524,286 条 `nop` 和结束符。整件样本含 32 个函数，前 31 个各有 32,768 条 `nop`，最后一个扣除封装及声明的开销，使工件恰好 1,048,576 字节。

| 工件字节 | 检查方式 | 准备完成时峰值 KiB | 检查后峰值 KiB | 检查后五轮范围 KiB |
| ---: | --- | ---: | ---: | ---: |
| 524,579 | 完整树 | 30,448 | 166,244 | 165,888–166,452 |
| 524,579 | 逐条 | 30,516 | 30,516 | 30,204–30,604 |
| 1,048,576 | 完整树 | 32,892 | 304,748 | 304,384–304,760 |
| 1,048,576 | 逐条 | 32,888 | 32,888 | 32,848–32,980 |

每种组合各启动五个独立进程，交替调换两种方式的次序。表中两次读数是 Linux `ru_maxrss` 历史峰值的中位数，包含解释器、准备输入和分配器的开销。逐条检查在这两组中没有抬高准备阶段的峰值。在另一轮测量中，准备好输入后才开启 `tracemalloc`，逐条检查两个样本的分配峰值分别为 2,101,373 和 4,197,361 字节。两种测量不可相减。

另将两步分开跟踪。在相同的两个样本上，仅做外层 CBOR 解码及规范回写，分配峰值就达到上述两个数值。预先解出工件内容后，单独检查内层 Wasm 的新增分配峰值分别为 1,054,867 和 2,099,220 字节。各阶段峰值出现在不同时间，不能相加当作整次检查的峰值。

### 函数分布和指令结构

| 工件内容 | 工件字节 | 完整树峰值 B | 逐条峰值 B | 完整树 CPU ms | 逐条 CPU ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 个函数 | 33,059 | 8,377,958 | 135,295 | 217.228 | 157.238 |
| 8 个函数 | 33,093 | 8,312,627 | 135,431 | 199.321 | 158.270 |
| 32 个函数 | 33,213 | 8,325,785 | 135,911 | 218.862 | 176.852 |
| 128 层嵌套 | 33,443 | 8,422,710 | 136,831 | 214.929 | 175.468 |
| 长立即数 | 33,059 | 2,436,278 | 135,295 | 104.051 | 109.901 |
| 栈高 4,096 | 24,867 | 4,312,982 | 113,747 | 132.206 | 122.856 |
| 4,096 个同类型局部变量 | 293 | 40,683 | 39,720 | 1.276 | 1.308 |
| 4,096 个交替类型局部变量 | 8,486 | 97,593 | 89,390 | 35.178 | 35.119 |

- 前三行各有 32,768 条 `nop`，均分给各函数。第四行把同样的指令包在 128 层无返回值的块里。第五行改为 4,096 对 `i64.const 2^35` 和 `drop`。第六行先压入 4,096 个 `i32` 再依次弹出，重复两轮。
- 后两行各声明 4,096 个局部变量，读取最后一个再弹出。同类型时只有一组，`i64` 和 `i32` 交替时有 4,096 组。初版逐条检查仍把分组全部收集后拼接，交替样本初测为 912,719 字节。同类型样本当时为 72,952 字节。表中记录改为逐组写入后的复测。
- 工件提前构造。每组分配峰值取一次 `tracemalloc`，另关掉跟踪，交替调换两种方式的先后次序，以 `process_time_ns` 计五轮 CPU 时间的中位数。各组均不包含实际执行。含长立即数的样本中，CPU 时间中位数从 104.051 ms 增到 109.901 ms。测量期间同机有其他回归运行，用时只供复跑对照，不设通过阈值。

### 与并发名额合用

复跑[原八线程脚本](../../experiments/aclt-minimal-verifier-baseline/measure_parse_limit.py)，沿用两组各八个 4,397 字节工件、相同的四项查询及 48,000 字节读数缓存。每条查询均与未压缩记录的结果核对。下表为查询阶段分配峰值，包含线程协作和读取缓存。

| 入口指令数 | 不限名额 B | 4 个名额 B | 2 个名额 B | 1 个名额 B |
| ---: | ---: | ---: | ---: | ---: |
| 4,098 | 190,585 | 135,652 | 91,717 | 61,433 |
| 1,026 | 189,130 | 117,491 | 101,144 | 81,984 |

没有按工件长度规定并发配额。CBOR 解码与规范回写、Wasm 节及函数体字节、局部变量、控制和操作数栈仍占内存。这里的实测值不能用作其他工件或整进程的内存上限。

## 复跑与验证

以下命令在 `experiments/aclt-minimal-verifier-baseline` 目录执行。循环每次启动一个 Python 进程，`--rss` 指定上限样本，`--mode` 选择检查方式。

```sh
python3 -B measure_function_parse.py
for order in 'tree stream' 'stream tree' 'tree stream' 'stream tree' 'tree stream'
do
    for case in function-limit artifact-limit
    do
        for mode in $order
        do
            python3 -B measure_function_parse.py --rss "$case" --mode "$mode"
        done
    done
done
python3 -B - <<'PY'
from measure_function_parse import LARGE, workload, check_artifact
import gc, tracemalloc
for name in LARGE:
    raw = workload(name)
    gc.collect()
    tracemalloc.start()
    try:
        info = check_artifact(raw)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    print(name, len(raw), info.max_stack, peak, flush=True)
PY
python3 -B - <<'PY'
from measure_function_parse import LARGE, workload
from tools.verification_profile import codec
from wasm import ModuleCheck
import gc, tracemalloc
for name in LARGE:
    raw = workload(name)
    gc.collect()
    tracemalloc.start()
    try:
        value = codec.decode(raw)
        codec.need(codec.encode(value) == raw)
        envelope = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    gc.collect()
    tracemalloc.start()
    try:
        info = ModuleCheck(value["body"])
        module = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    print(name, len(raw), envelope, module, flush=True)
    del value, info
PY
python3 -B measure_parse_limit.py
python3 -B measure_batch.py
```

[单件检查专项](../../experiments/aclt-minimal-verifier-baseline/tests/test_function_parse.py)覆盖 38 份已有工件、变长整数与局部分组的规范性、跨函数调用、不可达路径、嵌套、边界及复合错误。对 CPython 关闭循环回收后，在进入下一函数前检查上一函数的类型检查对象已释放，包含已记录类型错误的情况。另直接观测 128 层嵌套的每层返回值，确认均未构造指令列表。

为避免两个入口共用类型规则而同时出现偏差，另将 1,280 份 Wasm 输入与改动前的 `e2561d9` 对照。其中 768 份遍历 256 个候选操作码及三种前缀，512 份组合条件分支前后的指令和两个分支体。三条路径的 133 份成功样本最大栈高度一致，其余 1,147 份拒绝的异常类别和原因一致。这组对照覆盖本次列出的输入，无法证明所有模块都等价。

```sh
refdir=$(mktemp -d "$HOME/Documents/ZeroMatrixTech/agents/codex/tmp/tg5-122-reference-XXXXXX")
git show e2561d9:experiments/aclt-rir-stats-probe/wasm.py > "$refdir/old_wasm.py"
PYTHONPATH="$refdir" python3 -B - <<'PY'
from collections import Counter
import sys
sys.path.insert(0,'tests')
from test_function_parse import module_variants, wasm
import old_wasm

def check(reader,body):
    try:
        info=reader(body)
    except (old_wasm.Reject,wasm.Reject) as exc:
        return type(exc).__name__,str(exc)
    return 'OK',info.max_stack

counts=Counter()
for i,body in enumerate(module_variants()):
    before=check(lambda x: old_wasm.Module(x,require_canonical=True),body)
    after=check(lambda x: wasm.Module(x,require_canonical=True),body)
    stream=check(wasm.ModuleCheck,body)
    if not before==after==stream:
        raise ValueError((i,body.hex(),before,after,stream))
    counts[before]+=1
print(sum(counts.values()),sum(n for (kind,_),n in counts.items() if kind=='OK'))
PY
```

```sh
for test in function_parse parse_limit recorded_resources batch_predictions meter_blocks block_cache block_pool resource_outcomes m9_auto_reuse
do
    python3 -B "tests/test_$test.py" -v || exit 1
done
python3 -B ../aclt-rir-stats-probe/tests/test_stats.py -v \
  StatsTests.test_candidate_binding_and_encoding StatsTests.test_parser_rejects_unknown_op_and_bad_types
python3 -B ../aclt-rir-stats-probe/tests/test_independent.py -v \
  IndependenceTests.test_type_validator_rejects_unsafe_indices_and_stack \
  IndependenceTests.test_rejection_classes_have_no_task_bytes
make -C ../.. test-rir-independent
```

- 本轮共通过 108 项针对性回归。其中单件检查 10 项、并发解析 9 项、[记录推导](../../experiments/aclt-minimal-verifier-baseline/tests/test_recorded_resources.py) 18 项通过。新增对照把八组不同指令和局部变量样本各自的成功和 gas 耗尽候选与 Python 和 Rust 重跑结果逐字节核对，共 16 份 Outcome。原有 1,378 组额度与 1,200 组递归查询通过。递归组仍有 964 项可推导、236 项未知。
- 批查、计量分块及缓存共 35 项，整题资源 19 项，M9 自动复用 13 项，解析与拒绝专项 4 项通过。原批查计数脚本改为观测 `ModuleCheck`，六组查询各批都只检查一次。RIR 独立检查 161 个用例通过。
- 遵循[当前政策](../development-policy.md)，未验证摘要绑定、来源真实性或历史记录完整性。实际结果只覆盖受限 stats-core，没有扩展到一般 Wasm 或完整 ADR-0006。

## 下一步

单件检查仍要为外层 CBOR 及 Wasm 的字节复制留空间。下一步可检查外层规范回写能否边编码边比较字节，保留原始输入、拒绝顺序和全部字段检查。若要降低实际求解的峰值，还需另测执行过程中对函数体的反复访问、递归及其额外解析成本。
