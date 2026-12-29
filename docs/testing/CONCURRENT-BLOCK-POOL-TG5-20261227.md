# TG-5 并发批次共用有限的解码空间

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [单批缓存](BOUNDED-BLOCK-REUSE-TG5-20261227.md) · [查询入口](../../experiments/aclt-minimal-verifier-baseline/recorded_resources.py) · [共享池](../../experiments/aclt-minimal-verifier-baseline/meter_blocks.py)

**同一份记录、同一组乱序查询，两批各查 128 项，合计给 48,000 字节。** 平分给两个独立缓存时共解压 304 次，共享时只解压 12 次。四个线程分别查询同一份记录，也能在 48,000 字节下合计只解压 12 次。后一个实验单独核对了四次工件检查。

## 用法

在 `experiments/aclt-minimal-verifier-baseline` 目录运行。已有执行记录时从创建池开始。两个迭代器可以由不同线程分别消费，也可以像下面这样交错读取。

```python
from contextlib import closing
from dualhost import fixture
from cases import encode
from recorded_resources import DecodedBlockPool, record_execution

artifact = fixture()[0]
data = encode(1, [0] * 1000)
full = dict(gas_limit=50000000, output_limit=48000, call_depth_limit=1, memory_pages_limit=2)
record = record_execution(artifact, data, full)
pool = DecodedBlockPool(48000)
first = pool.batch()
rows = [dict(full, output_limit=n) for n in (0, 9000, 0)]
with (closing(record.predict_many(artifact, data, rows, block_pool=first)) as a,
      closing(record.predict_many(artifact, data, rows, block_pool=pool)) as b):
    print(next(a) == next(b), pool.resident_bytes)
    first.yield_space()
    print(next(b) == next(a), pool.resident_bytes)
    print(next(a) == next(b), pool.resident_bytes)
print(pool.resident_bytes)
```

这次依次打印 `True 8192`、`True 16384`、`True 16384` 和 `0`。两批对同一块只保留一份解码数据，最后一个使用者关闭后释放。提前结束时可用 `closing` 或显式调用 `close()`。

- 一般用法是向多个 `predict_many` 传同一 `block_pool=pool`。调用方知道某一批将暂停时，可以像示例中的第一批那样传 `pool.batch()` 返回的句柄。一个句柄同时只给一个迭代器使用。
- `yield_space()` 把该批占用的块列为优先回收对象。它不会提前消费下一项、结束迭代或取消请求。还没有回收的块仍能命中。没有暂停信号时，池不会按等待时长猜测批次是否结束。
- 上限必须是非负整数，零表示不保留解码块。共享池与单批的 `decoded_cache_bytes` 不能同时指定。配置错误在消费目标前报告。两个参数都省略时，继续按列保留上一块。
- 调用方显式选择同一个进程内允许共用读数的批次。每批分别核对规则、工件和输入，每项分别检查额度。共享范围不含工件检查结论、输出、trap、求值前缀的停止条件、接纳或交付资格。各批的 `UNKNOWN` 和 `REJECTED` 独立产生。不同池互不共享。

## 分配与回收

1. **按内容找块。** 同一池内，以完整压缩块字节和起始累计值查找。同一块只计一次，记在首先装入它的批次名下。命中时更新访问顺序，第一次回访才把差值展开成累计值。原记录里的未压缩块可直接读取。
2. **有空位就用。** 活跃批次可以用满剩余空间，不预留固定份额。单块大于池上限时，当次查询直接读取差值，不为它移出现有块。
3. **有压力再回收。** 先回收已结束或主动让出空间的批次留下的块。若仍放不下，从占用字节最多的批次移出它最久未读的块。请求方并列最多时先移出自己的块，其余并列按首次读压缩块的登记顺序处理。重复直到能放下。优先回收区的块如先被再次用到，转记给本次读取方。
4. **独立退出。** 每个池有一把锁，访问一个块时串行核对、解压和更新占用。等输入、校验工件和向调用方返回结果时不持锁。最后一个实际读过压缩块的迭代器退出后清空池。分配或转交中断造成索引与计数可能不一致时，丢弃池内可重建的内容、向调用方报告原异常，其余迭代器仍可按原位置继续。

这些是本地实验的实现选择。它们没有规定每批一定获得多少空间、何时得到调度或最迟何时完成。单个迭代器仍须由一个消费者顺序推进。

## 同一总量下的比较

[测量脚本](../../experiments/aclt-minimal-verifier-baseline/measure_block_pool.py)只求解一次千行输入，每行一个零，按原始未压缩记录逐项核对。两批按固定顺序交错，三列共同使用表中总额。每格按 **甲 / 乙** 分列实际解压次数。

| 访问方式 | 总额 B | 各自平分 | 全局最近最少使用 | 按占用回收 | 甲主动让出 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 同一乱序，逐项轮流 | 48,000 | 152 / 152 | 12 / 0 | 12 / 0 | 未设置 |
| 甲反复读一块，乙循环读五块 | 24,576 | 1 / 128 | 1 / 5 | 1 / 5 | 未设置 |
| 甲反复读三块，乙连续扫描 | 24,576 | 3 / 128 | 16 / 128 | 3 / 128 | 未设置 |
| 甲暂停再恢复，乙循环读六块 | 24,576 | 3 / 128 | 6 / 6 | 3 / 128 | 6 / 6 |

- 乱序沿用[上轮](BOUNDED-BLOCK-REUSE-TG5-20261227.md)的 128 个输出上限，随机种子为 122。每一项先甲后乙，乙正好复用了甲刚刚解压的块。
- 另外三组固定输出上限为 48,000。gas 上限取相应扣费块内从零算起下标 42 的累计值。第二组各查 128 项，甲用第 0 块，乙轮查第 1 至 5 块。第三组甲轮查第 0 至 2 块共 16 次，每次之后乙依次读 8 块，覆盖第 3 至 130 块。第四组甲先查第 0 至 2 块，乙轮查第 3 至 8 块共 128 次，甲再读原三块。主动让出发生在甲的第三次查询返回后。
- 全局最近最少使用的对照把原顺序展平成单个批次，单独衡量淘汰方式。它只做一次工件检查，因此不参加两批耗时比较。
- 本次以相反顺序交替运行各方案五轮，记录两批合计的进程 CPU 时间中位数。乱序从平分的 83.411 毫秒降至共享的 36.307 毫秒。连续扫描时两者解压次数相同，共享用 25.217 毫秒，平分用 23.308 毫秒。暂停场景下主动让出将共享池的用时从 24.581 毫秒降至 20.405 毫秒。这些是固定交错下的本机数据，不表示多线程吞吐量或协议 gas 节省。

连续扫描和暂停两组说明了不同选择的代价。优先从占用最多的批次回收可以保住间歇读取的三块，但仅从已经发生的访问看不出下一次读取会在何时到来。主动让出让甲恢复时多解压 3 次，乙少解压 122 次。这里保留两种行为，由知道暂停安排的调用方选择。

## 解码数值和实际分配

上限只计算池内留存的解码数值。同一进程内，迭代器、原始记录、输入与结果、字典和索引、校验、正在使用或转换的块及解压工作空间仍占内存。下表从建池前开始跟踪，依次从每个迭代器各取一项，所有批次读同一乱序序列。在最后一项返回后、关闭前记录存活分配和期间峰值。测量程序在每组开始前清理上组遗留对象，查询过程中不强制回收。

| 同时打开的批次 | 末项时池内数值 B | 修复前存活 B | 修复后存活 B | 修复前峰值 B | 修复后峰值 B |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 48,000 | 151,647 | 78,440 | 172,549 | 162,724 |
| 2 | 48,000 | 228,286 | 80,792 | 248,160 | 173,414 |
| 4 | 48,000 | 381,436 | 85,176 | 401,310 | 177,268 |
| 8 | 48,000 | 687,896 | 94,104 | 707,770 | 186,196 |

两版均采用同一共享池。前一版为 `e844bfb`，可用该提交与本报告所在提交分别运行同一脚本。初次跟踪发现，[Wasm 类型检查](../../experiments/aclt-rir-stats-probe/wasm.py)中的递归函数引用自身和模块，校验返回后仍会保留解析树，直至 Python 清理循环引用。关闭自动循环回收后，连续八次成功校验并释放返回值，弱引用可见的模块从修复前 8 个降为 0 个。修复仅在校验退出时解除递归引用，仍逐批解析工件。

这些数值来自 `tracemalloc`，只覆盖本次跟踪到的分配，未包含预先构建的记录和输入、未跟踪的原生内存或线程栈。这里是交错的批次，实际同时运行的线程还可能各自正在校验工件。不能据此把 48,000 或 186,196 字节当作整个进程的内存上限。

## 验证和复跑

Linux x86_64，`/usr/bin/python3` 3.14.4，Unicode 16.0.0，zlib 1.3.1，`/usr/bin/rustc` 1.93.1。在 `experiments/aclt-minimal-verifier-baseline` 目录执行。

```sh
python3 -B tests/test_block_pool.py -v
python3 -B tests/test_block_cache.py -v
python3 -B tests/test_meter_blocks.py -v
python3 -B tests/test_batch_predictions.py -v
python3 -B tests/test_recorded_resources.py -v
python3 -B tests/test_resource_outcomes.py -v
python3 -B tests/test_m9_auto_reuse.py -v
python3 -B ../aclt-rir-stats-probe/tests/test_stats.py -v \
  StatsTests.test_candidate_binding_and_encoding StatsTests.test_parser_rejects_unknown_op_and_bad_types
python3 -B ../aclt-rir-stats-probe/tests/test_independent.py -v \
  IndependenceTests.test_type_validator_rejects_unsafe_indices_and_stack \
  IndependenceTests.test_rejection_classes_have_no_task_bytes
make -C ../.. test-rir-independent
python3 -B measure_block_pool.py
```

- [共享池测试](../../experiments/aclt-minimal-verifier-baseline/tests/test_block_pool.py) 11 项通过。四线程各取 128 项，另测四线程混合完整记录、不同输入的未完成记录、无效项和频繁回收。一个输入源暂停时，另一线程完成 20 项再让前一线程异常退出。三组线程用例各另跑十轮，30 次均通过。
- 最初模拟转交时分配失败，池内记账仍为 8,192 字节，可回收的块只占 4,096 字节。现已在插入、主动让出、退出转交和重新认领四处分别注入异常，核对清空后的索引、字节数和其他批次后续结果。
- [记录推导](../../experiments/aclt-minimal-verifier-baseline/tests/test_recorded_resources.py) 16 项通过。五种来源交错查询 1,378 组额度，逐项与各自的原批查对照。四份递归失败记录在总额为 0、16、4,096 字节时均保留 964 项候选和 236 项未知。
- 单批缓存 9 项、分块 7 项、批查 8 项、整题资源 19 项、M9 自动复用 13 项、解析与拒绝专项 4 项以及 RIR 独立执行 161 个用例通过。摘要依[当前政策](../development-policy.md)只作记录。本次未验证来源真实性、历史记录完整性、跨部署等价或生产并发保证。

若要继续控制实际峰值，下一步可单独测量多线程同时解析不同工件时的临时分配，再评估限制同时解析数量对等待时间和峰值的影响。
