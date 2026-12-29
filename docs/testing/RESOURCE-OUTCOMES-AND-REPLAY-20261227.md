# 资源推导、部署对照和执行记录重放

2026-12-27 · 从主线合入 #250 后的 `b8041f2` 起，汇总本次四条工作线。下列数字取自对应实验报告，各自保留原输入、环境、对照版本和复跑方法。

## 先看整题要求交付什么

[#214 部署对照](DEPLOYMENT-OBSERVATIONS-TG9-20261227.md)按[作业声明](../07-roadmap/distributed-job-contract.md#部署间的比较与验收)分别核对输出、过程约束和完成义务。M9 四槽任务按声明比较整数向量。要求精确 `Outcome` 的任务还需核对 trap 和资源结果。另一个程序即使给出相同整数，也不能代替原任务的资源验收。

- 七组本机回环 TCP 实验中，四次提交了 `[2,3,4,11]`，三次因预算停止。工作端收到请求后断开和完成后扣留答复，两次均记账 41,170 gas，实际分别完成 4 次和 5 次求解。
- C2 历史重放还有已提交却未产生交付文件的情形。工作端执行、协调日志提交、文件交付和下游收讫须分别核对。这些实验没有证明一般部署之间等价，也没有给出任意故障下的完成保证。

## 何时能推导整题结果

[#122 固定统计入口](RESOURCE-OUTCOMES-TG5-20261227.md)把计量依据限定到已发布的 `stats-int-v1` 工件字节及合法输入。受支持的其他工件继续走普通入口。派发前的诊断、执行中的首个失败与宿主故障分别报告。

- [首个失败与整题 gas](STATS-FAILURE-PATHS-TG5-20261227.md)按实际执行顺序定位停点。两片都输出超限时，整题给 8,517 gas 会先耗尽 gas，给 8,518 才会先触发输出上限。不能仅凭两个分片的 trap 决定整题结果。
- [记录查询](RECORDED-RESOURCES-TG5-20261227.md)区分最终结果、成功宿主报告和逐步计量记录。调用方须独立掌握旧执行的工件、输入、原额度和适用规则。对目标额度重新检查准入后，`predict` 返回候选或未确定，[批量查询](BATCH-RESOURCE-QUERIES-TG5-20261227.md)逐项区分候选、未确定和拒绝。候选仍需走原有的接纳和交付入口。
- 这些能力限于文档列出的工件、执行规则和可观察记录。一般工件的资源界、任意分片结果组合，以及没有观测到的后续路径仍需独立依据。

## 查询和导入时保留哪些数据

| 环节 | 已实现行为和证据 | 适用边界 |
| --- | --- | --- |
| 逐步记录 | [分块压缩](METER-COMPRESSION-TG5-20261227.md)的五元素样例中，计量数据从 2,972 B 减至 135 B，可保留未压缩数组 | 数字不含 Python 容器，压缩和解压需要 CPU 时间 |
| 多批查询 | [单批缓存](BOUNDED-BLOCK-REUSE-TG5-20261227.md)和[共享池](CONCURRENT-BLOCK-POOL-TG5-20261227.md)按字节控制留存。两批各查 128 项，共用 48,000 B 的实验中，解压从 304 次降至 12 次 | 只限制解码后留存的数据，临时分配和进程总内存另计 |
| 工件检查 | [并发名额](CONCURRENT-ARTIFACT-PARSING-TG5-20261227.md)、[按函数检查 Wasm](STREAMING-ARTIFACT-CHECK-TG5-20261227.md)和[逐段核对规范 CBOR](STREAMING-CBOR-CHECK-TG5-20261227.md)可组合使用 | 调用方显式共享名额，实际求解仍需完整模块 |
| 提问与读取 | [提问](QUESTION-RECORDING-TG5-20261227.md)减少临时拼接，[单次查询](SINGLE-PREDICTION-TG5-20261227.md)与[导入](RECORD-IMPORTS-TG5-20261227.md)使用检查过的额度快照，[规范输出](OUTCOME-OUTPUT-TG5-20261227.md)在检查期间借用原字节 | 仍核对原始材料，保留完整不可变结果 |
| 宿主报告 | [局部空白和错位](HOST-HEX-LOCAL-GAPS-TG5-20261227.md)可在失配块补查并重新对齐后续各列，超限时检查至末尾 | 调用方仍提供完整报告。是否能省去预检取决于排版和已有依据 |

## 跨实现和历史记录

- [#246 注册表引用](PROFILE-REFERENCES-SV08-20261227.md)统一两个实现对 SV-08 的业务身份判定。按注册表 ID 和完整版本核对，保留结构、快照和成员检查。覆盖两个引用入口及 Direct、Proof、Bounded、Audit 四类导入样例。[#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) 的一般往返性质仍需单独验证。
- [固定统计作业的重放报告](../../experiments/aclt-minimal-verifier-baseline/DISTRIBUTED.md#固定统计作业的重放报告)清除了 JSON 汇总中残留的摘要相等判定。改前只改摘要记录值会被拒绝。现在[双来宾](../../experiments/aclt-minimal-verifier-baseline/tests/test_multivm.py)和[多来宾](../../experiments/aclt-minimal-verifier-baseline/tests/test_multivm_job.py)允许只改符合格式的记录值，改实际输出、输出长度、整题费用或[中断位置](../../experiments/aclt-minimal-verifier-baseline/tests/test_multivm_faults.py)仍会被拒绝。
- [Monte Carlo](MONTECARLO-CONTENT-CHECKS-20261227.md)由实际工件、输入、请求、响应、预算、状态和部署记录重放。新故障观测增加槽位与尝试编号。旧记录缺失这些字段时不能追溯相同角色的每次同类故障。R4 公开数据为两个种子、各两轮、每轮 16 次，合计 64 次历史运行。
- 依[当前政策](../development-policy.md)，摘要只作记录。本次未验证摘要绑定、来源真实性或历史记录完整性。新执行限于本地进程与回环网络，其他拓扑来自历史材料。没有新增双物理机或虚拟机验收。

## 复核入口

从仓库根目录运行 `make test-minimal-verifier`、`make test-rir-independent`、`make test-profile-references` 和 `python3 -B scripts/check-profile-imports.py`。从最小验证器目录运行 `python3 -B -m unittest discover -s tests -v -k test_multivm -k test_dualhost_baseline` 可单独复核固定统计作业的重放和来宾辅助逻辑。R4 历史重放见 [Monte Carlo 复跑](MONTECARLO-CONTENT-CHECKS-20261227.md#复跑)。性能数据须结合各报告的对照输入和计量范围阅读。
