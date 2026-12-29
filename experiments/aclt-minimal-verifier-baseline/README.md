# ACLt 最简验证机

[立项与首轮规格](../../docs/07-roadmap/minimal-verifier-baseline.md)下的切片验证实验。判题规则 `aclt.exp.rir-stats-exact@1` 固定[候选 RIR stats-core](../aclt-rir-stats-probe/INDEPENDENT-CORE.md)的精确结果语义。

- `ask(artifact, data, limits)` 验证工件和上限，生成规范 CBOR 的 `Question`。题目绑定规则版本、RIR 工件摘要、输入摘要，以及 gas、输出、调用深度和内存页上限。题目和输入使用各自的实验摘要域；工件沿用既有 RIR 摘要域。
- `solve(question, artifact, data)` 用现有 Python 求值器产生 `Answer`，包含题目摘要与规范 `Outcome` 字节。
- `verify(question, artifact, data, answer, executor=...)` 核对题目和字节的绑定，调用验证者本地指定的 Rust 执行器，从原始工件和输入独立求值。逐字节比较规范结果，返回 `ACCEPT` 或带原因的 `REJECT`。执行器启动失败或无法产出结果时抛出 `ExecutionError`，提交仍待判定。

从仓库根目录复现，需要 ENV-1 的 Python 和 Rust：

```sh
make test-minimal-verifier
```

该命令也纳入 `make test`。测试在临时目录构建 Rust 执行器，以冻结的 `stats-int-v1` 向量检验正常输出、同题的正确与错误提交、不同 gas 上限下的跨题提交，以及已有除零 trap。另有工件与输入绑定、未知规则和执行器错误的用例。阶段 2 增加手算输出、相邻 gas 上限、结果字段负例及单侧计量偏差注入，详见[语义验收](SEMANTICS.md)。这些判决与证据仅适用于本地实验。

[改变上限时复用执行记录](../../docs/testing/RECORDED-RESOURCES-TG5-20261227.md)给出旧结果、旧宿主调用报告与逐步记录的复跑示例。查询返回规范结果候选或未确定，保留原有验证和交付入口。

逐步记录默认在内存中分块压缩，可用 `compact=False` 保留原始数组，也可对已有数组调用 `record.compact()`。见[空间、查询耗时和边界验证](../../docs/testing/METER-COMPRESSION-TG5-20261227.md)。

[双机作业切片](DISTRIBUTED.md)说明拆分、跨机交叉验证、归并、资源边界和验收命令。

同一工件和输入有多组额度时，`record.predict_many(artifact, data, targets)` 按原顺序逐项返回候选、未知或拒绝。工件只在本批内复查一次，额度仍逐项检查。参见[批量查询示例与耗时](../../docs/testing/BATCH-RESOURCE-QUERIES-TG5-20261227.md)。

需要跨块反复读取时，可给 `predict_many` 传入 `decoded_cache_bytes`，让三列在本批内共用指定字节数的解码数值缓存。省略时仍按列保留最近一块，设为零时用完即释放。临时解压空间和 Python 对象另计。参见[容量边界与复跑数据](../../docs/testing/BOUNDED-BLOCK-REUSE-TG5-20261227.md)。

多个并发批次可显式共用 `pool = DecodedBlockPool(48000)`，分别向 `predict_many` 传 `block_pool=pool`。池仅复用解码读数，各批仍独立检查工件与输入。调用方知道某批将暂停时，可用 `pool.batch()` 的句柄主动让出空间。参见[并发示例、分配对照与内存测量](../../docs/testing/CONCURRENT-BLOCK-POOL-TG5-20261227.md)。

多批同时检查工件时，可以把同一个 `ArtifactParseLimiter(2)` 作为 `parse_limiter` 传给各批，最多同时检查两个工件。省略时不限制并发。解析名额与解码池互相独立，不能用名额数推断进程内存上限。参见[八线程解析、等待时间及进程峰值](../../docs/testing/CONCURRENT-ARTIFACT-PARSING-TG5-20261227.md)。

提问、复用和批量查询检查工件时，按函数逐条检查指令，不保留完整指令树。实际求解仍需完整模块。参见[单件检查的内存测量、拒绝顺序和复跑方法](../../docs/testing/STREAMING-ARTIFACT-CHECK-TG5-20261227.md)。

检查外层 CBOR 时按规范编码逐段比较。只检查工件时，直接从原始字节读取 Wasm 正文。参见[外层回写、工件检查、批查和提问的分项内存测量](../../docs/testing/STREAMING-CBOR-CHECK-TG5-20261227.md)。

`ask` 和 `describe_reuse` 生成题目记录时，分别传入标签前缀和原始正文，省去工件和输入的临时拼接。见[单次与八线程提问的分配测量](../../docs/testing/QUESTION-RECORDING-TG5-20261227.md)。

单次 `record.predict(artifact, data, limits)` 直接使用按 `ask` 规则检查过的额度快照。每次仍检查工件并比对原始材料，题目非法时抛出 `QuestionRejected`，材料不同或记录不足时返回 `None`。参见[单次查询对照与复跑](../../docs/testing/SINGLE-PREDICTION-TG5-20261227.md)。

导入已有结果的 `from_trusted_outcome` 和导入成功宿主报告的 `from_trusted_host_report` 也直接使用已检查的原额度快照。调用方仍须掌握原执行对应的规则、工件、输入和额度。见[导入检查、查询对照与性能测量](../../docs/testing/RECORD-IMPORTS-TG5-20261227.md)。

核对规范结果时只借用顶层 `output` 的只读视图，记录仍保存完整的不可变结果字节。见[输出视图与原编码方式的测量](../../docs/testing/OUTCOME-OUTPUT-TG5-20261227.md)。

导入成功宿主报告时，调用方仍提供完整报告。若按文本长度估计可能超限，先尝试逐段核对空白。能确认输出未超限时只解码一次，依据不足时沿用分段预检。实际超限时检查到末尾，不缓存正文。允许写入时按原顺序生成结果，补写规范 CBOR 长度。见[分段边界与错误优先级](../../docs/testing/HOST-HEX-TG5-20261227.md)、[超限峰值](../../docs/testing/HOST-HEX-LIMIT-TG5-20261227.md)和[密集空白的解码量](../../docs/testing/HOST-HEX-SEPARATORS-TG5-20261227.md)。

[按行排版](../../docs/testing/HOST-HEX-LINES-TG5-20261227.md)时，可以从开头识别行宽交替的重复排版。正文中途多出空白时，先计入实际的行内分隔符。列错位时可在失配块补查，从下一块尝试重新对齐。调用记录中的写入长度只用来选择是否直接分段预检。见[交替行宽和中途多出空白的反例](../../docs/testing/HOST-HEX-LINE-GROUPS-TG5-20261227.md)和[局部补查、超限峰值与错误顺序](../../docs/testing/HOST-HEX-LOCAL-GAPS-TG5-20261227.md)。

## 本地双来宾运行

物理双机暂停期间，用同一物理宿主上的两个 QEMU 来宾分别承担 A、B。两端有独立内核、根文件系统、证据磁盘和 TCP 栈，作业帧走来宾间的 QEMU socket 链路；宿主之外的网络不参与。这是来宾级证据，不是物理双机证据，也不是统计独立性证据。

```sh
make test-minimal-verifier-multivm \
  MULTIVM_KERNEL=/path/to/vmlinuz \
  MULTIVM_OUTPUT=/tmp/aclt-multivm-1
```

需要 QEMU、`cpio`、`mkfs.ext4`、`debugfs`、静态 `busybox`、宿主 CPython，以及可读的 guest 内核镜像。来宾根文件系统由 `multivm.py` 用宿主 `busybox` 与 CPython 现场组装，也可用 `--runtime-root` 指定已有目录（需含 `bin/busybox` 与 `usr/bin/python3`）。Rust 执行器在宿主用 `-C target-feature=+crt-static` 静态编译后放入两个来宾，来宾内不编译。

证据目录保存两端串口日志、来宾报告 `guest.json`、两侧原始帧、`plan.cbor` 与归并结果、源码/内核/initramfs/执行器摘要，以及汇总的 `result.json`。可选参数：`MULTIVM_SOLVE_BUDGET`（每片 gas 预算）、`MULTIVM_RECURSIVE=1`（递归归并）、`MULTIVM_ACCEL=kvm|tcg`；`--memory`、`--runtime-root`、`--keep-work` 直接传给 `multivm.py run`。不带 `MULTIVM_RECURSIVE` 时目标只跑平坦计划，静默忽略该变量会让人误以为测了树归并。运行要求实验源码已提交且工作区干净，与双机驱动相同。

### 可配置来宾数

默认双来宾入口保留。设置 `MULTIVM_GUESTS=3` 至 `16` 会启用树作业，默认每台来宾对应一个统计块；可用 `MULTIVM_LEAVES` 显式指定叶子数，范围为来宾数至 32。A 按叶子序号轮换指定求解方与下一台验证方，逐次执行交换，所有来宾均保存自己的证据。详见[三与四来宾验收](../../docs/testing/MULTIVM-N-20261112.md)。

多来宾入口可用 `--interrupt MODE OPERATION` 在远端保存指定请求后注入工作进程退出或 TCP 关闭。两种验收及退出码见[作业中断报告](../../docs/testing/MULTIVM-N-FAULTS-20261113.md)。

派发前检查固定统计工件的[整题资源下限](../../docs/testing/MULTIVM-ROOT-LIMITS-20261113.md)。三来宾及以上可用 `--root-gas-limit` 和 `--root-output-limit` 指定整题上限，分片求解预算仍用 `--solve-budget`。

可在仓库根目录执行 `python3 -B experiments/aclt-minimal-verifier-baseline/inspect_stats.py --gas-limit 9424 --output-limit 143`，只读推导整题首个失败和已用 gas。默认五元素样例会在第 18 次写出时触发输出超限，实耗 9,409 gas。查询不启动来宾或派发作业，适用条件及自定义输入见[失败路径报告](../../docs/testing/STATS-FAILURE-PATHS-TG5-20261227.md)。

三来宾三叶作业可使用 `--handoff` 测试由宿主串行化的[协调器交接](../../docs/testing/MULTIVM-HANDOFF-20261113.md)，需要显式分片求解预算。


## 通用作业契约切片

使用 `--general` 运行整数向量任务族，四个槽位按树形或平铺归并。来宾数与槽位数独立配置，至少三个来宾才能为补算保留不同的求解方和验证方。原统计实验继续使用其原入口。

```sh
python3 -B experiments/aclt-minimal-verifier-baseline/multivm.py run \
  --general --guests 3 --general-order 1023 --general-drop --general-checkpoint 2 \
  --kernel /path/to/vmlinuz --output /tmp/aclt-general-handoff
```

默认求解预算是 `41170`。槽位 1 的首算在执行后丢弃答复时全额计入 `8232`，补算仍要独立预留。`--solve-budget 41169` 配合丢答复场景会在补算派发前停止并返回退出码 1。证据目录保存声明、计划、执行实例、逐端 CBOR 帧、可重放日志、来宾报告，以及通过重放校验的发布记录。详见[三来宾联合验收](../../docs/testing/MULTIVM-GENERAL-JOB-20261113.md)。

`--general-c2 <reserve|solved|answer|accept|publish>` 在一个持久化边界杀死协调进程，再启动新进程重放日志。新进程说明停在哪个边界后停止，结果为 `SAFE_STOP`，不续跑也不发布。需要 `--general-workers BCD` 与不以片 0 开头的派发顺序，详见 [C2 报告](../../docs/testing/C2-COORDINATOR-CRASH-20261225.md)。

### M9 复用已有结果

用 `source_journal` 加载并重验已发布的来源，再向 `general_vm.run` 传入 `source` 和 `auto_reuse=True`，或用 `reuse={目标槽: 源槽}` 指定来源。求解额度、接纳与回退按[整数向量的复用规则](../../docs/07-roadmap/distributed-job-contract.md#m9-整数向量的结果复用)执行。

`--m9 reuse --solve-budget 0` 演示先用独立的默认预算生成来源，再用零求解预算按表复用全部槽位。结果文件中的 `source_solve_budget`、`source_charged_gas` 记录来源预算和计费，`solve_budget`、`charged_gas` 记录目标预算和计费。只跑本地对照可用：

```sh
python3 -B -m unittest discover -s experiments/aclt-minimal-verifier-baseline/tests -p 'test_m9*.py' -v
```

## Monte Carlo 故障实验

`montecarlo.py check` 按调度、作业、日志、帧和实际结果检查运行，`--compare` 另比两轮的可复现内容。摘要仅供记录，无须提供 SHA 清单。测试范围、历史 R4 数据的重放命令和计时记录的限制见[重放与跨轮比较](../../docs/testing/MONTECARLO-CONTENT-CHECKS-20261227.md)。
