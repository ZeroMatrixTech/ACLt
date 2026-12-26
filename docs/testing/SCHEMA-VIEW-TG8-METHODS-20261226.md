# TG-8　四种 Profile 的编码往返与注册检查

[此前五项原则](https://github.com/ZeroMatrixTech/ACLt/issues/213#issuecomment-8079998588)和[四项补充裁定](https://github.com/ZeroMatrixTech/ACLt/issues/213#issuecomment-8081112748)给出了类型依据、组合规则和槽位类型表示。本轮在已有 R5 方法声明与 R8 注册样例上试验按 `verification_method` 选取参数块。方法参数中的外部类型继续采用现有测试载体。未将其定为通用协议表示。

> 本文记录固定 Direct 接口声明前的结果。后续裁定、当前报告字段和兼容范围见[接口声明与外部参数依据](SCHEMA-VIEW-TG8-IMPORTS-20261226.md)。

## 如何读单份输入的结果

从仓库根目录运行[诊断脚本](../../scripts/report-profile-view.py)。示例来自[承诺绑定向量](../../tests/verification_profile/codec/commitment-bindings-vectors.json)的 `method-registration-*` 正例。

```bash
python3 -B scripts/report-profile-view.py --example DIRECT_VERIFIED
```

也可以用 `--profile 文件路径` 指定独立 Profile 的规范 CBOR，或用 `--registration 文件路径` 指定 R8 注册信封的规范 CBOR。输入类型由命令行指定。脚本正常输出报告时退出码为 0，具体判定看各字段。

| 返回字段 | Direct 正例 | 含义 |
|---|---|---|
| `round_trip` | `PASS` | Profile 经 Schema View、JSON 序列化和逆投影后还原原规范 CBOR 字节 |
| `registration` | `PASS` | 同一注册信封通过现有 R8 组件检查。独立 Profile 缺少注册上下文，显示 `NO_CONTEXT` |
| `opaque_parameters` | `predicate_signature`、`resource_bound` | 列出实际出现的不透明方法、安全及活性参数路径与声明的外部类型 |
| `external_semantics` | `NOT_VERIFIED` | 未核实这些外部字节的内部含义，也未执行对应谓词 |

用 `different opaque test signature` 的字节替换 Direct 签名后，往返和注册仍通过。换成空对象则两项都拒绝。前一种变化保留了载体类型，后一种违反现有载体声明。仅凭前两项通过不能确认函数的输入、输出符合[规范 §7.1](../03-protocol/verification-profile-schema.md)。不能据此推导完整 SchemaValid、来源真实性或生产准入。

## 编码入口的变化

[Python](../../tools/verification_profile/object_codec.py) 和 [Rust](../../tools/verification_profile/rust/object_codec.rs) 都在遍历字段前读取方法。JSON 里方法字段位于最后也能选择对应声明。只按给定方法检查，不尝试其他分支。三种新增分支限 Profile v2，原有 Audit 入口保留。版本 1 的新增分支仍报告未支持。方法已知但参数和 claim 为空的旧测试片段，在完整 v2 对象入口报告非法。原有分阶段测试仍用各自入口。

| 方法 | 方法参数声明 | 额外字段要求 | 正例中不透明参数出现次数 |
|---|---|---|---:|
| `DIRECT_VERIFIED` | `DirectParamsR5` | 要求 claim，省略安全及活性参数 | 2 |
| `PROOF_VERIFIED` | `ProofParamsR5` | 要求 claim，省略安全及活性参数 | 5 |
| `REEXEC_BOUNDED` | `BoundedParamsR5` | 要求 claim、安全和活性参数，失败映射使用 `evidence_class` 且声明 `max_invalid_samples` | 5 |
| `REEXEC_AUDIT_ONLY` | `AuditParams` | 省略 claim、安全及活性参数 | 1 |

其余三种失败映射使用 `outcome`，不得带 `max_invalid_samples`。方法判别复用各实现现有的注册参数类型选择。结构测试没有放宽空声明或任意原生字段。历史向量及[上一轮报告](SCHEMA-VIEW-TG8-COMPOSITES-20261226.md)保持其原有结论和适用时间。

## 哪些错误只有注册检查能看出来

以下各取一个完整正例，只改变表中所列内容。两套实现均能往返修改后的 Profile，也都在注册时拒绝它。

| 方法 | 改动 | 实际拒绝原因 |
|---|---|---|
| Direct | `verifier_replication_min = 0` | 未达到至少一次的要求 |
| Proof | 首条失败记录的 `outcome` 改为 `ACCEPT` | 该值不属于 Proof 结果枚举，触发 SV-19 |
| Bounded | 正权重项的 `m` 改为 0 | 小于该样例声明的 Q，触发 SV-11 |
| Audit | 清空决策规则 | 缺少必需的 `EXECUTION_FAILED`，触发 SV-51 |

## 复跑与范围

环境为 Linux x86_64、CPython 3.14.4、Rust 1.93.1。以下命令使用相同检查入口，保留 Python 断言。

```bash
python3 -B scripts/check-schema-view-coverage.py
python3 -B scripts/check-encoding-objects.py --schema-view-only
python3 -B -m unittest discover -s tests/verification_profile -p test_encoding_objects.py -v
python3 -B -m unittest discover -s tests/verification_profile -p test_method_matrices.py -k variant_mismatch -k unfrozen_signature -k direct_declarations -k block_matrix -k failure_mapping_variants -v
python3 -B scripts/check-profile-inventory.py
```

- [组合对照](../../scripts/check-schema-view-coverage.py)本轮共 1,973 个请求，含前一轮的 1,754 个。本轮新增 73 个输入，每个检查正投影、以独立预期视图逆投影、同一信封的注册判定，共 219 个请求。预期视图从原生样例按已知基本类型单独生成，按 VersionRange 声明替换整数键。两个实现共用部分类型表及测试输入。
- 73 例中，4 个原样输入和 1 个更换不透明签名的输入通过两类检查。另有上表 4 例仅通过往返。其余 64 例两类检查都拒绝，包括 12 种交叉替换、逐一删去 29 个必填参数、20 次声明或失败字段切换、2 个混合权重键序或重复反例、1 个签名载体反例。
- [编码回归](../../scripts/check-encoding-objects.py)共 885 个请求，包含 224 个原固定对象向量、591 个原声明节点变体和 70 个 TG-8 请求。另以同一 Rust 二进制复跑 278 条选择资产和 287 条承诺绑定向量，按接受或拒绝复核 382 条方法矩阵向量。各组复用部分样例。摘要一致性停用。
- SV-118 保持 `PARTIAL`。下一步可用外部 Schema 或接口声明核实 `PredicateSignature` 的实际解释，保留现有字节作为历史实验输入。未验证任意外部 Schema 或一般组合上的往返性质，[#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) 仍开放。
