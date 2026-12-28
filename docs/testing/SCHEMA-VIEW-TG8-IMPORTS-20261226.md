# TG-8　Profile v2 的 Direct 接口声明与外部参数依据

[四种方法的初次对照](SCHEMA-VIEW-TG8-METHODS-20261226.md)发现，R5 可以保存任意签名字节。维护者随后批准 [§7.1](../03-protocol/verification-profile-schema.md) 的唯一接口声明编码。完整 Direct Profile v2 要求 58 字节的 ASCII 声明。该规则只检查写入 Profile 的声明，未执行谓词，也未确认其实现、参数来源或结果可靠性。

> 本文保留最初 88 个对照请求的结果。后续两项裁定、更新后的计数和兼容范围见[资源上界的类型与计量依据](SCHEMA-VIEW-TG8-BOUNDS-20261226.md)。

## 从 13 个位置追查到 12 个类型

下表只计四个 `method-registration-*` 正例中实际出现的方法、安全与活性参数。[注册样例](../../tests/verification_profile/codec/commitment-bindings-vectors.json)的 Schema 文档均只声明 `OPAQUE_BSTR`。其中两个别名有 §3.2.1 固定 ID，另外 11 处使用测试 ID。`ResourceBounds` 出现两次。Direct 接口字节已有单独的规范依据，余下 12 处仍按不透明载荷处理。

| 方法 | 字段 | 声明的类型 | 另有何种依据 |
|---|---|---|---|
| Direct | predicate_signature | PredicateSignature | §7.1 检查完整声明字节。原 R5 和 R8 测试信封仍携带原 import |
| Direct | resource_bound | ResourceBounds | 仅有测试载体 |
| Proof | proof_system_ref | SystemRef | SV-44 对照同名静态槽位 |
| Proof | public_params_ref | ParamsRef | SV-44 对照 `params_ref` |
| Proof | statement_binding_rule | BindingRuleRef | SV-44 对照同名静态槽位 |
| Proof | verifier_ref | VerifierRef | SV-44 对照同名静态槽位 |
| Proof | verification_cost_bound | ResourceBounds | 仅有测试载体 |
| Bounded | population_definition | PopulationDefRef | SV-81 有快照时对照快照和运行合约的 `population_definition_ref` |
| Bounded | snapshot_schema_ref | SchemaRef | SV-81 有快照时对照快照和运行合约的同名字段 |
| Bounded | randomness_commitment | CommitmentSchemeRef | SV-81 有快照时对照运行合约的 `randomness_rule_ref`，快照中的方案和参数另查 |
| Bounded | calibration_dataset_ref | DatasetRef | 固定 ID `acl.schema.dataset-ref@1` |
| Bounded | calibration_environment | EnvironmentClassID | 固定 ID `acl.schema.environment-class-id@1` |
| Audit | evidence_retention | RetentionPolicyRef | 仅有测试载体 |

固定 ID 约束引用指向哪项声明，跨对象一致性检查各处的值是否相符。两者都不能独自解释载荷的内部含义。SV-47 检查的是校准假设的引用和角色，不从中推导数据集内容或环境等价。

## 哪些变化会被发现

[外部参数对照](../../scripts/check-profile-imports.py)逐例检查 Python 和 Rust 的独立结果。总计 88 个请求。

- **R8 注册共 73 例。** 四个正例通过。对每处参数分别换成空对象、修改文档别名、同时移除 lock 条目和文档，共 39 例均被拒绝。保持别名与版本不变，同时更换 lock 引用、文档引用及文档内容中的 Schema ID 时，两个固定 ID 被拒绝，其余 11 例仍通过。允许替换只说明这些测试入口没有固定相应的 ID。
- **同为字节串时。** 13 次单独替换中，Direct 签名触发 SV-04，四个 Proof 引用触发 SV-44，另外八处注册通过。再把四个 Proof 静态绑定各自改成相同的新值，四例通过。以上 17 例计入前述 73 例。新值通过不说明它对应真实的外部组件。
- **R9 Bounded 共 13 例。** 由[已有生成器](../../scripts/check-runtime-bindings.py)构造冻结和冻结前两份基准。仅改 Profile 中三个引用之一，冻结前的三例通过，冻结时的三例均返回 SV-81。同步修改运行合约，仍保留旧快照中的总体或 Schema 引用，两例仍返回 SV-81。全部对应引用一致后三例通过。这里检查 `accepted` 和 `failure_rule`，返回结构化结果本身不等于操作获准。

- **R9 Direct 共 2 例。** 无快照转换的原样输入获准，声明末尾增加一个空格后在结构检查阶段拒绝。首次复跑时 Python 将 SV-04 覆盖为通用输入错误，Rust 返回 SV-04。现已让 Python 保留原有的具体规则诊断，两端均报告 SV-04。依赖 Python 原通用错误文字的调用方须留意变化。

## 诊断与兼容性

`scripts/report-profile-view.py` 支持 `--profile` 独立 CBOR、`--registration` R8 注册信封，或下列发布样例。输出各项单列，脚本正常生成报告的退出码不代表注册成功。

- `signature_declaration` 仅针对 Direct v2，区分声明匹配和无效。投影成功时，`parameter_evidence` 分列规范固定 ID、实际文档 ID、版本、载体及可查的 Proof 静态绑定。R8 信封中的测试 Schema ID 不代表官方注册。
- `NO_CONTEXT` 表示仅给出了独立 Profile，`INVALID_CONTEXT` 表示导入上下文未通过检查，`MISSING_ALIAS` 表示该上下文中缺少所需别名。静态值相符只记为 `MATCH`。没有产生新的协议状态。外部语义仍标为 `NOT_VERIFIED`。
- 完整 Profile 入口、Schema View 两个方向和注册均拒绝其他签名字节。原 R5 `method-matrix` 保留载体实验。旧的 `signature-semantics-not-established` 样例在此入口仍通过。只查已出现字段的 `profile-l2` 仍可读取以空参数块测试容器的旧样例，不能代替完整校验。

## 复跑记录

Linux x86_64、CPython 3.14.4、Rust 1.93.1。以下命令使用本轮的检查入口。

```bash
python3 -B scripts/report-profile-view.py --example DIRECT_VERIFIED
python3 -B scripts/report-profile-view.py --example PROOF_VERIFIED
python3 -B scripts/check-profile-imports.py
python3 -B scripts/check-schema-view-coverage.py
python3 -B scripts/check-encoding-objects.py --schema-view-only
python3 -B -m unittest discover -s tests/verification_profile -p test_encoding_objects.py -v
python3 -B -m unittest discover -s tests/verification_profile -p test_method_matrices.py -k unfrozen_signature -k direct_declarations -k variant_mismatch -v
python3 -B -m unittest discover -s tests/verification_profile -p test_commitments.py -k native_declarations -k binding_schema -k static_values -k static_payload -k registration_all_methods -v
```

[组合测试](../../scripts/check-schema-view-coverage.py)共 2,000 个请求，含八种错误签名、R5 历史行为以及完整 Profile 的正反向检查。[编码回归](../../scripts/check-encoding-objects.py)共 885 个请求。另复跑 278 条选择资产、287 条承诺绑定，按接受或拒绝复核 382 条方法矩阵，复跑 367 条运行期向量。20 项定向单元测试通过。历史记录保留，摘要一致性停用。

本轮初次复跑旧槽位测试时，`true` 与 `1` 在类型校验阶段已被拒绝，未到原测试期望的 SV-06。保留两者编码不同的断言，并用各自合法但顺序不同的枚举单独验证 SV-06。未扩大槽位合法域。

下一步优先追查两处 `ResourceBounds` 是否有足够的外部 Schema 依据。不能仅从别名相同推断两个费用或资源限制应相等。SV-118 和 SV-62 均保留 `PARTIAL`，[#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) 仍开放。
