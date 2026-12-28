# TG-8　MAP 发布权限、单次轮换与撤销

## 已实现行为

[Profile §3.6.2](../03-protocol/verification-profile-schema.md)记录维护者本轮裁定，接续[上一轮注册与授权条件核对](SCHEMA-VIEW-TG8-AUTHORIZATION-20261226.md)。[Python 报告](../../scripts/report-profile-view.py)可在同一份新用途请求上复核一份注册历史。它将注册时的发布权与评估时的版本撤销状态分开。

例如，旧密钥在时点 4 登记 MAP，时点 5 切换到新密钥，时点 8 撤销旧密钥的后续发布权。时点 10 复核时，原发布仍可满足已检查条件。若时点 8 撤销的是该 MAP 版本，新使用被拒绝。若旧密钥失陷且影响时段未知，新使用保留未核实。

`new_authorization.map_publication.checks` 单列以下结果。各项的 `MATCH` 仅针对该项。

| 字段 | 核对内容 |
|---|---|
| `policy_scope`、`history_scope` | 部署方认可的范围、事件记录范围分别对照本次独立上下文 |
| `registered_scope`、`registered_map` | 登记内容先核对独立指定的网络、机构、MAP 引用与日志后端。 对照实取登记对象和独立选定 MAP 的 ID、完整版本及冻结内容。按 §3.3.3 排除说明文字，摘要只记录 |
| `publish_permission`、`scheduled_publisher` | 登记时操作授权有效，发布密钥符合切换安排 |
| `rotation`、`rotate_permission` | 轮换记录与认可安排一致，执行轮换者在切换时具有该权限 |
| `key_at_registration` | 发布密钥的撤销记录是否影响这次登记 |
| `version_at_evaluation` | 所给撤销记录是否阻止此版 MAP 的新使用。注册快照状态另外检查 |
| `revocations`（位于 `map_publication` 下） | 每条材料的权限、时间、适用对象及效果。无权撤销的记录会被拒绝，其效果保留未核实 |

明确冲突优先于其他缺项。外层仍检查独立快照、MAP 能力与窗口、组件角色、实际对象和用途记录。发布材料相符不会覆盖其他拒绝。所有场景均不写 Registry、不签发授权、不开放生产准入。未传入两个新增选项时保留原报告，不能据此推断做过发布检查。

## 实际适用条件

这是 [#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) 的本地诊断接口，沿用 R8 测试锁和类型。以下 JSON 字段与单项授权清单是本次实现选择，未规定新的线上编码、密钥算法或签署人数。使用上一轮的输入，额外提供以下两个文件。只提供一侧时，缺失侧保留未核实。

- 两侧都要与 `--authorization-context` 中的 `network_hex`、`issuer_hex`、`map`、`snapshot`、`source`、`checkpoint`、`evaluation_instant` 对应。整个文件作用于一个网络、一个机构和一个精确 MAP 版本。各时点为十进制字符串，使用显式输入，不读本机时钟。
- `--map-policy` 由部署方带外提供。`initial_key` 和操作人均使用非空 NFC 文本标识。`grants` 是该范围内完整的操作许可清单，每行指定 `actor`、`operation`（`PUBLISH`、`ROTATE` 或 `REVOKE`）及含起点、不含终点的 `validity_window`。只提供部分清单时应省略此字段，保留未核实。`rotation` 是认可的 `old`、`new`、`at` 或明确的空值 null。`history_complete` 表示调用方是否有依据认为所给历史覆盖本次范围至评估时点。此项为外部前提，工具无法证明材料齐全。
- `--map-history` 给出一条 `publication`，包含 `actor`、登记时点 `at` 和原登记 MAP 的规范 CBOR 十六进制 `map_cbor_hex`。已经发生的 `rotation` 另含执行人 `actor`，明确无轮换用 null。仅支持一次切换，切换时刻同时作为轮换操作时刻。空值与缺项不同。登记、轮换及撤销事件均不得晚于评估时点。
- 历史的 `revocations` 是针对本次范围的记录数组。每行含 `actor`、`at` 和唯一的撤销对象。对发布密钥给 `key`，对指定 MAP 给 `map`（ID 与完整版本）。密钥从撤销时点起不得发布。此前登记仅在明确 `impact=PROSPECTIVE` 时通过该项，`UNKNOWN` 或缺少影响说明时保留未核实。其他密钥的撤销不扩及本次发布密钥。此处只处理发布密钥的发布权，管理操作依赖独立授权清单。明确没有撤销事件用空数组，缺数组或缺覆盖依据不能据此放行。
- 输入文件格式错误、重复 JSON 键或不支持的字段会被拒绝。命令行配置错误可能在生成报告前退出。命令成功仅表示报告已生成，调用方应读取报告中的判断。

## 证据位置与复跑

在 Linux x86_64、CPython 3.14.4 下，以 [测试构造](../../tests/verification_profile/test_map_publication.py)和[只读实现](../../tools/verification_profile/map_publication.py)复跑。以下例子在临时目录构造输入并调用命令行。所有机构、密钥标识、时点和记录都是有限测试材料。同一合成样例的两把密钥都具有覆盖时点 5 的发布许可，因而能单独检验切换规则。

```bash
python3 -B - <<'PY'
import runpy, tempfile
demo = runpy.run_path('tests/verification_profile/test_map_publication.py')
for label, case, expected in demo['scenarios']():
    with tempfile.TemporaryDirectory() as output:
        report = demo['base']['cli'](case, output)
    result = report['new_authorization']
    detail = result['map_publication']
    print(label, detail['publisher'], detail['registered_at'], result['status'])
    assert result['status'] == expected
    assert not (result['authorization_granted'] or result['production_admission'] or detail['registry_write'])
PY
```

| 登记或变更 | 汇总结果 |
|---|---|
| 旧密钥在 4 登记，新密钥在 5 登记（两个独立样例） | MATERIALS_MATCH |
| 旧密钥在 5 登记，新密钥在 4 登记（两个独立样例） | REJECT |
| 只有发布权的旧密钥指定继任者 | REJECT |
| 发布后正常撤销旧密钥的后续发布权 | MATERIALS_MATCH |
| 旧密钥失陷时段未知 | UNVERIFIED |
| 撤销目标 MAP 版本 | REJECT |
| 缺撤销材料 | UNVERIFIED |

五组测试分别通过 14、13、12、13、8 项。覆盖同步替换两份 MAP、同名同版本但冻结字段不同、仅说明文字改变、缺操作依据、授权到期、检查点不符、撤销顺序和旧报告兼容等情形。

```bash
python3 -B -m unittest discover -s tests/verification_profile -p test_map_publication.py
python3 -B -m unittest discover -s tests/verification_profile -p test_authorization_evidence.py
python3 -B -m unittest discover -s tests/verification_profile -p test_object_evidence.py
python3 -B -m unittest discover -s tests/verification_profile -p test_external_schema.py
python3 -B -m unittest discover -s tests/verification_profile -p test_encoding_objects.py -k profile_report -k proof_ -k import_evidence -k resource_roles -k typed_schema_view -k type_evidence -k unfrozen_wire
```

## 下一步

OQ-03、OQ-13 仍需正式的发布与撤销凭据、机构变更与恢复流程。EF-6、EF-7 仍需独立核实检查点、事件包含、前后一致性与最终性。当前没有核实签名、来源、记录新鲜性、相对于具体 Receipt 的先后顺序或完整 MAP-8。没有改动主网种子、在线密钥、历史 Receipt 或 Decision。SV-117 保持部分实现。
