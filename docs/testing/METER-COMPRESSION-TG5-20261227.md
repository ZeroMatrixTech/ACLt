# TG-5 逐步执行记录的分块压缩

2026-12-27 · [#122](https://github.com/ZeroMatrixTech/ACLt/issues/122) · [原有推导范围](RECORDED-RESOURCES-TG5-20261227.md) · [查询入口](../../experiments/aclt-minimal-verifier-baseline/recorded_resources.py) · [分块实现](../../experiments/aclt-minimal-verifier-baseline/meter_blocks.py)

**在五元素样例上，计费、写出和深度数据从 2,972 字节降到 135 字节。计入 Python 容器后，从 3,524 字节降到 398 字节。** 压缩需要额外的 CPU 时间。需要减小留存体积时可以用分块压缩，频繁查询同一份记录时也可保留原始数组。

## 用法

在仓库根目录执行以下命令。示例中的第一次求值保留原始数组，之后的转换和查询都不重新执行题目。只需要压缩记录时，直接用 `record_execution(artifact, data, limits)`，它在执行中分块保存。

```sh
cd experiments/aclt-minimal-verifier-baseline
python3 -B - <<'PY'
from dualhost import fixture
from recorded_resources import record_execution
from tools.verification_profile import codec

artifact, data, limits = fixture()
raw = record_execution(artifact, data, limits, compact=False)
saved = raw.compact()
print(raw.meter_bytes(), saved.meter_bytes())
for gas in (9408, 9409):
    target = dict(limits, gas_limit=gas, output_limit=143)
    candidate = saved.predict(artifact, data, target)
    print(gas, codec.decode(candidate) if candidate is not None else "UNKNOWN")
PY
```

第一组耗尽 gas，实耗 9,392。第二组触发输出上限，实耗 9,409。`compact()` 返回新记录，保留原件。两份同时持有时，原始数组仍占用空间。已经压缩、只有终态或只有旧宿主报告时返回原对象。后两种没有逐步数据，`meter_bytes()` 返回 `None`。

只有主动请求逐步记录的 `record_execution` 默认开启压缩。普通 `solve`、原有 `execute.py` 报告、分片分配、M9 接纳与记账规则保持原有行为。仅处理当前进程内的记录，没有新增外部记录入口或协议格式。

## 保留哪些位置

1. 三列分别保存每次尝试扣费所需的累计 gas、每次通过参数检查的累计写出长度、该次写出时已付的 gas。按记录条数分块，每块至多 1,024 个值，即本机的 4 KiB 原始数组。这个大小是实现选择。深度直接保留首次尝试到达各层的 gas，含第一层和可能被拒绝的一层。
2. 每块存相邻差值，用标准库 `zlib` 压缩。首项以先前块的末值为基准，起始基准为 0。压缩块头保留本块末值，查询无须先解开前面的块。若压缩数据加块头没有变小，该块保留原始数组。未发生的步骤不会因为压缩而补全。
3. 按块末值二分查找第一个严格超出上限的块。相同累计长度可能连续出现，零长度写出不触发超限。查到写出序号后用该序号取对应的已付 gas。单次查询每列至多解开一个块，临时差值数据随查询释放。
4. 保留未支付的最后一次扣费要求。若新上限仍不够，取前一个累计值作为已用 gas，哪怕前一个值在上一块。若能通过原停点却缺少后续观察，沿用 `None`。输出超限、深度超限与 gas 耗尽的判断次序沿用[上一轮规则](RECORDED-RESOURCES-TG5-20261227.md)。

## 空间和耗时

下表每格均按“原始数组 → 边执行边压缩”排列。16 条空操作使用单独的实验工件。五元素输入为 `[3, -1, 5, 8, -2]`，块大小 2。单行样例为 1,000 个十亿，块大小 1,000。千行样例为 1,000 个零，块大小 1。

| 样例 | 计量数据与索引 B | 计量对象合计 B | 求值含记录 ms | 内部查询 µs | 完整查询 µs |
| --- | ---: | ---: | ---: | ---: | ---: |
| 16 条空操作 | 72 → 24 | 508 → 381 | 3.59 → 3.73 | 25.20 → 38.44 | 1,442 → 1,489 |
| 五元素 | 2,972 → 135 | 3,524 → 398 | 14.36 → 14.86 | 27.49 → 81.76 | 5,667 → 5,616 |
| 千元素单行 | 288,724 → 4,281 | 301,860 → 7,470 | 311.60 → 341.15 | 29.28 → 103.40 | 5,719 → 5,682 |
| 千元素千行 | 692,320 → 12,318 | 713,128 → 19,596 | 726.36 → 850.38 | 32.72 → 181.91 | 5,823 → 6,136 |

- 上轮五元素数据的 2,968 字节只计前三列。本次原始对照和压缩版都用 4 字节无符号整数保存深度记录，样例有一项。压缩后的前三列分别占 85、19、27 字节，含各自 4 字节的索引。
- 计量对象合计用 `sys.getsizeof` 统计计量器及其持有的数组、元组和字节串，按对象去重。计入数组额外容量，排除共享的工件、输入、原始结果和记录外壳。单独计算压缩字节数会漏掉容器开销。初版为 16 条空操作的扣费列另存索引和容器，实测该列从 180 字节增至 249 字节。将末值并入块头并去掉单块外层容器后，此列占 53 字节。
- 表中时间来自去掉重复宿主明细后的实现，使用 `process_time_ns`，包括求值时的记录成本。每个实现各跑五轮，交替先后次序并取中位数。查询按每轮平均单次耗时取中位数。空操作查 17 组，其余各查 33 组，含恰好足够的上限及分别收紧 gas 或输出的情况。内部查询含候选构造，完整查询另含 `ask` 的静态检查和原始字节核对。计时限于本地样本，没有用它判定测试通过或推算经济收益。

## 十万行时的保留占用与执行峰值

另测块大小 1、100,000 个零。每个条件单独启动 Python 进程，`record_execution` 返回后读取 Linux `ru_maxrss`，之后才构造独立对照输出。峰值包含解释器、执行状态、编解码、输出等开销。各进程只测一次。

| 方式 | 计量数据与索引 B | 计量对象合计 B | 仍同时保留宿主明细时的峰值 KiB | 去掉重复明细后的峰值 KiB |
| --- | ---: | ---: | ---: | ---: |
| 原始数组 | 69,200,320 | 71,581,520 | 415,496 | 129,700 |
| 分块压缩 | 1,223,404 | 1,916,407 | 345,804 | 62,784 |

第一次测量中，[执行器](../../experiments/aclt-rir-stats-probe/runtime.py)在计量之外仍给每次宿主调用建立一份含名字、参数和已用 gas 的字典。[独立执行入口](../../experiments/aclt-rir-stats-probe/independent.py)不把这个列表交给调用方。最终实现在带计量器的求值中关闭这份临时列表，保留计费、参数检查和输出行为。普通执行和专门导出旧宿主报告的路径仍保留列表。表中的前两列在这次调整前后相同。早期峰值只作本轮前后对照，文末命令复跑最终实现。

两种记录分别核对同样三个目标。以每行的序号、起点、一个元素和三个零独立构造 4,800,000 字节输出，与[固定工件计量](STATS-FAILURE-PATHS-TG5-20261227.md)共同构造期望结果，比较规范 CBOR 完整字节。

| gas 上限 | 输出上限 B | 结果 | 已用 gas |
| ---: | ---: | --- | ---: |
| 29,908,312 | 4,800,000 | 成功，输出 4,800,000 字节 | 29,908,312 |
| 29,908,312 | 4,799,999 | 输出超限 | 29,908,296 |
| 29,908,311 | 4,800,000 | 返回前 gas 耗尽 | 29,908,311 |

逐步记录不改变原终态。两种失败均无输出字段。这里没有发起派发或交付，也没有把进程峰值的差额当成执行规则中的 gas 节省。

## 复跑和边界

继续在 `experiments/aclt-minimal-verifier-baseline` 下运行。

```sh
python3 -B tests/test_meter_blocks.py -v
python3 -B tests/test_recorded_resources.py -v
python3 -B measure_meter.py
python3 -B measure_meter.py --max-rows raw
python3 -B measure_meter.py --max-rows packed
make -C ../.. test-rir-independent
```

本次环境为 Linux x86_64、CPython 3.14.4、zlib 1.3.1、rustc 1.93.1。常规测量会对每组查询逐字节检查结果。最大行数两条命令各启动一个进程，单独记录 Linux 峰值。

- [分块测试](../../experiments/aclt-minimal-verifier-baseline/tests/test_meter_blocks.py) 7 项通过。含种子 122 的固定序列、空列、跨块重复值、单笔极大未付费用、整块和短尾。逐项还原数值，并在每个值与相邻上限处用未压缩数组二分查找对照。千行样例有 161,079 次尝试扣费、6,000 次写出，在选取的 46 组边界上对照[固定工件的推导](STATS-FAILURE-PATHS-TG5-20261227.md)。
- [执行结果测试](../../experiments/aclt-minimal-verifier-baseline/tests/test_recorded_resources.py) 16 项通过。原始数组、原件转换和记录时压缩逐组核对五元素 1,378 组和递归调用 1,200 组。五元素全部可确定。递归调用仍有 964 组可确定、236 组未知。另用独立 Rust 对照新块首笔未付费用，以及连续 1,024 次零长度写出后首次写出 1 字节的情况。
- 独立 RIR 回归 161 个用例通过。普通执行的 18 次输出调用仍可见，启用计量时不再重复保存调用列表。原报告命令仍能写出并读回成功样例。
- [测量脚本](../../experiments/aclt-minimal-verifier-baseline/measure_meter.py)与本地测试都在实验执行子集内。上述测量不能说明任意输入都能压小或跨部署结果等价。其他执行规则仍须按 [#122](https://github.com/ZeroMatrixTech/ACLt/issues/122) 单独确认。摘要依[当前政策](../development-policy.md)只作记录。
