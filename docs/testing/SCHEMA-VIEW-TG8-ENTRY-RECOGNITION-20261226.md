# 当前认可依据、历史分歧与共同回退

2026-12-26 · [#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) · [协议 §14.6](../03-protocol/protocol-spec.md#146-恢复操作的当前认可依据) · EF-7、SV-100（Type B）

## 我们能从材料中看出什么

[上一轮](SCHEMA-VIEW-TG8-ENTRY-RETENTION-20261226.md)用独立输入核对了两处留存。试验直接假定回调能提供当前认可位置。在旧夹具中，令回调始终返回原材料，其他条件相符时仍能得到 `ENABLED`。这个结果只说明输入相符。它没有核实谁认可了该位置，也没有检查授权在操作时是否有效。

本次保持待检查的旧记录及三个必需来源的内容不变，只替换另一路确认输入。以下是直接调用[材料比较函数](../../tests/formal_migration/recognition_trial.py)的结果，尚未提交任何业务操作。

| 独立输入 | 结果 | 含义 |
|---|---|---|
| 连评估时点和独立确认在内，全部提供旧次评估时的相符值 | `MATCH` | 仅凭这一组值无法发现所有材料同时回退 |
| 不提供另一路最新确认 | `UNVERIFIED` | 即使三个来源都相同，也不能据此继续 |
| 保留独立确认的较新位置 | `CONFLICT` | 所有来源都指向旧位置，仍能发现与较新事实不符 |

从仓库根目录复跑这组三行对照。

```bash
python3 -B - <<'PY'
from runpy import run_path
h = run_path('tests/formal_migration/test_recognition_entry.py')
case = h['RecognitionTests']()
case.setUp()
f, old = case.f, case.old
separate = f.latest
f.publish('ENABLE', old)
print('all supplied values from the same old evaluation:', f.assess(old).status)
f.latest = None
print('no independent confirmation:', f.assess(old).status)
f.latest = separate
print('independent later position:', f.assess(old).status)
PY
```

## 谁能确认哪一次操作

部署夹具独立指定部署、业务范围、入口和留存位置、操作用途、必需来源、授权期及撤销时点。来源记录和当前确认由不同接口提供。数据中的来源名必须与其输入渠道相符。三个来源仅为本次的对照选择，便于让两份相符、一份相异。

- 单独评估新增写入、留存补齐和接管。授权期使用含起点、不含终点的区间，撤销从指定时点起阻止使用。沿用本地授权试验的区间约定。认可记录以覆盖本次评估的时点表示，不自行添加有效秒数。评估时点不替代原业务验证时点。
- 逐条核对有序记录、FM 事件的序号、时点与请求、实际状态和各代提案内容。试验以独立确认中明确列出的旧位置核对历史材料，并检查前缀关系。旧记录不能代替必需渠道的当前记录。若当前说法不一致或出现分叉，重复提交相同说法、选择多数或最长序列均不能继续。
- `UNVERIFIED` 表示所需依据缺失或不覆盖本次评估。`CONFLICT` 表示发现明确不符，包括超出授权范围、授权已失效或内容矛盾。两者同时存在时保留具体原因，按明确不符停止。两种结果都不能产生新的使用资格。

## 哪些动作会暂停

| 操作 | 检查位置 | 依据不足的处理 |
|---|---|---|
| [新增写入](../../tests/formal_migration/recovery_entry_trial.py) | 暂存前核对已有前态，[实际交付](../../tests/formal_migration/ordered_entry_trial.py)时核对含本代的完整留存和有序位置 | 若在两次检查之间失去依据，留下未决项，不新增登记 |
| 确认处理结果 | 本地更新投影和回执前 | 收集对账材料，保留已有义务。试验中后端已记排除也不能在本地提前清除原提案 |
| [留存补齐](../../tests/formal_migration/retention_trial.py) | 逐条核对后、创建新副本前 | 不创建新副本。只有接管用途的授权不能用于补齐 |
| [入口接管](../../tests/formal_migration/rebuild_entry_trial.py) | 在后端事务内核对，提交前复查 | 不启用新入口。若两次检查间评估时点改变，回滚本次启用记录 |
| 历史核对 | 按已知位置在单独的候选库重放 | 可取得注明位置的历史事实。新库先只读，尚无新增写入资格 |

## 试验及复跑

[测试文件](../../tests/formal_migration/test_recognition_entry.py)使用独立指定的三个输入渠道。包括授权起止与撤销、来源错配、缺失渠道、旧前缀与分叉、同位置不同内容、终止交付、补齐用途以及接管提交前时点变化。实际回退对照先保留一笔写入者变更的独立记录，再将临时数据库日志及其控制位置一起退回到变更前，三个来源也只给出旧位置。历史重建可用，但启用被拒绝。

首轮 11 项有 1 项分类断言失败。用例移除独立确认时，其他渠道仍声称暂存前的旧清单为当前清单。程序同时发现缺项和内容不符。改为分别检查单纯缺失和同时发生冲突的两种输入，再加入读取失败和缺少最新确认时仍可见的历史分叉。

Linux x86_64、CPython 3.14.4、SQLite 3.46.1。以下依次为认可依据、双位置留存、重建、进程恢复、有序日志与原入口测试。

```bash
python3 -B -m unittest discover -s tests/formal_migration -p test_recognition_entry.py -v
python3 -B -m unittest discover -s tests/formal_migration -p test_retention_entry.py -v
python3 -B -m unittest discover -s tests/formal_migration -p test_rebuild_entry.py -v
python3 -B -m unittest discover -s tests/formal_migration -p test_recovery_entry.py -v
python3 -B -m unittest discover -s tests/formal_migration -p test_ordered_entry.py -v
python3 -B -m unittest discover -s tests/formal_migration -p test_transition_entry.py -v
```

## 适用范围与下一步

实验通过测试清单中的 `deployment` 选择新路径。已指定部署的测试库在重新打开时不能省略认可提供方来恢复写入。未指定部署的历史夹具保留旧回调，以便复跑原实验。没有改变 FM 运行代码、主网准入或既有终态。

来源、各自权限、当前时点和独立确认均为受控输入。夹具约定更新与检查在本机串行进行。未验证真实签发者、受信时钟、独立存储介质、跨机一致性或主网最终性。无法证明独立输入仍有效时，入口只能停在受限状态。下一步需要确定独立确认记录本身丢失后，允许谁依据哪些外部事实重新建立可用的当前位置。
