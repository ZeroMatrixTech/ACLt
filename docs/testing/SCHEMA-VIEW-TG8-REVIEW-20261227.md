# ACLt 阶段进展与 #213 审阅指南

2026-12-27 · 协议 v0.5 · [#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) 继续跟踪全域往返性质。

## 仓库进度

- **计算与复用**　[单机和多节点实验](../../experiments/README.md)已覆盖问答复核、分片派发和恢复。[M9 整数向量](../07-roadmap/distributed-job-contract.md#m9-整数向量的结果复用)可以在求解预算为零时接纳全部符合当前条件的已有结果。部分命中只为剩余求解预留预算。
- **要素记忆化**　[白皮书 1.0.3](../../study/element-memoization/README.md)保留封版。[补遗 §4 实验](../../study/element-memoization/experiments/section4/README.md)已经能在首个候选失败后继续搜索，分别记录采用差额和计入搜索的全账。主线保存了新生成的 20,000 个单循环样本的复跑结果，双层实验另列 1,794 个穷举和 2,000 个随机输入。原实验的输入仍未取得。以上是主线已有记录，本次没有重跑或修改这些实验。
- **验证与状态转换**　本分支从“能否读回原对象”追到“凭什么允许它改变状态”。先看 [Profile 规范](../03-protocol/verification-profile-schema.md)和[协议 §14](../03-protocol/protocol-spec.md#14-事件与证据)，再按下表选择对应的实现和对照。

## 四个容易混淆的判断

| 问题 | 一个能区分结论的例子 | 证据 |
|---|---|---|
| 能往返，是否就能注册 | JSON 字符串的外观不能决定它是文本还是字节串。先按类型还原，再检查方法要求。即使模板和绑定都删去验证器，Proof 仍缺少必需槽位。 | [类型依据](SCHEMA-VIEW-TG8-20261226.md) · [组合](SCHEMA-VIEW-TG8-COMPOSITES-20261226.md) · [四种方法](SCHEMA-VIEW-TG8-METHODS-20261226.md) · [Proof](SCHEMA-VIEW-TG8-PROOF-20261226.md) |
| 查到对象，是否就能使用 | 换成另一个实际存在的对象也可能与预期绑定冲突。即使内容一致，仍须按网络、角色、版本、用途和时点检查注册及授权材料。 | [19 个别名](SCHEMA-VIEW-TG8-TYPES-20261226.md) · [对象匹配](SCHEMA-VIEW-TG8-OBJECTS-20261226.md) · [授权条件](SCHEMA-VIEW-TG8-AUTHORIZATION-20261226.md) |
| 拒绝新使用，撤销事件是否还要写入 | 有权提交且已确认的版本撤销必须入账。同一次重放可以得到写入成功 `COMMITTED` 和新使用被拒 `REJECT`。仅找到发布事件仍须另查撤销覆盖。 | [发布与轮换](SCHEMA-VIEW-TG8-MAP-PUBLICATION-20261226.md) · [日志](SCHEMA-VIEW-TG8-MAP-LOG-20261226.md) · [隔离库](SCHEMA-VIEW-TG8-MAP-PROJECTION-20261226.md) |
| 历史重建成功，是否就能接管 | 旧入口可能已发出一笔尚未登记的申请。须核对独立留存、逐代对账、停用旧入口，再在同一后端事务内复核。仅凭超时或查不到记录，不能重新提出。 | [16 个操作](../02-architecture/transition-entry.md) · [最终排除](SCHEMA-VIEW-TG8-ORDERED-ENTRY-20261226.md) · [重启](SCHEMA-VIEW-TG8-ENTRY-RECOVERY-20261226.md) · [重建](SCHEMA-VIEW-TG8-ENTRY-REBUILD-20261226.md) · [留存](SCHEMA-VIEW-TG8-ENTRY-RETENTION-20261226.md) |

**接管前还有一个无法靠本地副本解决的问题。** 在[共同回退对照](SCHEMA-VIEW-TG8-ENTRY-RECOGNITION-20261226.md)中，固定相同的旧记录，保留独立的较新确认会得到 `CONFLICT`，缺少独立确认会得到 `UNVERIFIED`。如果连确认和评估时点都一起回退，比较仍会得到 `MATCH`。部署方还须提供独立、当前且适用于该操作的依据。

## 兼容与适用范围

- 在支持域内，规范 CBOR 逐字节还原，Schema View 保持类型解释与 JSON 数据值。完整 Profile v2 收紧了[Direct 接口声明](SCHEMA-VIEW-TG8-IMPORTS-20261226.md)及 Proof 检查。历史向量保留，旧阶段只检查载体的结果不能代替完整校验。
- [外部规则](SCHEMA-VIEW-TG8-EXTERNAL-20261226.md)按完整版本选择，区分非法、依据不足和未支持。15 类引用和标识符要求非空。无损保存不透明字节不能确认内部语义、[预算充足](SCHEMA-VIEW-TG8-BOUNDS-20261226.md)或来源真实性。
- MAP 使用隔离 SQLite 库。入口故障对照使用单机有序测试后端，未替换 FM-S2、FM-S3 的运行路径，未接入主网。独立来源、可信时点、真实日志最终性与跨后端协调仍需另行验证。[规则登记](../../schemas/verification-profile/inventory.json)保留 SV-118 的 `PARTIAL` 与 SV-100 的 `TYPE_B`。另见 [#246](https://github.com/ZeroMatrixTech/ACLt/issues/246) 跟踪的跨实现差异。

## 本次定向复跑

单机 x86_64，Python 3.14.4、rustc 1.93.1、SQLite 3.46.1。Schema View 覆盖、外部 Schema 和 Profile 导入三组分别核对 2,036、388、344 个请求，含预期拒绝项。另通过 B1 的 224 个向量、591 个声明节点与 TG-8 的 70 个类型视图检查。各组存在重叠。单元测试共 157 项通过，其中 Profile 87 项、状态入口 70 项。未运行全仓测试。

从仓库根目录执行，保留 Python 断言。

```bash
set -e
python3 -B scripts/check-schema-view-coverage.py
python3 -B scripts/check-external-schemas.py
python3 -B scripts/check-profile-imports.py
python3 -B scripts/check-encoding-objects.py --schema-view-only
for name in object_evidence external_schema authorization_evidence map_publication map_log map_projection; do
    python3 -B -m unittest discover -s tests/verification_profile -p "test_${name}.py"
done
python3 -B -m unittest discover -s tests/verification_profile -p test_encoding_objects.py \
    -k profile_report -k proof_ -k import_evidence -k resource_roles \
    -k typed_schema_view -k type_evidence -k unfrozen_wire
for name in recognition retention rebuild recovery ordered transition; do
    python3 -B -m unittest discover -s tests/formal_migration -p "test_${name}_entry.py"
done
```
