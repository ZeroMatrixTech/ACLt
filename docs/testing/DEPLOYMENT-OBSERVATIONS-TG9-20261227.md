# TG-9 单机、分片和交付记录的有限对照

2026-12-27 · [#214](https://github.com/ZeroMatrixTech/ACLt/issues/214) · [部署间的比较与验收](../07-roadmap/distributed-job-contract.md#部署间的比较与验收)

**同样的求解账可能对应不同的实际工作，同样的停止状态也可能留下不同的已接纳结果。** 本次使用四槽 M9 声明。槽 0、1、3 分别给出 2、3、11，槽 2 在槽 0 接纳后读取该值并翻倍。交付顺序始终为 0、1、2、3。

## 一、同一整题的两种对照

[三来宾原始实验](MULTIVM-GENERAL-JOB-20261113.md)采用同一可信宿主上的三个 QEMU/KVM 来宾。本次[重放](../../experiments/aclt-minimal-verifier-baseline/tests/test_general_evidence_replay.py)读取各端留存的请求、响应、日志和发布文件。对树形、平铺两行，又在本机直接调用相同作业入口，沿用各自的声明、树形、依赖、分片上限、预算和调度顺序。每个槽的 `Outcome` 与对应历史运行一致。两行之间同时改变了计划和调度，不能凭这两行分离各自的影响。

| 三来宾留存记录 | 接纳顺序 | 求解记账 gas | 交付文件中的整数向量 |
| --- | --- | ---: | --- |
| 树形 | 0、1、2、3 | 32,938 | [2,3,4,11] |
| 平铺 | 3、1、0、2 | 32,938 | [2,3,4,11] |
| 槽 1 丢答复，补算后在接纳一片或两片时交接 | 1、0、2、3 | 41,170 | 两次均为 [2,3,4,11] |
| 预算 41,169，槽 1 首先丢答复 | 无 | 8,232 | 无，补算前停止 |

[另一组留存实验](MULTIVM-CONTRACT-CLOSURE-20261114.md)中，来源和复用目标均交付同一向量。来源原账 32,938 gas，目标四次 `REUSE`，新增求解账为 0。这个数不包含查找、重验和落盘成本。

单机整题程序 `standalone_probe` 使用不同工件。给它 41,170 gas 时，实耗 8,253 gas，输出的 32 字节与上述向量按四个小端有符号 64 位整数编码后的内容一致。只给它一个槽位的最高上限 8,242 gas 时，它返回 `TRAP_GAS_EXHAUSTED`。这个局部上限与整个作业预算的适用范围不同。

另行复跑 [stats-int-v1](../../experiments/aclt-minimal-verifier-baseline/DISTRIBUTED.md#资源语义审计) 的边界。把 9,018 gas 分别用作整题和每片上限，两片各自正常返回，整题却在 9,016 gas 时耗尽额度。要求复现精确 `Outcome` 时，分片正常输出不足以替代整题结果。现有整题准入入口在不满足资源条件时会阻止派发。

## 二、同一计划，两种无答复

[本次新执行](../../experiments/aclt-minimal-verifier-baseline/tests/test_deployment_observations.py)使用单台 Linux x86_64 主机、Python 3.14.4 和 rustc 1.93.1。协调进程 A 通过回环 TCP 与 B、C、D 三个工作进程通信，每片由不同角色求解和复核。每行使用新执行实例。表中顺序是槽位编号，故障只作用于槽 1 第一次求解。断开指服务端收到请求后、调用求解器前断开。扣留指生成并保存答复后不发回。

| 预算 gas | 调度 | 故障 | 求解 / 复核次数 | 记账 gas | 已接纳槽位 | 提交状态 |
| ---: | --- | --- | ---: | ---: | --- | --- |
| 41,170 | 1023 | 无 | 4 / 4 | 32,938 | 1、0、2、3 | 已提交 |
| 41,170 | 1023 | 断开 | 4 / 4 | 41,170 | 1、0、2、3 | 已提交 |
| 41,170 | 1023 | 扣留 | 5 / 4 | 41,170 | 1、0、2、3 | 已提交 |
| 41,169 | 1023 | 无 | 4 / 4 | 32,938 | 1、0、2、3 | 已提交 |
| 41,169 | 1023 | 断开 | 0 / 0 | 8,232 | 无 | 预算停止 |
| 41,169 | 1023 | 扣留 | 1 / 0 | 8,232 | 无 | 预算停止 |
| 41,169 | 0231 | 扣留 | 4 / 3 | 32,938 | 0、2、3 | 预算停止 |

- 在相同预算与 1023 顺序下，两种故障下的协调日志逐行比较了事件种类、槽位、尝试号、求解角色和复核角色。这五列相同。各实例的标识、服务启动记录和原始帧分别留在各自的运行目录中，重放结束后清理。
- 次数取自工作端调用前后的成对记录，排除事后重放。协调账对无答复首算计满 8,232 gas，没有填入实测值。按既有补算规则，少 1 gas 时无法同时覆盖补算和剩余必需首算。把故障槽排到最后，已接纳的前三片和相应支出仍然保留。
- 七次运行结束时在途预留均为 0。四次提交均为 `[2,3,4,11]`，三次预算停止都没有提交。本组只驱动到作业日志的 `PUBLISH`，没有驱动对外交付。

## 三、账上已提交，仍可能没有交付

[C2 的留存记录](C2-COORDINATOR-CRASH-20261225.md)中，四来宾 `publish` 场景已提交与单机相同的整数向量，记账 32,938 gas。协调者崩溃后报告 `PUBLISHED_NOT_DELIVERED` 和 `SAFE_STOP`，没有交付文件。重放还覆盖原双物理机的 `solved`、`accept` 两个停止点。本次没有新启动虚拟机或物理双机实验。

这里的交付仅指实验发布文件，不能推断下游收讫、协议结算或正式授权。以上固定输入、可信协调者和指定故障下的结果没有给出任意部署间的精化证明，也没有给出普遍的完成保证。

## 复跑

从仓库根目录执行。第一条测试脚本另行打印七行 JSON。其余命令读取仓库已有证据或使用本地临时目录。C2 会在受控子进程中触发崩溃。

```bash
cd experiments/aclt-minimal-verifier-baseline
python3 -B tests/test_deployment_observations.py -v
python3 -B -m unittest discover -s tests -p test_general_evidence_replay.py -v
python3 -B -m unittest discover -s tests -p test_c2_crash_boundary.py -v
python3 -B -m unittest discover -s tests -p test_job.py -k common_gas_cap -k whole_task_resource_boundary -v
python3 -B -m unittest discover -s tests -p test_baseline.py -k trap_reason_and_gas -k hand_calculated_output -v
```
