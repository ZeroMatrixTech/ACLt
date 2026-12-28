# TG-8　MAP 日志事件与撤销清单对照

## 已实现行为

[Profile §3.6.3](../03-protocol/verification-profile-schema.md)记录维护者批准的范围。[只读报告](../../scripts/report-profile-view.py)在[发布、轮换与撤销核对](SCHEMA-VIEW-TG8-MAP-PUBLICATION-20261226.md)后增加可选的本地测试后端。重点是分别回答三个问题。

1. 快照里的每条事件能否在指定位置找到，内容是否一致？
2. 独立提供的早期检查点能否逐条还原为当前日志的前缀？
3. 送检历史是否漏掉指定范围内已知的撤销，覆盖依据能否延伸到评估时点？

**一组能区分这些判断的例子。** 在时点 4 发布、5 轮换、8 撤销指定版本，评估时点为 10。保留三条事件及正确的证明，只把送检历史的撤销列表改为空。前版在调用方声明历史齐全的条件下报告材料符合。本轮对照中，三条包含性检查和旧前缀检查仍相符。撤销清单缺少位置 2、事件引用 `6d` 的 `REVOKE`，报告在 `unmatched_events` 定位这一项，整体拒绝。补回该行后日志材料相符，版本撤销本身仍阻止新使用。

## 实际适用条件

本次实现选用单个 MAP 版本的线性测试日志。只读消费调用方另行提供的两个完整检查点和一个事件快照。未修改现有 R8 载体、历史向量或 FM-S2/FM-S3。下列接口仅供本地实验，不冻结线上表示。

- 首先沿用上一轮的输入。新增 `--map-log-basis` 给出独立的规范 CBOR 材料，`--map-frontier` 给出规范 CBOR 的 `EventFrontierSnapshot`。提供其中之一即启用核对，缺少另一侧时不能确认材料符合。两者都不提供时仍可运行原报告，原报告不含日志对照。每次只处理一个指定用途。
- 依据文件的 `adapter` 取 `aclt-test-map-log-v1`。其 `scope` 使用上一轮的网络、维护机构、MAP、注册快照、来源后端、检查点与评估时点字段，按原 JSON 视图的值编码。`current`、`previous` 各含非空文本 `id` 及有序数组 `entries`。两份记录在同一范围内。每行含完整的 `event`、`operation` 和 `record`，操作为 `PUBLISH`、`ROTATE`、`REVOKE`，记录使用上一轮相应字段的数据值。发布对象按 ID、版本和冻结字段对照。摘要不参与比较。
- 每个日志条目使用 `OTHER` 与 `OPAQUE_IMPORTED`，其 subject ID 为事件引用的十六进制文本，指向本次测试的 `NativeValue` 表示。首条无父项，之后各引用紧前一条。该线性顺序仅限测试后端。事件快照本身仍按事件引用编码排序，沿用 EF-1 至 EF-4a。日志后端须同时符合独立选择及 MAP 的后端 ID 和完整版本。
- `LogBinding` 中的检查点及各证明以测试专用的 R8 `NativeValue` 包装。检查点载荷给出 `adapter`、`checkpoint`、`previous`、`count` 和 `frontier_id`。每个证明给出 `checkpoint`、从 0 起的 `position` 和 `event_ref`，按快照事件顺序配对并对照独立日志中的完整事件。末端引用及数量单独核对，避免删掉一条事件和它的证明后仅凭余下事件通过。前缀对照包括事件和对应操作内容。核对送检清单时保留同值行的出现次数。
- `covered_through` 为独立依据所覆盖的截止时点，按十进制毫秒文本输入。必须覆盖到评估时点，不能从最后一条已见事件的时间推断。上轮 `history_complete` 仍须由调用方独立提供。缺少整份历史时保留未核实；提交的清单已知缺项时即使其余覆盖不足也拒绝。
- 只有独立依据中明确提供的 `test_finalized` 才用于测试检查点的本地判断。真表示调用方认可该测试检查点，假表示明确未确认，缺项表示未知。此值仅为测试前提。真实后端最终性 `finality`、来源认证均保持 `NOT_VERIFIED`。

报告见 `new_authorization.map_publication.log`。其中 `checks.inclusion`、`checks.consistency`、`checks.test_finality`、`checks.coverage` 和 `records` 分列。核对失败与未核实均阻止材料获得肯定判断。报告不签发授权或协议终态，不改写旧 Receipt、Decision 及 Registry。

## 证据位置与复跑

[实现](../../tools/verification_profile/map_log.py)与[测试构造](../../tests/verification_profile/test_map_log.py)使用 Linux x86_64、CPython 3.14.4。从分支根目录执行下列示例。各列依次为场景、事件包含、前缀一致、覆盖时点、撤销清单和新使用材料汇总。

```bash
python3 -B - <<'PY'
import runpy, tempfile
demo = runpy.run_path('tests/verification_profile/test_map_log.py')
for label, case, expected in demo['scenarios']():
    with tempfile.TemporaryDirectory() as output:
        result = demo['base']['cli'](case, output)['new_authorization']
    log = result['map_publication']['log']
    print(label, log['checks']['inclusion'], log['checks']['consistency'],
          log['checks']['coverage'], log['records']['revocations'], result['status'])
    assert result['status'] == expected
    assert log['finality'] == 'NOT_VERIFIED'
    assert not (result['authorization_granted'] or result['production_admission'])
PY
```

| 改变一项条件 | 结果 |
|---|---|
| 合成完整记录，事后正常撤销旧密钥 | 材料符合 |
| 交换证明 | 结构与数量检查通过，两项位置对应失败 |
| 旧前缀的操作人改变 | 一致性拒绝 |
| 历史漏掉版本撤销 | 清单对照拒绝 |
| 覆盖只到 9 或缺少覆盖依据 | 未核实 |
| 测试检查点明确未确认 | 拒绝 |
| 缺测试最终确认材料或旧前缀 | 未核实 |
| 日志后端版本错误 | 拒绝 |
| 记录齐全且目标版本已撤销 | 日志对照相符，新使用拒绝 |

定向复跑命令如下。

```bash
python3 -B -m unittest discover -s tests/verification_profile -p test_map_log.py
python3 -B -m unittest discover -s tests/verification_profile -p test_map_publication.py
python3 -B -m unittest discover -s tests/verification_profile -p test_authorization_evidence.py
python3 -B -m unittest discover -s tests/verification_profile -p test_object_evidence.py
python3 -B -m unittest discover -s tests/verification_profile -p test_external_schema.py
python3 -B -m unittest discover -s tests/verification_profile -p test_encoding_objects.py -k profile_report -k proof_ -k import_evidence -k resource_roles -k typed_schema_view -k type_evidence -k unfrozen_wire
python3 -B -m unittest discover -s tests/verification_profile -p test_references.py -k external_canonical_bytes_and_schema_type_checked -k wire_time_range_has_one_encoding
```

## 下一步

SV-119 仍为部分实现。正式 EF-6 需要 MAP 指定后端的确定性验证器和独立可信的最终确认、覆盖证据。EF-7 和 SV-100 仍需核查状态转换是否必须经过该后端。此次不能从本地测试推断签发者身份、日志真实完整、最新检查点唯一或主网准入。一般 Schema View 往返性质仍由 [#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) 跟踪。
