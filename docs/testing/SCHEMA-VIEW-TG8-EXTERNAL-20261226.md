# TG-8　外部 Schema 的解析依据与内层 CBOR

## 已实现行为

[Profile §3.2.1](../03-protocol/verification-profile-schema.md) 记录维护者本轮批准的精确选择和分层检查原则。以下 JSON 规则文件、命令行和状态名属于本地实现选择。现有 Profile、Schema 锁、Schema 文档和 Schema View 均未增加线上字段。

[Python 解析器](../../tools/verification_profile/external_schema.py)与 [Rust 对照实现](../../tools/verification_profile/rust/external_schema.rs)将调用方规则与输入中的导入上下文分开处理。输入中声明的别名先通过现有锁解析到 Schema 文档。解析器按文档 ID 和三段版本精确查找调用方的规则，再核对别名与载体。没有版本回退，也不执行来自输入的代码或远程补取定义。

[Profile 报告](../../scripts/report-profile-view.py)可以遍历四种方法的完整 Profile，在每个字段路径上报告规则选择和内部检查结果。外部包装按其 `schema_ref` 找到载荷定义。[Proof 静态槽位](SCHEMA-VIEW-TG8-PROOF-20261226.md)另按实际对应的字段类型核对，测试包装不能把验证器引用换成证明系统引用。Python 负责整份 Profile 的路径遍历，Rust 和 Python 分别检查每个选出的导入值。

## 使用与判读

从仓库根目录运行以下命令。

```bash
python3 -B scripts/report-profile-view.py --example PROOF_VERIFIED \
  --schema-rules tests/verification_profile/codec/external-rules-test.json
```

可将 `--example PROOF_VERIFIED` 换为 `--registration FILE`，传入 R8 注册信封。单独的 `--profile FILE` 没有锁和文档，报告 `NO_CONTEXT`。不提供 `--schema-rules` 时保留原报告入口。与 `--compare-registration` 联用时，外部规则检查针对主输入，两份引用的比较仍只覆盖声明和字节。

[独立测试表](../../tests/verification_profile/codec/external-rules-test.json)包含 19 个别名，仅用于仓库样例。每一项提供 `alias`、`id`、`version`、`representation`，版本按 Schema View 使用三个十进制字符串。相同 ID 和版本在表中只能出现一次。下例是为演示而构造的额外规则，未规定实际 DocBlock 内容必须是整数。

```json
[
  {
    "alias": "DocBlock",
    "id": "acl.schema.test-docblock@1",
    "version": ["1", "0", "0"],
    "representation": "OPAQUE_BSTR",
    "embedded_cbor": "uint"
  }
]
```

该规则要求外层字节串的内容恰为一个规范 CBOR 无符号整数。字段 `carrier_cbor_hex` 记录载体本身的 CBOR（含载体头）。例如字节串内容为 `0a` 时，载体编码为 `410a`，原外层 Schema View 仍为 `"0a"`，另给出的 `inner_view` 为 `"10"`。若改为非最短整数编码 `180a`，载体 `42180a` 仍可还原，内层检查拒绝。

| 条件 | 字段结果 | 整份外部检查的影响 |
|---|---|---|
| 找不到精确规则或声明别名缺失 | `MISSING_RULE` 或 `MISSING_ALIAS` | `INCOMPLETE` |
| ID 与版本命中，但别名或载体不相容 | `CONFLICT` | `REJECT` |
| 载体不合法 | `INVALID_CARRIER` | `REJECT` |
| 外部规则只要求载体 | `MATCH` 及 `NOT_DECLARED` | 只计入载体检查 |
| 明确要求当前未支持的内层类型 | `MATCH` 及 `UNSUPPORTED` | `INCOMPLETE` |
| 内层编码、类型或往返错误 | `MATCH` 及 `INVALID` | `REJECT` |
| 内层检查成功 | `MATCH` 及 `PASS` | 只计入相应类型的结构检查 |

明确拒绝优先于缺少其他规则。所有出现的导入都满足声明的检查时报告 `DECLARED_CHECKS_PASSED`。没有内层声明时不尝试解码，不能从这个结果推断内部语义。测试中给 Direct 原样输入单独提供上例规则，`round_trip` 和 `registration` 都为 `PASS`，`schema_resolution.status` 为 `REJECT`。这三个结果分别指编码、已有注册组件和外部规则。调用方须读取 JSON 判定，诊断命令正常输出只说明报告已生成。无效的规则文件在命令行配置阶段报错。

## 实际适用条件

- 现行 R8 导入上下文仅支持文档版本 `[1, 0, 0]`。其他合法版本在注册组件仍被拒绝，诊断报告 `UNSUPPORTED_CONTEXT`。损坏的上下文报告 `INVALID_CONTEXT`。独立表可同时给出多个版本，不能据此扩展 R8 的支持范围。
- 仅在 `OPAQUE_BSTR` 上支持一层显式 `embedded_cbor`。当前 12 种类型为 `bool`、`uint`、`int`、`instant`、`text`、`bytes`、`digest`、`semver`、`rational`、`time-range`、`version-range`、`text-set`。使用既有编解码器检查原生类型和从内层视图还原的字节。未知类型不会被降级为载体通过。
- 输入携带的锁不能独自证明来源、组件身份或授权。没有为 ResourceBounds 增加计量单位、预算推断或任何官方外部定义。一般往返性质仍由 [#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) 跟踪，SV-62、SV-118 维持 `PARTIAL`。

## 证据与兼容性

在修改前的 `51964b9`，只改锁条目的引用，移除记录字段、改成整数或增加额外字段，Python 和 Rust 的 R8 注册组件均接受。查找键只取 ID 与版本，旧实现跳过了引用原始形状的检查。现在先核对字段及类型，再构造查找键。上述三例均拒绝。这一变化影响所有共用该导入解析器的入口。摘要一致性门禁未启用。

[跨语言对照](../../scripts/check-external-schemas.py)共 149 个请求，按请求计数。四份原样输入的 99 处导入按字段出现次数统计，允许内容重复。测试表只声明现有载体，故这 99 处没有一处据此获得内部语义结论。

| 组别 | 请求数 | 内容 |
|---|---:|---|
| 原样输入 | 99 | Direct 19、Proof 23、Bounded 48、Audit 9 |
| 各类型正例 | 12 | 手写 CBOR 和预期内层 JSON 值 |
| 内层反例 | 15 | 类型不符、非规范编码、尾随内容、区间、集合与数值约束 |
| 同一字节串 | 2 | `820204` 表示数组 `[2,4]`，可作时间区间，作为有理数未既约 |
| 选择规则与配置错误 | 14 | 精确版本、缺失、歧义、声明冲突、未支持与非法配置 |
| 载体及输入边界 | 4 | 错误载体、缺别名、输入夹带规则、结构化版本引用 |
| 锁条目形状 | 3 | 上述三种错误引用 |

Linux x86_64，CPython 3.14.4，Rust 1.93.1。以下命令可复跑。跨语言脚本本轮复用了同一次编译的 Rust 程序。另复跑 344 个导入对照、278 条选择资产、287 条承诺绑定、367 条运行期向量。按接受或拒绝复核未停用的 70 条 R2 注册向量和 93 条 R3 引用向量。上述检查和 12 项定向单元测试均通过。

```bash
python3 -B scripts/check-external-schemas.py
python3 -B scripts/check-profile-imports.py
python3 -B -m unittest discover -s tests/verification_profile -p test_external_schema.py -v
python3 -B -m unittest discover -s tests/verification_profile -p test_encoding_objects.py -k profile_report -k proof_ -k import_evidence -k resource_roles -v
```
