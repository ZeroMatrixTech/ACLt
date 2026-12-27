# TG-8　已确认 MAP 事件的写入与恢复

## 已实现行为

[Profile §3.6.4](../03-protocol/verification-profile-schema.md)记录维护者本轮裁定。一个隔离测试库对应一个网络、维护机构、MAP 完整版本和日志后端版本。重放完整记录，保存发布者、登记时点、已发生的单次轮换、发布密钥撤销记录和版本撤销状态。原只读报告不写库。

**一条已确认的版本撤销，可以同时得到 `COMMITTED` 和 `REJECT`。** 前者表示撤销事实已写入测试库，后者表示该版本不能用于新的安排。若撤销提交人没有相应权限，即使材料确实出现在测试日志中，整批也不能写入。

| 输入或故障 | 实际观察 |
|---|---|
| 发布、轮换、版本撤销三个连续检查点 | 依次追加 1、1、1 条，撤销后版本不可用于新安排 |
| 未确认、覆盖不足、证明错位、无撤销权 | 阻止推进，原有事件、检查点与状态不变 |
| 密钥失陷时段未知 | 记录已确认的密钥撤销，原发布对新用途的判断为未核实 |
| SQLite 明确中止写入或静默跳过事件行 | 事务回滚，未公布新状态 |
| 写完事件但尚未写状态、即将提交时分别终止子进程 | 重新打开后均只见上一个已提交检查点 |
| 提交成功后进程退出，未收到回执 | 同一输入重新核对后返回 `REPLAY`，追加 0 条 |
| 两个写入者同时提交同一检查点 | 一次 `COMMITTED`、一次 `REPLAY`，合计只追加 1 条 |
| 旧检查点、同一位置内容变化、前一检查点与本地不符 | 拒绝推进 |
| 本地版本撤销位被改变，或已处理位置与记录数不符 | 停止使用。使用独立原始输入在另一新文件重建，保留原库 |

## 实际适用条件

**接口核查。** 以下结论限于列出的 Python 入口和本轮测试，SV-100 仍为 Type B。

| 路径 | 写入前后的约束 |
|---|---|
| [FM-S2 Ledger.handle](../../tools/formal_migration/s2.py)、[FM-S3 Ledger](../../tools/formal_migration/s3_authority.py) | S3 继承 S2 的写入事务并提供自己的转换逻辑。S2 在同一笔 SQLite 事务中追加事件并更新状态，签出响应后提交，重新打开时重放。这些非主网路径没有消费 MAP 的最终确认。本轮仅复跑其既有恢复测试 |
| [只读报告](../../scripts/report-profile-view.py) | 继续对照独立提交的历史。新增 `operation_evidence` 单列操作材料，报告本身不能触发状态写入 |
| [重放入口](../../scripts/replay-map-log.py) → [apply_checkpoint](../../tools/verification_profile/map_projection.py) | 只接收原始输入，重新核对 MAP、外部规则、检查点、事件、前缀、覆盖与权限。写入沿用[日志实验](SCHEMA-VIEW-TG8-MAP-LOG-20261226.md)的独立完整记录，从中提取操作。送检历史、已算状态、报告和“验证通过”标志均不作为写入指令 |
| `apply_checkpoint` 内部的 `commit_verified` | 只在校验后可用。使用 `BEGIN IMMEDIATE` 获取写事务，逐项对照本地事件与独立前缀，重放比较本地状态和处理位置。事件、检查点和状态在同一事务提交，提交前再读回核对 |

**边界。** 本地后端只处理一个版本的一份发布记录、至多一次轮换和明确的撤销行。整批缺少可信依据或存在冲突时不选取子集。发布时已经被撤销的密钥不能建立有效发布。日志、检查点与权限依据是否独立、完整及真实仍是外部前提。测试对照不认证签名、主网最终性或存储管理员行为。未模拟整机断电、磁盘物理损坏或分布式一致性。文件整体回退仍需外部认可的当前检查点才能发现。

**使用。** 以 `python3 -B scripts/replay-map-log.py` 运行。沿用 §3.6.3 的 `--authorization-context`、`--registration`、`--assurance-profile`、`--map-policy`、`--map-log-basis`、`--map-frontier`，另传 `--database`。注册信封在此只提供锁与类型文档。当前实现不签发授权、写 Registry、改写历史 Receipt 或 Decision。

- 首次创建及重建用 `--create` 指向新文件。先在同一目录构造完整测试库，再用硬链接发布，不替换已有文件。正常推进与丢回执重试均使用已有文件，不带 `--create`。
- `COMMITTED` 和 `REPLAY` 退出码为 0。后者需要重新核对完整输入以及已落盘内容。`publication_for_new_use` 仅为发布材料检查，`MATCH` 不授予使用权。
- `BLOCKED` 或 `RECHECK_REQUIRED` 退出码为 1，均不返回可供批准的旧状态。后者表示未能确认操作结果，例如提交后丢回执。用同一批已确认材料重新核对。发现状态不一致时保留原件，用独立确认的完整记录在新路径重建。

## 证据位置与复跑

环境为 Linux x86_64、CPython 3.14.4、SQLite 3.46.1。以下例子在临时目录运行[真实入口与子进程中断测试](../../tests/verification_profile/test_map_projection.py)。输出依次为写入状态、新增数、版本撤销标志及发布材料对新使用的判断。被阻止的请求不显示旧状态。

```bash
python3 -B - <<'PY'
from pathlib import Path
import runpy, tempfile
demo = runpy.run_path('tests/verification_profile/test_map_projection.py')
case, replay = demo['fixture'], demo['cli']
with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / 'projection.sqlite'
    def show(result):
        print(result['status'], result.get('appended'), result.get('state', {}).get('version_revoked'),
              result.get('publication_for_new_use'))
    show(replay(path, case(1), create=True))
    show(replay(path, case(2)))
    old = demo['snapshot'](path)
    pending = case()
    pending['basis']['test_finalized'] = False
    show(replay(path, pending))
    replay(path, case(), crash='BEFORE_COMMIT')
    assert demo['snapshot'](path) == old
    replay(path, case(), crash='AFTER_COMMIT')
    recovered = replay(path, case())
    show(recovered)
    assert recovered['status'] == 'REPLAY' and recovered['appended'] == 0
    assert recovered['state']['version_revoked'] and recovered['publication_for_new_use'] == 'REJECT'
    show(replay(path, case(2)))
PY
```

首次 12 项测试中有 1 项失败。只有发布事件时，状态包含编码器不支持的空轮换值，导致写入被阻止。现改为轮换未发生时省略该字段。增加静默漏写与未确认时不打开存储的测试后，14 项隔离库测试通过。另有 13 项日志、14 项发布、13 项授权和 4 项 FM 回归通过，共 58 项。

```bash
python3 -B -m unittest discover -s tests/verification_profile -p test_map_projection.py -v
python3 -B -m unittest discover -s tests/verification_profile -p test_map_log.py
python3 -B -m unittest discover -s tests/verification_profile -p test_map_publication.py
python3 -B -m unittest discover -s tests/verification_profile -p test_authorization_evidence.py
python3 -B -m unittest discover -s tests/formal_migration -p test_s2.py -k test_commit_rollback_and_lost_reply -k test_reopen_replay_corruption_refused -v
python3 -B -m unittest discover -s tests/formal_migration -p test_s3_authority.py -k test_commit_then_lost_reply_reopens_with_original_result -k test_settlement_commit_boundary_recovers_by_query -v
```

## 下一步

正式 EF-7 和 SV-100 仍需把正式后端和实际协议写入路径一起核查，包括写入权限、未记录转换、恢复后与外部检查点对账。此次没有把 FM 路径切换到该测试库。SV-119、OQ-03、OQ-13 及 [#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) 仍保留各自的未决范围。
