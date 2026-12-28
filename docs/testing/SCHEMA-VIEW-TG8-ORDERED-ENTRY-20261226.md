# 未生效证明与在途记录覆盖的有限对照

2026-12-26 · [#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) · [协议 §14.2](../03-protocol/protocol-spec.md#142-未生效证明与在途记录覆盖) · EF-7、SV-100（Type B）

## 行为

[此前入口试验](../02-architecture/transition-entry.md)把“本提案已排除”和“此前提交全已处理”作为外部前提。本次用一个本地有序日志分别回答两个问题。即使某一提案已被排除，其他相关申请仍可能在途。

| 任务 | 履约槽位 | 资金 | 获准写入者 | A 提交终态时的处理 |
|---|---|---|---|---|
| A | worker-a | shared | alice、bob | 两人都要封闭此前提交，包括沉默的写入者 |
| B | worker-b | shared | carol | 共享资金，B 的待处理申请会阻塞 A |
| C | worker-a | other | dave | 共享槽位，也会阻塞 A |
| D | worker-d | independent | eve | D 的登记或换人不使 A 已取得的覆盖依据失效 |

在下例中，B 的第 1 条记录仍在途，四名相关写入者均已封闭时点 10 及以前的提交。A 仍须等待。后端最终排除 B 的这次申请后，A 可以提交。期间 D 登记一项申请，不影响 A。A 丢了回执再提交同一份材料，只会回读结果。

```bash
python3 -B - <<'PY'
import runpy
import tempfile
from pathlib import Path
demo = runpy.run_path('tests/formal_migration/test_ordered_entry.py')
with tempfile.TemporaryDirectory() as output:
    log = demo['OrderedLog'](Path(output)/'db', demo['MANIFEST'], create=True)
    token = log.register('B', 'carol', 'fund', 1, b'cost', 7)
    demo['seal'](log)
    first = log.check('A', 'FINALIZE', 10, ())
    print(first.status, first.pending)
    log.finalize_proposal(token, 'EXCLUDED')
    checked = log.check('A', 'FINALIZE', 10, ())
    print(log.resolve(token), checked.status)
    log.register('D', 'eve', 'test', 1, b'unrelated', 2)
    print(log.commit(checked.ticket), log.commit(checked.ticket))
PY
```

```text
WAIT (1,)
EXCLUDED COVERED
COMMITTED REPLAY
```

## 适用条件与实现选择

- [有序日志](../../tests/formal_migration/ordered_entry_trial.py)从独立配置取得日志标识、任务、写入者、槽位及资金范围。示例用直接共享的槽位或资金判定相关性。真实部署须另行确认所有可能影响边界的依赖都已列入，不能从已出现的写入者反推名单齐全。
- 登记保留所属日志、位置、任务、写入者、业务键、代次、原请求和验证时点。后端对该登记作一次最终处理。重复同一处理可回读，反向处理拒绝。相同任务与业务键只有前一代被最终排除才接受新一代。查询未知、尚未处理或只看到旧快照时，原义务保留。重新提出仍须通过原入口的时间和预算等检查。
- 写入者封闭特定任务与阶段截至某时点的提交，随后不能补登该范围内更早或同时的申请。变更相关权限后重新收齐封闭记录，离任者尚未处理的登记继续阻塞。测试保守等待所有已登记的相关未决项，包括封闭时点后、提交前新登记的相关项。终态与结算各自检查，结算还须见到已提交的终态。
- 缺写入者或有待处理项返回 `WAIT`。日志有缺口、配置错配或写入不完整时停止，保留未决。生效记录进入相关前态，调用方所列生效序列落后时返回 `REPLAY_REQUIRED`。覆盖通过时返回 `COVERED` 和本次材料，尚不能改变终态。
- 提交用 SQLite 的 `BEGIN IMMEDIATE` 串行重放、复核和写入。即使相关申请在两次检查之间登记又排除，旧材料也失效。无关写入可能短暂等待同一数据库锁，但不会导致业务复核失败。
- [入口对照](../../tests/formal_migration/transition_entry_trial.py)固定测试后端实例。查询提案绑定原始请求和此前事件的序号、时点与请求。终态和结算在副本上核对 FM 参考轨迹的前态、原时点、候选结果及投影，通过日志提交后才更新内存视图。旧试验直接传入外部前提的入口仅供原用例使用。

## 证据与复跑

在仓库根目录运行。Linux x86_64、CPython 3.14.4、SQLite 3.46.1，临时数据库，两个并发调用各用独立连接。

```bash
python3 -B -m unittest discover -s tests/formal_migration -p test_ordered_entry.py -v
python3 -B -m unittest discover -s tests/formal_migration -p test_transition_entry.py -v
```

[有序日志与入口对照](../../tests/formal_migration/test_ordered_entry.py)共 15 项，[原入口对照](../../tests/formal_migration/test_transition_entry.py)共 11 项。

| 检查 | 观察点 |
|---|---|
| 同一登记并发排除与生效 | 一方成功，一方冲突，重开后只有一个处理结果。两种先后顺序另有定向用例 |
| 错配记录、另一日志中相同登记、重提后的旧排除 | 均不能解除当前等待，已确认的查询额度不变 |
| 写入者缺席、撤换、补登、日志缺行、写入被跳过 | 等待或拒绝推进，不能从缺项推出未生效 |
| 提交与新登记并发 | 登记先完成则旧提交失败，终态先完成则同任务登记失败 |
| 终态前新增共享槽位申请 | 旧材料失效，入口没有公布候选终态。排除该申请并复核后才确认，资金仍保留 |
| 再次核对结算 | 需要新的封闭记录及含终态的前态，结算后才释放占用。重复提交不新增分配 |

## 尚待验证

SQLite 提交在这里模拟受认可的最终记录。写入权限、时点、独立范围清单和最终处理均由夹具提供。对照只检查给定记录之间的关系，无法发现完全绕过日志的写入，也没有验证来源、主网最终性或跨后端协调。共享资金用标签表达，生效序列对照不能替代多任务资金重算。FM 参考轨迹与日志分开存放，内存候选和日志不提供联合崩溃恢复。

下一步可对照进程在登记后、最终处理后和投影公布前退出的恢复路径，检查同一业务键和代次能否在重启后保持一致。正式接入仍需独立提供范围、时钟、最终确认和持久化依据。现有 FM-S2、FM-S3 与主网入口均未切换。
