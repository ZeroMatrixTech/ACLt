# Profile B1：已冻结对象的规范编码与 Schema View

> 状态：本报告记录 [#206](https://github.com/ZeroMatrixTech/ACLt/issues/206)（B1，按计划卡修订 1）。范围是 SV-25、SV-42、SV-52、SV-118。这里的证据是有限向量上的 Python 与 Rust 对拍，不是全对象往返证明（[#213](https://github.com/ZeroMatrixTech/ACLt/issues/213)），也不改变 P0-1B 的状态。

## 结论

- 所有读取规范 CBOR 的入口都经过统一的 `codec.decode`，没有发现旁路解码。
- Profile v2 的集合、pair-array、`Rational`、`TimeRange`、`VersionRange` 与整数区间，现在在相关入口上统一检查。
- 11 类形状已冻结的对象有了 Schema View 投影和逆投影，Python 与 Rust 各写一份，只共用声明式类型表。
- 注册路径的 `TimeRange` 改为只接受 2 元数组，落实 R1 裁定 2。
- 登记：SV-25、SV-42、SV-52 由 partial 提升为 implemented，SV-118 仍为 partial。119 项 Type A 现为 65 implemented、32 partial、2 not implemented，另 20 项按 2026-11-19 的维护者决定停用。

## 覆盖矩阵

### 入口

“注入”指取该入口一份已发布的合法输入，只改变编码、不改变业务值，再要求两种语言都拒绝。共 12 种改法：非最短整数、非最短长度、不定长字符串、不定长数组、不定长 map、tag、float、null、低于 int64、非 NFC、map 乱序、map 重复键。每种改在首、中、末三个位置，另加尾随字节与截断。

| 入口（Rust 模式） | Python 模块 | `codec.decode` | Profile 容器检查 | 注入 |
|---|---|---|---|---|
| `template`、`claim`、`chain` 与原始类型 | `codec.py` | 原有 | 不含 Profile | 有 |
| `profile-digest`、`profile-decision`、`audit-profile` | `profile.py` | 原有 | 不检查，见“保留的行为” | 有 |
| `profile-l2` | `object_codec.py` | **新增入口** | **新增** | 有 |
| `validate_profile_cbor`（仅 Python） | `validator.py` | 原有 | **新增** | 单元测试 |
| `phase-r` | `registration.py` | 原有 | 类型表检查；`TimeRange` **改为只收数组** | 有 |
| `phase-r3`、`excluded-selection` | `references.py` | 原有 | 类型表检查 | 有 |
| `registration-rules`、`phase-r4` | `registration_rules.py` | 原有 | **新增** | 有 |
| `method-matrix`、`phase-r5`、`frozen-projection` | `method_rules.py` | 原有 | `method-matrix` 与 `phase-r5` 随共同规则**新增**；`frozen-projection` 不含 Profile | 有 |
| `registration-assets` | `selection.py` | 原有 | **新增** | 有 |
| `commitments` | `commitments.py` | 原有 | **新增** | 有 |
| `phase-i6`、`phase-f6` | `creation.py` | 原有 | 类型表检查 | 有 |
| `runtime-bindings` | `runtime_bindings.py` | 原有 | **新增** | 有 |
| `decision-replay` | `decision_replay.py` | 原有 | **新增** | 有 |
| `phase-d-candidate` | `phase_d_contract.py` | 原有 | 消费已核对的重放记录 | 未加，由 Phase D 自身的对拍覆盖 |

`phase_b.py`、`admission.py`、`deployment.py` 接收已解码的值，不读取 CBOR。`tools/formal_migration` 中的读取点同样调用 `codec.decode`，不在本卡的文件集内，没有改动。需要改动的入口为 7 处，低于计划卡的 15 处上限。

### 对象

| 对象 | SV-25 / SV-52 | SV-42 | Schema View（SV-118） |
|---|---|---|---|
| `VerificationProfile`（`REEXEC_AUDIT_ONLY`） | 有 | 有 | 有 |
| `VerificationProfile`（其余三种方法） | 有 | 有 | **未冻结**：claim 与参数块含未冻结类型 |
| `ProfileSelectionPolicy`、`ConformanceManifest`、`RegistrySnapshot`、`WeakeningEdge` | 有 | 有 | 有 |
| `ExcludedClaimsRegistry`、`MainnetAssuranceProfile` | 有 | 有 | 有 |
| `CreationValidationContext`、`PhaseIValidationRecord`、`AssumptionStateSnapshot` | 有 | 有 | 有 |
| `ReceiptIntent` | 有 | 有 | 有；`input_refs` 保持声明顺序（RI-2） |
| `ClaimTemplate`、claim 输入 | 有 | 有 | 沿用既有候选切片 |
| `EventFrontierSnapshot` | 有 | 有（EF-1 由既有规则检查） | **未冻结**：`EventSubjectRef` 的 union 线上形式 |

请求未冻结对象的 Schema View 会直接失败，不返回猜测的结果。

原始类型与容器覆盖 §17.3 全表：`uint`、`int`、`Rational`、`Digest`、`SemVer`、`VersionRange`、`Instant`、`TimeRange`、集合、有序 map，以及规范写明 key 的 pair-array（失败映射、混合权重、claim 绑定、注册快照条目、假设状态行、原因集合、模板槽位与译文）。

## 行为变化

### 新拒绝的输入

1. **注册路径的 map 形式 `TimeRange`**（`{start, end}`）。旧向量中 20 个正例因此不再被接受。
2. **Profile v2 内不规范的容器**：集合乱序或重复，pair-array 乱序或重复，未约分的 `Rational`，空的 `TimeRange` 或 `VersionRange`，越界的整数。此前部分入口只核对摘要和方法字段，会放过它们。

新检查先于部分业务规则执行，因此 Rust 有 21 条已发布负例的报错文字改变，例如从 SV-18 变为 SV-42。拒绝结论不变。

### 已发布向量的回归

改动前后各跑一遍 1,630 条已发布向量，Python 与 Rust 都比较判定和记录输出。只有旧注册向量文件中的 25 条改变，全部是从接受变为拒绝：20 个正例，加上 5 个因停用 SHA 比较而被接受的用例。其余的判定、摘要与输出没有变化。R1-010 的五个摘要（reason、closure、assurance_boundary、object、statement）没有触碰。

### 新旧 `TimeRange` 向量

`profile-registration-vectors.json` 逐字节未改，作为历史保留。等价的数组形式在 `profile-registration-array-vectors.json` 中，使用新的向量 ID（旧 ID 加 `--array-time-range`）。检查器核对每一对只差 `TimeRange` 的写法。换写法后 `profile_digest` 记录值随之改变，只有三种：

| 旧向量 | 旧 `profile_digest` | 新 `profile_digest` |
|---|---|---|
| `resolved-supersedes` | `3a70efadeda099a13bfc45675f4c10fd78e0692e166e3d362f2ee5aa1032c248` | `715c5310331a47cb30a32be5a981d6b3a847fabe1f21767d90f5274d9537199e` |
| `safe-revocation` | `929dd5a886e38cbb8c27e003326d34809e394569942803caf1a99029356ac8de` | `b512185929625026aa46cfff7715f18b656b5a84ceaf2afeec4e086e385b75be` |
| 其余 18 个正例 | `fdde636d88c8b2371d7973558867b0e97b88511de630993feb16d19789829d6e` | `f37574e3165dbdc0d9eb852c62cc09cffd3a65169715a947458e805e0b4eb547` |

其余 18 个为 `audit-registration`、`registration-does-not-use-evaluation-time`、`legacy-frontier`、`diamond-dag`、4 个 `state-*` 和 10 个 `kind-*`。

### 保留的行为

`profile-digest`、`profile-decision`、`audit-profile` 三个模式仍只做摘要与字段核对，不做容器检查，以保持已发布向量的判定。需要完整 L2 检查时使用 `profile-l2` 或 `validate_profile_cbor`。

## 对拍结果

`make test-claim-codec` 共 32,693 个跨语言用例，其中原有 29,766 个，新增 2,927 个：

| 组 | 用例 | 内容 |
|---|---:|---|
| `b1_vectors` | 345 | 固定向量 `encoding-b1-vectors.json`，60 正、285 负 |
| `b1_declared_nodes` | 813 | 11 类对象与四种方法 Profile 的声明节点，每个节点逐一改坏 |
| `b1_entry_injection` | 1,217 | 上表各入口的编码注入，Python 端并核对拒绝发生在解码器 |
| `b1_profile_entries` | 552 | 12 个消费 Profile 的入口，把其中的 Profile v2 改成不规范的容器或越界整数，两种语言都拒绝 |

原始类型与容器向量的字节由人工写出，不经过编码器。对象向量取自已发布的合法对象，期望的 Schema View 是冻结时由 Python 生成的，由 Rust 独立复核。

- §16 数量：VPCV-L 与 VPCV-AW 各要求不少于 12 条，均已超过。
- VPCV-AP（`ReceiptIntent`，不少于 8 条）：本次有 2 正、18 负；两种 Profile 选择的互斥等业务规则仍由既有创建向量覆盖。

## 待冻结事项

以下线上形式在规范中没有依据。实现没有自拟，需要维护者决定：

1. `EventSubjectRef` 的 tagged union 编码。它阻塞 `EventFrontierSnapshot` 的 Schema View。
2. `SlotDecl.value_type` 与 `VerifiedClaimSpec` 中类型字段的编码。它们阻塞带 claim 的 Profile。
3. 参数块字段的编码，包括 Direct 的 `predicate_signature`。
4. 不在 §3.2.1 固定表中的 import，例如 `EffectID`、`ResourceBounds`、`RetentionPolicyRef`、`DocBlock`、`VectorSetRef`、`DeploymentAdmissionGate`、`FailureReason`。目前以 bstr 承载，只用于测试。
5. `file_digests` 的“path 升序”按什么比较，规范没有写到字节级。现由 Manifest 规则检查。
6. 若干 `[T]` 字段是否要求排序或去重，规范没有说明。实现保持原序，不拒绝。

## 已知差异

`registry-digest-phase-r3` 与 `registry-digest-excluded-selection` 两条已发布用例，Python 接受而 Rust 拒绝。Rust 的排除项检查仍比较注册表引用中的摘要，Python 已按停用 SHA 的决定忽略它。这一差异在改动前的主线上就存在，不属于编码规则，本次没有修改。

## 复现

codec 要求 Unicode 16.0.0，对应 Python 3.14。

```bash
make test-claim-codec
make check-profile-inventory
python3 -B scripts/check-encoding-objects.py
python3 -B scripts/check-profile-registration.py
python3 -B -m unittest discover -s tests/verification_profile
```
