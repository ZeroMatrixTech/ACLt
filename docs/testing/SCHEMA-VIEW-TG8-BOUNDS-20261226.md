# TG-8　Profile v2 资源上界的类型与计量依据

## 已实现行为

维护者对 [#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) 的两项裁定见 [Profile §3.2.1](../03-protocol/verification-profile-schema.md)。同一份锁内共用 `ResourceBounds` 的外部定义，按字段确定约束对象。计量对象、单位、适用范围、比较规则不明时，超限判断保留为未核实。

在 [Profile 诊断](../../scripts/report-profile-view.py) 中，`resource_bounds` 按完整路径列出实际出现的资源声明。只传入独立 Profile 时，`carrier=NO_CONTEXT` 表示没有可检查的锁与文档。R8 信封中，`carrier=PASS` 表示通过相应的导入和载体检查。缺别名和损坏的上下文分别报告 `MISSING_ALIAS` 和 `INVALID_CONTEXT`。结构本身不合法的 Profile 在投影阶段停止。原有 `parameter_evidence` 和 `opaque_parameters` 仍只列方法、安全和活性参数。

| 规范位置 | 报告中的角色 | 四份 R8 原样输入 |
|---|---|---|
| §4.1 合约约束 | `TASK_CONTRACT` | 四份都有，载荷为 `opaque resource bounds` |
| §7.1 Direct | `DIRECT_PREDICATE` | Direct 一份，载荷为 `test-resource-bound` |
| §7.2 Proof | `PROOF_VERIFICATION` | Proof 一份，载荷为 `test-resource-bound` |
| §12 等价判定 | `EQUIVALENCE_DECIDER` | 四份均省略，定向测试另行加入 |

在每份 [R8 样例](../../tests/verification_profile/codec/commitment-bindings-vectors.json) 中，这些位置共用 `acl.schema.test-resourcebounds@1`，版本为 `[1, 0, 0]`，表示为 `OPAQUE_BSTR`。Direct 和 Proof 的合约值均与自身方法值不同。两种方法的测试值恰好相同，没有给出单位。当前诊断一律报告 `limit_exceeded=NOT_VERIFIED`，包括空字节串、相同字节串，以及内容恰好能解码为带 `gas_limit` 的对象的字节串。未实现外部计量解释器。

## 实际适用条件与兼容性

- [Python](../../tools/verification_profile/method_rules.py) 与 [Rust](../../tools/verification_profile/rust/method_rules.rs) 在 R7 `profile-refs` 和 `applicability-test`、R8 `registration`、R9 运行期入口复用已有的 [Constraints 和 Equivalence 类型声明](../../tools/verification_profile/rust/audit_types.json)。方法参数、合约约束与等价规则从同一份锁解析。等价判定器上界可省略，在场时检查类型。两个完整子对象的未知字段、缺少必填项、非法枚举或导入类型不符也会被拒绝。
- 以上只覆盖列出的组件。没有更改历史 R5 方法矩阵、单独 L2 容器检查、R8 的 TEST 候选输入或既有向量。可往返的输入仍可能因缺少导入依据而被注册组件拒绝。组件通过不授予注册、部署或运行资格，也不证明对任一具体输入都能在限额内完成。
- [Python 导入解析](../../tools/verification_profile/registration.py) 现在也检查 Schema 文档自身的三项版本成员类型。此修复对所有使用该解析器的别名生效。

## 对照与复跑

在本轮修改前的 `afe9a80`，四种方法分别把合约上界改为整数 1，或加入 `DECIDER_PREDICATE` 后把判定器上界设为整数 1。Python 和 Rust 的 R8 注册组件均接受这八例。删除锁中该别名和对应文档，Bounded 和 Audit 仍获通过，Direct 和 Proof 由已有方法参数检查拒绝。另一次对照中，仅把导入文档版本改为 `[true, 0, 0]`，Python 把布尔值与整数视为相等，四例均通过，Rust 四例均拒绝。

[导入对照](../../scripts/check-profile-imports.py) 共 168 个请求，含前轮 88 个。本轮新增 80 个，两端均按预期判定。

| 输入 | 请求数 | 结果 |
|---|---:|---|
| 四种方法 × 四个入口，补入不同的判定器上界 | 16 | 通过 |
| 分别将合约上界、判定器上界改为整数 | 32 | 拒绝 |
| 同步移除别名和导入文档 | 16 | 拒绝 |
| R8 合约和判定器用相同测试值或空串 | 8 | 通过载体检查 |
| R8 为同一别名加入第二份定义，或将文档主版本改为布尔值 | 8 | 拒绝 |

[组合检查](../../scripts/check-schema-view-coverage.py) 在四种方法各增加三组输入，分别使用空的判定器上界、错误的合约载体、错误的判定器载体。每组核对原生投影、反向投影和注册，共新增 36 个请求。预期视图由测试按已知样例类型构造。两套实现共用部分类型表和输入。

Linux x86_64，CPython 3.14.4，Rust 1.93.1。以下命令可在仓库根目录复跑。本轮跨语言脚本复用了同一次编译的 Rust 程序。每个请求只计一次。

```bash
python3 -B scripts/report-profile-view.py --example DIRECT_VERIFIED
python3 -B scripts/check-profile-imports.py
python3 -B scripts/check-schema-view-coverage.py
python3 -B scripts/check-encoding-objects.py --schema-view-only
python3 -B -m unittest discover -s tests/verification_profile -p test_encoding_objects.py -v
```

168 个导入请求、2,036 个组合请求、885 个编码请求及 13 项编码单元测试通过。同一 Rust 二进制另复跑 278 条选择资产、287 条承诺绑定、367 条运行期向量，按接受或拒绝复核 70 条未停用的 R2 注册向量。摘要一致性门禁未启用。

## 仍待核实

[ADR-0006 §5.1](../05-decisions/ADR-0006-rir-deterministic-wasm-core-subset.md) 的候选 RIR 执行上限包括 gas、内存页数、调用深度和输出字节数。[ADR-0009 §4](../05-decisions/ADR-0009-proof-verified-computation-statements.md) 的候选轨迹证书检查另谈从执行限额推导检查上界。[state3 实验](../../experiments/aclt-minimal-verifier-state3/src/bin/coordinator.rs) 的验证额度按实验单位扣减。这些材料均未给出四个位置通用的正式计量定义。没有据此换算或扣减任何预算。

后续若提供可解释的外部定义，需分别核对声明适用条件、对应的实际用量和比较规则。固定外部 ID、具体单位和数值不在本轮裁定内。SV-62、SV-118 仍为 `PARTIAL`，一般往返性质仍由 #213 跟踪。
