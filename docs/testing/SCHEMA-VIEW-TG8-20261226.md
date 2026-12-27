# TG-8　Schema View 类型依据与有限往返核对

本次按[维护者在 #213 的五条裁定](https://github.com/ZeroMatrixTech/ACLt/issues/213#issuecomment-8079998588)修订[规范 §17.5B、SV-118、VPR-49 和 VPCV-AW](../03-protocol/verification-profile-schema.md)。SV-118 仍为 `PARTIAL`。[B1 报告](PROFILE-ENCODING-B1-20261225.md)和原始向量保持原样。

> 本文记录首轮结果。后续四项编码裁定、新增对象和最新请求数见[组合与边界](SCHEMA-VIEW-TG8-COMPOSITES-20261226.md)。

## 支持域与结果

现有实现使用调用方选定的类型名、对象目录及递归字段声明。调用方可以从已知上下文取得类型名。对象无需新增类型字段，成功响应格式和 wire key 均未改变。两种实现均不从 JSON 字符串外观推断类型。

| 输入情形 | Python | Rust 行协议 |
|---|---|---|
| 未提供类型依据 | `MissingTypeEvidence`，如空类型名或 `None` | `missing Schema View type`，如 `view-`、`view-object-` 缺少类型名 |
| 类型名无对应实现，或 Profile 方法已知但不在当前投影范围 | `UnsupportedSchemaView` | `unknown kind`、`object has no frozen Schema View` 或 `unsupported Schema View method` |
| 支持的类型下，值违反规范 | `CodecError` | 具体的字段、类型、容器或编码错误 |

新增的两个异常都继承 `CodecError`，既有调用方仍可统一捕获。Rust 保留 `error` 字段。三个未支持的 Profile 方法是 `DIRECT_VERIFIED`、`PROOF_VERIFIED`、`REEXEC_BOUNDED`。识别到这些方法时停止投影，不对其余字段作合法性承诺。未声明的枚举值依然非法。缺少必填字段与缺少调用方类型依据是两种不同的错误。

## 为什么要带着类型比较

对视图值 `"10"`，三个不同的类型依据都能得到合法结果。

| 类型 | 规范 CBOR 十六进制 | 实际值 |
|---|---|---|
| `uint` | `0a` | 整数 10 |
| `bstr`（测试入口 `bytes`） | `4110` | 一字节 0x10 |
| `String`（测试入口 `text`） | `623130` | 两个字符 1 和 0 |

这组输入说明去掉类型依据后无法从这一份 JSON 值唯一还原三种编码。检查时用同一请求类型分别驱动两种实现。对规范 CBOR 直接比较字节。对 Schema View 递归比较数据值，忽略对象成员排列和无意义空白，保留数组次序、重复项及值类型。特别核对布尔值与数字不会因 Python 的普通相等比较而混同。没有要求生成唯一的 JSON 文本。

## 可复跑证据

环境为 Linux x86_64、CPython 3.14.4、Rust 1.93.1。以下命令从仓库根目录运行，保留断言。

```bash
python3 -B scripts/check-encoding-objects.py --schema-view-only
python3 -B -m unittest discover -s tests/verification_profile -p test_encoding_objects.py -v
python3 -B -m unittest discover -s tests/verification_profile -p test_codec.py -k view -k unknown_types -v
python3 -B scripts/check-profile-inventory.py
```

[跨实现对照](../../scripts/check-encoding-objects.py)共 875 个请求，含正反向与拒绝例。11 类 B1 对象各取原向量中的一组合法数据，另将视图的对象成员倒序并改变空白再逆投影。Python 和 Rust 分别与预期结果比较。原对象样例与类型目录在两端共用。

| 分组 | 数量 | 结果 |
|---|---:|---|
| B1 对象模式固定向量 | 224 | 符合原判定 |
| B1 对象模式声明节点变体 | 591 | 符合原判定 |
| TG-8 定向用例 | 60 | 40 成功、8 非法、3 依据不足、9 未支持 |

[对象测试](../../tests/verification_profile/test_encoding_objects.py) 8 项与[基础编码定向测试](../../tests/verification_profile/test_codec.py) 3 项通过。以下边界均限本次输入。

- **整数与复合值。** 覆盖 uint64 最大值、int64 最小值、既约与未约分的 Rational、VersionRange 的整数键 0/1 和可选上界，以及 JSON 重复键与非最短 CBOR。额外限制沿用声明，不为普通数组增加集合约束。
- **外部值与可选状态。** 在 B1 的 ReceiptIntent 例中省略 deadline，把 input_refs 依次设为三个不透明字节串 `ff`、`00`、`ff`。两端都保留顺序和重复项，显式 null 被拒绝。只验证现有载体可无损保存这些字节。没有加载任意外部 Schema，也没有验证这些字节是否表示有效的外部引用。
- **联合与未支持项。** 方法判别使用已声明的分支。没有给 EventSubjectRef、类型描述、参数块或未冻结的 import 指定通用表示。路径排序和字段额外约束仍以各自规范为准。

## 仍待核实

一般性结论仍需逐类型说明合法域、键映射和可逆条件，并对嵌套组合中的绑定、可选状态、分支可辨识性和外部解释给出依据。扩大支持范围时还需对相应实现做符合性核对。有限回放没有完成这些证明。当前报告不改变 [B1 待冻结事项](PROFILE-ENCODING-B1-20261225.md#待冻结事项)的登记，也不处理独立的 [#246 注册表引用差异](https://github.com/ZeroMatrixTech/ACLt/issues/246)。
