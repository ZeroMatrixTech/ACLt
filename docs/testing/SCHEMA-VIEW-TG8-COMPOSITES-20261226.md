# TG-8　事件、槽位类型和路径顺序的跨实现对照

本轮依据维护者在 [#213](https://github.com/ZeroMatrixTech/ACLt/issues/213#issuecomment-8079998588) 确认的五项原则及后续对[四个编码问题的答复](https://github.com/ZeroMatrixTech/ACLt/issues/213#issuecomment-8081112748)。现行要求见[规范 §3.4、§5.1、§13.0.1、§17.5B](../03-protocol/verification-profile-schema.md)。[首轮核对](SCHEMA-VIEW-TG8-20261226.md)与 [B1 的待定事项](PROFILE-ENCODING-B1-20261225.md#待冻结事项)保留当时的结果。SV-118 仍为 `PARTIAL`。

> 本文记录组合测试首轮结果。后续四种方法的完整 Profile 和注册对照见[方法与适用范围](SCHEMA-VIEW-TG8-METHODS-20261226.md)。

## 四项决定与可观察差异

| 维护者决定 | 可区分不同实现的输入 | 本轮结果 |
|---|---|---|
| 事件主体保留 `tag` 和 `id`，仅 `OPAQUE_IMPORTED` 另须 `schema_ref`，按 EF-4a 核对 | 用六个各自合法的主体逐一替换十类事件的主体 | 在事件双向投影和注册资产入口均接受 10 个匹配组合，拒绝 50 个错配组合。即使事件类型已知，删去 tag 仍被拒绝 |
| Manifest 路径通过 NFC 检查后按原文 UTF-8 字节严格升序 | `aa` 与 `b` 区分 CBOR 长度头排序。U+E000 与 U+10000 区分 UTF-16 码元排序 | 这两对均以前者在先。注册资产检查拒绝逆序和重复。投影逐项保留输入次序，未自行修正清单 |
| 槽位类型使用四种文本或仅含 `enum` 的对象 | Direct 模板的 `soundness_class` 声明为 `{"enum":["SOUND","SOUND_AND_COMPLETE"]}` | 修改前，两个基础模板入口均只读文本，无法读入该已发布样例。现在模板和绑定声明可以分别往返。裸文本 `ENUM` 仍被拒绝 |
| 枚举列表非空，成员为互不重复的 NFC 文本，保留原序 | 同时反转两边的声明、只反转一边、两边同时放入相同的重复成员 | 同时反转仍能还原各自字节。仅改一边时，现有 SV-06 检查拒绝不一致的声明。相同的错误列表在两侧分别被拒绝 |

## 支持域及兼容性

- Python 的 `object_codec.inspect/from_view` 与 Rust 的 `object-<类型>/view-object-<类型>` 在原 11 类 B1 对象外增加 `EventSubjectRef`、`CausalEventRecord`、`EventFrontierSnapshot`、`SlotDecl`、`ClaimTemplate`、`VerifiedClaimSpec`。原 `template` 和 `chain` 入口同样支持枚举声明。原始向量、字段名和四种简单类型的表示不变。
- 同一视图字符串 `"10"` 在 `PHASE_F_CALL` 的测试用 EventRef 下还原为字节 0x10，在 `ELIGIBILITY_SNAPSHOT` 下为文本。没有从内容猜类型。快照采用现有 `ReferencesFrontier` 类型表及带 `schema_ref`、`canonical_bytes`、`object_digest` 的结构化外部对象。旧注册实验中把整个 checkpoint 当作字节串的输入不属于该视图。旧入口和实验记录保留。
- 已知类型的空 map 从“未支持”转为“非法”。R8 的槽位类型从任意原生值收窄为上述两种表示，曾能穿过通用载体的非规范声明可能被拒绝。保留重复项仍是普通数组的默认行为，枚举成员及 Manifest 路径各有明确限制。
- 投影只处理所声明的结构。快照版本、因果关系和日志验证由各自规则负责。能还原外部载荷不说明其内容已获验证。模板及声明的编码检查也不负责核实实际绑定值是否满足相应谓词。没有使用摘要一致性作验收条件。

## 可复跑证据

在 Linux x86_64、CPython 3.14.4、Rust 1.93.1 上从仓库根目录运行，Python 保留断言。

```bash
python3 -B scripts/check-schema-view-coverage.py
python3 -B scripts/check-encoding-objects.py --schema-view-only
python3 -B -m unittest discover -s tests/verification_profile -p test_encoding_objects.py -v
python3 -B -m unittest discover -s tests/verification_profile -p test_codec.py -k view -k unknown_types -k declared_contract -v
python3 -B -m unittest discover -s tests/verification_profile -p test_selection.py -k manifest_paths -k event_subject -v
python3 -B scripts/check-profile-inventory.py
```

[组合测试](../../scripts/check-schema-view-coverage.py)共 1,754 个跨语言请求。一个请求只算一次，双向用例算两个请求。Python 与 Rust 共享声明表和输入。预期视图取自已发布的成对数据、手工补齐的两侧样例，或由测试按已知原生类型单独转换，没有用待测投影生成预期结果。

| 分组 | 请求数 | 内容 |
|---|---:|---|
| 原 11 类对象的结构变化 | 1,255 | 562 种字段有无组合和 37 个补充枚举取值各查双向，另有 55 个非法视图和 2 个同形字符串请求 |
| 事件、快照和路径 | 354 | 26 对正例、103 对反例，另有 96 个注册资产请求 |
| 槽位、模板、绑定与嵌套声明 | 145 | 39 对正例、28 对反例、10 个注册请求及一个非 NFC 视图 |

原 11 类正例的 19 条可选字段路径中，12 条从未出现，5 条从未省略。27 条数组或集合元素路径中，6 条没有元素样例。补齐后按每类对象分别组合可选字段，数组内只取一个代表位置。组合用于检验编码，未断言业务上会出现所有组合。未枚举任意嵌套深度、数组长度或外部 Schema。

[编码回归](../../scripts/check-encoding-objects.py)另查 224 个原固定对象向量、591 个原声明节点变体和 64 个 TG-8 定向请求。原空对象拒绝例仍拒绝，并增加失败分类检查。通过同一 Rust 二进制复跑 [选择资产](../../scripts/check-selection-assets.py) 与 [承诺绑定](../../scripts/check-commitment-bindings.py) 的 `run` 对照，分别为 278 条和 287 条。各组会复用同一输入，不能相加当作独立样本。

## 下一步

完整带 claim 的 Profile 仍受方法参数块及其外部类型限制。对[方法向量](../../tests/verification_profile/codec/method-matrix-vectors.json)的 `method-matrix` 入口另取六例，两端都接受四个 `valid-DIRECT_VERIFIED-*` 例，拒绝 `direct-signature-type` 的空对象，也都接受 `signature-semantics-not-established` 的字节串 `different opaque test signature`。现有测试载体只能区分对象和字节串，无法仅凭这一步确认 §7.1 要求的参数和返回值。

建议下一步先试验按 `verification_method` 选择已声明的参数块，分别报告字节往返和外部类型检查结果。对 `predicate_signature` 保留现有实验字节，在能够检查具体签名之前明确标出其语义未核实。该建议未作为新规范实施。本轮没有给其他数组增加排序约束，也未解决一般往返性质或关闭 #213。
