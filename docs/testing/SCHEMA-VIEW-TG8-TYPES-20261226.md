# TG-8　Profile v2 的 19 个导入别名与检查范围

本轮依据[外部解析裁定](https://github.com/ZeroMatrixTech/ACLt/issues/213#issuecomment-8082283647)及维护者随后批准的非空要求、ID 选择、DV-5 和单项上界比较，更新 [Profile §3.2.1 与 §7.1](../03-protocol/verification-profile-schema.md)。这 19 个别名来自四份 R8 Profile。其他协议对象有各自的导入清单。

## 已实现行为

下表按字段出现次数计数。[原解析实验](SCHEMA-VIEW-TG8-EXTERNAL-20261226.md)的 99 处导入沿用原样输入。Proof 的四项静态值按解包后的字段类型计数。独立规则须与锁中的 ID、完整版本、别名和载体相符，见[类型检查表](../../tools/verification_profile/rust/object_types.json)。

| 别名 | 原样出现 | 使用位置与当前检查 |
|---|---:|---|
| EvidenceRef | 11 | 假设的证据引用，固定 ID，非空 |
| EvidenceIssuerRef | 11 | 证据签发者，固定 ID，非空 |
| ChannelRef | 11 | 撤销渠道，固定 ID，非空 |
| DatasetRef | 1 | 活性校准数据集，固定 ID，非空 |
| EnvironmentClassID | 12 | 适用域与校准环境，固定 ID，非空 |
| FaultDomainID | 11 | 故障域数组成员，固定 ID，非空 |
| RegionID | 11 | 地域数组成员，固定 ID，非空 |
| SystemRef | 2 | Proof 证明系统及静态值，非空 |
| ParamsRef | 2 | Proof 公共参数及静态值，非空 |
| BindingRuleRef | 2 | Proof 语句绑定规则及静态值，非空 |
| VerifierRef | 2 | Proof 验证器及静态值，非空 |
| PopulationDefRef | 1 | Bounded 总体定义，非空 |
| SchemaRef | 1 | Bounded 快照结构，非空 |
| CommitmentSchemeRef | 1 | Bounded 随机性承诺方案，非空 |
| RetentionPolicyRef | 1 | Audit 留存策略，非空 |
| PredicateSignature | 1 | §7.1 的 58 个接口声明字节 |
| DocBlock | 4 | 说明文档，Direct 可按 DV-5 检查风险记录 |
| ResourceBounds | 6 | 合约和方法上界，等价判定器可选。原样数据没有计量依据 |
| NativeValue | 8 | R8 测试适配，要求专用别名、ID 与原生 CBOR 表示相符 |

前 7 种的 ID 由规范固定。接下来 11 种由独立规则与锁选定，测试样例的名称不约束其他定义。最后一项仅限测试。R8 导入上下文仍限版本 `1.0.0`。引用非空不表明被引用对象存在，也不核实签发者、授权或对象身份。数组保留原序和重复项。

## 如何判断文档是否记录了风险

[Profile 报告](../../scripts/report-profile-view.py)单列 `dv5_risk_record`。Direct 的 `verifier_replication_min` 为 1 时，只有独立的 DocBlock 规则显式指定 `"embedded_cbor":"risk-records"` 才按风险记录解释。其内层是按规范 CBOR 编码字节排序、无重复的文本集合。精确包含 `EXC-IMPL-VALIDATOR` 时为 `PASS`，内层非法或明确缺项时为 `REJECT`，并使外部检查拒绝。普通文档、普通 `text-set` 或缺乏规则均为 `NOT_VERIFIED`。其他方法或非单验证器条件为 `NOT_APPLICABLE`。即使 DV-5 不适用，已声明的内层结构仍须合法。

四份原样输入中的 Direct 文档只给出不透明字节串。排除项清单含有同名条目，DV-5 仍未核实。用明确的风险集合替换该文档，分别放入所需条目和空集合，实跑命令行得到 `PASS`、`REJECT`。两份的编码往返和原有注册组件均通过。

## 如何比较单项上界

沿用[上界的四种角色](SCHEMA-VIEW-TG8-BOUNDS-20261226.md)。下列 JSON 是本地诊断接口示例，使用测试 ID 和示意单位。调用方的 `--schema-rules` 数组中可以包含以下一项。由于同一锁内共用一个定义，所有出现的 ResourceBounds 都须有规范 CBOR 无符号整数内层。只有给出计量条件的位置才能比较。

```json
{
  "alias": "ResourceBounds",
  "id": "acl.schema.test-resourcebounds@1",
  "version": ["1","0","0"],
  "representation": "OPAQUE_BSTR",
  "embedded_cbor": "uint",
  "limits": {
    "method_parameters.resource_bound": {
      "metric": "work", "unit": "steps", "scope": "example", "inclusive": true
    }
  }
}
```

调用方另用 `--resource-usage` 传入当前输入的观测。整数沿用 Schema View 十进制字符串。字段路径区分约束对象，`metric` 标明所计量的量。

```json
{
  "method_parameters.resource_bound": {
    "id": "acl.schema.test-resourcebounds@1", "version": ["1","0","0"],
    "metric": "work", "unit": "steps", "scope": "example", "used": "10"
  }
}
```

`resource_bounds` 中的 `limit_exceeded` 按路径报告。上界与本次用量同为 10，`inclusive=true` 得到 `NO`，`false` 得到 `YES`。缺少已验证的上界、缺本次用量、ID 或完整版本不同、计量对象、单位或适用范围不相符时均为 `NOT_VERIFIED`，另给出原因。格式错误的配置单独报错。观测由调用方提供，工具不验证采集来源，不换算单位或抵扣，也不从一次结果推断未来执行必然完成。

[Python](../../tools/verification_profile/external_schema.py)与 [Rust](../../tools/verification_profile/rust/external_schema.rs)分别核对单个导入、规则格式和内层结构。Python 汇总完整字段路径、DV-5 的触发条件和用量比较。资源是否超限、外部规则是否满足、原注册组件结果与编码往返各自独立。报告中的 `DECLARED_CHECKS_PASSED` 只涵盖已声明的检查。

## 证据与兼容影响

在 Linux x86_64、CPython 3.14.4、Rust 1.93.1 上，用本地前版程序对照 15 种空字节串。原 Python 注册入口放行全部 15 例，旧 Rust 的注册、Profile L2、CBOR 投影、JSON 还原四个入口共放行 60 次。Proof 同步改变对应静态绑定，避免只触发值不一致。更新后两端均拒绝这 60 例，并保留对应非空二进制 `00ff`。既有原始向量未改。

[跨语言对照](../../scripts/check-external-schemas.py)按请求计数，共 349 个。此前 149 个仍保留。新增 120 个 Profile 入口请求、30 个单引用请求、3 个其他载体请求、10 个风险记录请求、7 个计量规则请求、22 个独立 ID 请求、8 个固定或测试专用 ID 请求。原 R5 方法实验中的接口声明仍仅作载体检查。首次组合回归发现共用检查提前拒绝了 `signature-semantics-not-established`，修正后将该声明检查保留在完整 Profile 和独立导入解析入口。

```bash
python3 -B scripts/report-profile-view.py --example DIRECT_VERIFIED \
  --schema-rules tests/verification_profile/codec/external-rules-test.json
python3 -B scripts/check-external-schemas.py
python3 -B scripts/check-schema-view-coverage.py
python3 -B scripts/check-encoding-objects.py --schema-view-only
python3 -B scripts/check-profile-imports.py
python3 -B -m unittest discover -s tests/verification_profile -p test_external_schema.py -v
python3 -B -m unittest discover -s tests/verification_profile -p test_encoding_objects.py \
  -k profile_report -k proof_ -k import_evidence -k resource_roles -k typed_schema_view -k type_evidence -k unfrozen_wire -v
```

本轮复用同一次编译的 Rust 程序。单元测试覆盖条件触发、错误记录、四个资源角色、零和 uint 最大值、计量条件不符以及不可从任意整数推断预算等边界。下一步须按具体外部定义补充可复核的实际对象、风险记录和计量依据。一般往返性质仍由 [#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) 跟踪，SV-62、SV-118 维持部分实现。
