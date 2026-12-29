# TG-5 限制并发批查的工件解析内存

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [并发解码池](CONCURRENT-BLOCK-POOL-TG5-20261227.md) · [解析名额](../../experiments/aclt-minimal-verifier-baseline/baseline.py) · [批查入口](../../experiments/aclt-minimal-verifier-baseline/recorded_resources.py)

**分别控制正在解析的工件数和已留存的计量读数。** 工件解析时会临时创建指令节点，即使用很小的解码缓存，也要为这些节点留空间。调用方可以单独限制并发解析数、设置解码缓存上限，或同时使用两者。

## 如何使用

在 `experiments/aclt-minimal-verifier-baseline` 目录运行。示例先准备八份不同的本地记录和对照答案。实际已有记录时，从创建限制器开始。

```python
from concurrent.futures import ThreadPoolExecutor
from measure_parse_limit import DENSE, TARGETS, cases
from recorded_resources import ArtifactParseLimiter, DecodedBlockPool

work = list(cases(DENSE))
limiter = ArtifactParseLimiter(2)
blocks = DecodedBlockPool(48000)

def check(case):
    artifact, record, expected = case
    rows = record.predict_many(artifact, b"", TARGETS, parse_limiter=limiter, block_pool=blocks)
    return list(rows) == expected

with ThreadPoolExecutor(max_workers=8) as threads:
    print(list(threads.map(check, work)))
print(blocks.resident_bytes)
```

这次返回八个 `True`，最后打印 `0`。八个批次共用两个解析名额及 48,000 字节的读数缓存。给每个批次分别创建限制器就不会限制它们的合计并发数。

- `parse_limiter` 可传给 `record.predict_many` 或 `query_limits`。上限是正整数，不接受布尔值。省略时不限制并发。配置错误在消费查询项前报告。
- 本轮限制同进程、共享同一限制器的批查。每批先检查执行规则、工件和输入的外层条件。首次遇到结构正确的额度字典时，先复制这一项，再等待名额。空批和只有格式错误的批次不进入解析。即使工件相同，每批仍独立检查一次。
- 名额只覆盖工件检查。正常返回、拒绝及宿主异常都释放名额。拉取下一项、检查具体额度、读取计量块及向调用方返回结果时不占名额。排队不会产生新的任务拒绝、trap 或 gas 支出。执行记录覆盖不足时仍返回 `UNKNOWN`。
- 此参数不约束单次 `ask`、创建记录、实际求解、Rust 验证、别的进程或没有使用该限制器的批次。调用线程同步等待，未设等待时限，也未规定先后顺序、完成期限或跨批共享检查结论。

## 每个函数体只解码一次

原来的 [Python 独立入口](../../experiments/aclt-rir-stats-probe/independent.py)先构造语法树并回写规范字节，再保留第一棵树构造第二棵树做类型检查。现在 [Wasm 解析器](../../experiments/aclt-rir-stats-probe/wasm.py)在读完整个模块后，可以先核对规范编码，再沿同一棵树检查函数类型。此改动适用于所有使用该 Python 独立入口的调用方。

先检查编码再检查类型的顺序保留。单独的栈下溢仍返回 `RIR_REJECT_INVALID`。再加一段规范回写会去掉的 `name` 自定义节，先返回 `RIR_REJECT_ENCODING`。普通规范化工具仍可读入并转换带该节的合法模块。内部辅助类 `GrammarModule` 已移除，[原批查计数脚本](../../experiments/aclt-minimal-verifier-baseline/measure_batch.py)改为直接统计 `Module` 构造次数。

## 八线程对照

[测量脚本](../../experiments/aclt-minimal-verifier-baseline/measure_parse_limit.py)每组生成八个互不相同、均为 4,397 字节的工件。两组都将编号 0 至 7 分别作为入口结尾的 `i32.const` 操作数，最后执行 `drop`。下表的指令数只计入口函数。

- 4,098 条指令组的前缀是 4,096 条单字节 `nop`。
- 1,026 条指令组的前缀是 512 对 `i64.const 2^35` 和 `drop`，每对占 8 字节。

输入为空。原求解的 gas 上限为 50,000,000，输出上限为 48,000 字节，调用深度为 1，内存为 2 页。每个线程按顺序查询 gas 上限 8,192、缺字段的空字典、原额度、gas 上限 8,191。逐项对照未压缩记录的 gas 耗尽、格式拒绝、成功及额度拒绝。八批共用 48,000 字节的读数缓存，退出后核对留存为零。

### 分配峰值与等待

| 入口指令数 | 名额 | 双树峰值 B | 单树初测 B | 单树复跑 B | 复跑计时中并发数峰值 | 最长等待 ms | 最慢首项 ms | 八批完成 ms |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4,098 | 不限 | 16,465,922 | 7,916,530 | 8,316,082 | 6–8 | 无 | 475.6 | 504.8 |
| 4,098 | 4 | 8,250,968 | 4,178,762 | 4,181,623 | 4 | 227.4 | 402.5 | 468.5 |
| 4,098 | 2 | 4,142,920 | 2,114,360 | 2,114,247 | 2 | 383.2 | 489.7 | 509.3 |
| 4,098 | 1 | 2,089,584 | 1,079,079 | 1,079,079 | 1 | 311.2 | 422.1 | 428.8 |
| 1,026 | 不限 | 4,170,820 | 2,252,693 | 1,911,892 | 5–8 | 无 | 195.6 | 226.9 |
| 1,026 | 4 | 2,161,340 | 1,105,920 | 1,223,150 | 3–4 | 53.5 | 183.2 | 214.5 |
| 1,026 | 2 | 1,176,087 | 635,617 | 632,374 | 2 | 150.8 | 183.9 | 205.3 |
| 1,026 | 1 | 609,614 | 341,191 | 341,191 | 1 | 148.2 | 164.3 | 170.2 |

- 双树对照为 `b9fa576`，当时已支持限制名额。单树初测与加入独立进程测量选项后的复跑使用相同工件和校验路径。表中每个分配峰值都来自一次独立的 `tracemalloc` 测量，包含查询时的线程间协作、解析、读数缓存和结果，不含提前准备的工件和记录。分配跟踪会影响线程调度，耗时另测。
- 最后三列取单树最终复跑的五轮中位数，按正序和反序交替运行各档。各轮先让八线程在屏障会合。最长等待取本轮八个线程中最长的一次信号量申请用时，包含被调度等待的时间。首项从各线程开始取第一项算起，取本轮最大值。完成时间从最早开始取项至最后一批消费完毕。不同列的最大值可能来自不同线程。
- 并发数是校验调用在时间上发生重叠的个数，未测多核加速。每批独立校验一次，各档均没有超过所设名额。计时波动明显。例如 4,098 条指令组限制为两个名额时，初测八批完成为 323.9 毫秒，复跑为 509.3 毫秒。
- 两组工件都长 4,397 字节。单树复跑不限并发时，两组的分配峰值分别为 8,316,082 和 1,911,892 字节。仅靠编码长度不能从这两组数据确定解析空间。设置两个名额时，两组峰值均下降，但 4,098 条指令组的最慢首项从 475.6 增至 489.7 毫秒，1,026 条指令组则从 195.6 降至 183.9 毫秒。本次没有据此指定统一的并发数。

## Linux 进程常驻峰值

另对 4,098 条指令组顺序启动 20 个独立进程。每档五次，按正序和反序交替。不打开分配跟踪。用 `getrusage(RUSAGE_SELF).ru_maxrss` 分别读取准备好记录后的历史峰值和线程全部退出时的历史峰值，单位为 KiB。

| 解析名额 | 准备完成时中位数 | 结束时中位数 | 结束时五轮范围 |
| ---: | ---: | ---: | ---: |
| 不限 | 32,944 | 39,212 | 38,892–39,976 |
| 4 | 32,684 | 35,944 | 35,904–36,756 |
| 2 | 33,004 | 33,984 | 33,812–34,028 |
| 1 | 32,816 | 33,968 | 33,728–34,176 |

两名额和一名额的进程峰值中位数只差 16 KiB，五轮范围重叠。解释器、已准备的工件和记录、线程、缓存与内存分配器都影响进程常驻量。不能从两次历史峰值相减得到解析器的精确开销。这里也没有给出对其他工件有效的最大内存值。

## 复跑与验证

本机为 Linux x86_64，`/usr/bin/python3` 3.14.4，Unicode 16.0.0，`/usr/bin/rustc` 1.93.1。以下命令在 `experiments/aclt-minimal-verifier-baseline` 目录执行。

```sh
python3 -B measure_parse_limit.py
for order in 'unlimited 4 2 1' '1 2 4 unlimited' 'unlimited 4 2 1' '1 2 4 unlimited' 'unlimited 4 2 1'
do
    for limit in $order
    do
        python3 -B measure_parse_limit.py --rss "$limit"
    done
done
python3 -B tests/test_parse_limit.py -v
python3 -B tests/test_recorded_resources.py -v
python3 -B tests/test_batch_predictions.py -v
python3 -B tests/test_meter_blocks.py -v
python3 -B tests/test_block_cache.py -v
python3 -B tests/test_block_pool.py -v
python3 -B tests/test_resource_outcomes.py -v
python3 -B tests/test_m9_auto_reuse.py -v
python3 -B ../aclt-rir-stats-probe/tests/test_stats.py -v \
  StatsTests.test_candidate_binding_and_encoding StatsTests.test_parser_rejects_unknown_op_and_bad_types
python3 -B ../aclt-rir-stats-probe/tests/test_independent.py -v \
  IndependenceTests.test_type_validator_rejects_unsafe_indices_and_stack \
  IndependenceTests.test_rejection_classes_have_no_task_bytes
make -C ../.. test-rir-independent
python3 -B measure_batch.py
```

- [并发解析专项](../../experiments/aclt-minimal-verifier-baseline/tests/test_parse_limit.py) 9 项通过。六个线程均已申请且前两次校验尚未返回时，只有两个进入校验。覆盖等待期间原字典被修改、校验异常、提前关闭、输入中断、双重错误和普通规范化。直接核对解码、规范回写及类型检查使用的函数体对象相同。
- [记录推导](../../experiments/aclt-minimal-verifier-baseline/tests/test_recorded_resources.py) 原有 16 项及新增的 1 项通过。新增对照在计时之外逐个运行，对八线程测量所用的 16 个工件分别检查两项拒绝，并把成功与 gas 耗尽共 32 份规范 Outcome 同 Python、Rust 重新执行的结果核对。原有 1,378 组额度与 1,200 组递归查询继续通过，递归样例仍有 964 项候选和 236 项未知。
- 原批查、分块与缓存共 35 项，整题资源 19 项，M9 自动复用 13 项，解析与拒绝专项 4 项通过。原批查计数脚本六组都只构造一次批内模块。RIR 独立检查 161 个用例通过。
- 实验未调整任务准入、执行规则或计量。摘要遵循[当前政策](../development-policy.md)，未验证摘要绑定、来源真实性或历史记录完整性。实际等待受线程调度、解释器和机器负载影响。

后续若要约束单件解析的峰值，可先测量一个大工件在不同指令结构下的节点和临时空间。并发名额减到一个时，仍需容纳这个工件本身。
