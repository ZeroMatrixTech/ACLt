# TG-8　外部组件注册与新授权条件的只读核对

## 已实现行为

接续[对象核实裁定](https://github.com/ZeroMatrixTech/ACLt/issues/213#issuecomment-8082803290)和[有限对象对照](SCHEMA-VIEW-TG8-OBJECTS-20261226.md)。维护者随后批准的范围、字段角色和记录核对原则见 [Profile §3.6.1](../03-protocol/verification-profile-schema.md)。下列参数名与记录格式属于本地诊断接口，未修改线上对象、注册状态、旧向量或协议终态。

[Profile 报告](../../scripts/report-profile-view.py)可以对一个字段的一种拟议用途增加 `new_authorization`。它复用 R8 注册输入、已有的 Schema 规则和对象核对。调用方另行提供认可的 MAP、快照和外部材料。工具不会从输入中的自述建立信任。未启用新参数时沿用原报告。

| 结果 | 解释 |
|---|---|
| `MATERIALS_MATCH` | 这一次提出的材料在已检查的字段上相符 |
| `UNVERIFIED` | 缺少所需材料、撤销依据或适用的解释 |
| `REJECT` | 已知冲突、禁用、过期、撤销或材料格式非法。明确拒绝优先于其他缺项 |
| `NOT_RUN` | 例如无法读取主输入，尚未进入检查 |

**所有结果均不签发授权。** `authorization_granted` 和 `production_admission` 始终为假。来源认证和日志最终性为 `NOT_VERIFIED`。报告保留 MAP 列出的必需假设，未执行完整 MAP-8。命令退出成功仅表示已生成报告。

## 检查路径

1. **独立快照。** 对注册信封内的快照和调用方另行给出的快照分别按 §3.5 核对封闭类型、排序和唯一性。按快照 ID、版本和各项的对象种类、ID、版本、状态对照，即使两个快照同名同版本也要检查状态。Profile 和 MAP 分别查找，`REGISTERED` 或 `ACTIVE` 通过此项，未列入时保留未核实，`DEPRECATED` 和 `REVOKED` 拒绝新绑定。组件不写入 UVP 注册表。
2. **MAP。** 核对调用方提供的完整规范 CBOR、网络、发布者、MAP ID 和版本、日志后端及有效期。此入口只核对要求 `ENABLED` 的新用途，恰好一项对应 Profile 的能力须满足该条件。`AUDIT_ONLY` 与 `DISABLED` 均不能满足它。此处未判断审计用途是否可用。
3. **角色。** 这是单字段、单用途请求。调用方须独立给出 Profile ID、版本、方法、路径、角色、用途和组件 ID、完整版本。角色名称使用 MAP 字段名。列表角色有 `allowed_validator_refs`、`allowed_rpr_refs`、`required_conformance_refs`。单引用角色有 `log_backend_ref`、`execution_capability_contract_ref`、`assumption_verdict_reducer_ref`、`correlation_policy_ref`、`loss_budget_ref`。另支持相应 Profile 能力中的 `max_receipt_exposure_ref`。这些是定位方式，不表示某一实际字段可兼任所有角色。
4. **注册与用途记录。** `registrations` 与 `authorizations` 分列。每行都是针对本次请求提交的证据，不能把其他用途的记录混入后挑选一条。分别核对网络、MAP、发布者、快照、来源、检查点、评估时点、组件、有效期、状态、撤销信息，以及记录内容与独立预期、实取对象的逐字节一致性。用途记录另查 Profile、方法、路径、角色、用途及完整类型引用。沿用证据版本与签发者规则。两类记录的内容相互矛盾时也拒绝。
5. **判读。** `checks` 中分别保留原注册组件、声明规则、对象结果及具体字段。只有完整对象对照通过，材料才可能符合。时间均按给定毫秒时点检查，区间含起点、不含终点。组件注册状态使用 `REGISTERED` 或 `ACTIVE`，用途记录使用 `AUTHORIZED`，两者都要求明确的 `revoked=false`。没有记录、没有撤销信息或角色未支持时保留未核实。错误类型及未知字段拒绝，错误的命令行配置在读取时报告。

## 复跑与输入

从分支根目录可用以下命令运行一次合成对照。它在临时目录写入独立输入文件，调用真实命令行并输出结果。测试复用了 R8 里的对象和快照，在副本中把 MAP ID 改为快照列出的测试 ID，将目标能力设为 `ENABLED`，并给验证器单独的测试组件 ID。该构造只用于测试，不能作为实际部署的独立证据。

```bash
python3 -B - <<'PY'
import json, runpy, tempfile
demo = runpy.run_path('tests/verification_profile/test_authorization_evidence.py')
case = demo['fixture']()
print(json.dumps(case['context'], indent=2))
print(json.dumps(case['records'], indent=2))
with tempfile.TemporaryDirectory() as output:
    print(json.dumps(demo['cli'](case, output)['new_authorization'], indent=2))
PY
```

已有独立输入时可直接执行以下命令。R8 主信封使用 `--registration`，另外四个对象参数见[上一轮报告](SCHEMA-VIEW-TG8-OBJECTS-20261226.md)。`--assurance-profile` 与 `--registry-snapshot` 都只接收单个规范 CBOR 对象。

```bash
python3 -B scripts/report-profile-view.py --registration input.cbor \
  --schema-rules rules.json --expected-objects expected.json --observed-objects observed.json \
  --authorization-context context.json --assurance-profile map.cbor \
  --registry-snapshot snapshot.cbor --external-records records.json
```

`context.json` 中，`network_hex` 和 `issuer_hex` 使用小写十六进制。`map`、`snapshot`、`source`、`component` 和 `profile` 使用 ID 与三段版本，数值按 Schema View 采用十进制字符串。线上外部引用仍按原规范保留摘要记录。此处用 MAP 的 `log_backend_ref` 作为第一版支持的来源，`checkpoint` 是调用方指定的检查点名称。`evaluation_instant` 为显式时点。另有 `verification_method`、`path`、`role`、`purpose`。记录文件的两组数组及各字段的示例由上面第一条命令输出。

## 证据与局限

原 R8 Proof 的 `claim-guard` 可检查绑定结构，原 MAP 为 `acl.map.r8-test`，快照列出的是 `acl.map.test`，能力为 `DISABLED`。以下命令行对照使用 R8 Proof 注册输入和独立的测试材料，第一行沿用该原始 MAP，后八行使用合成副本。九组的原注册结果均为 `PASS`。

| 变化 | 新授权材料 |
|---|---|
| 原始 MAP，不在快照内且能力禁用 | REJECT |
| 合成记录全部符合 | MATERIALS_MATCH |
| 缺用途记录，或缺用途记录的撤销状态 | UNVERIFIED（两组） |
| 用途不同，或组件明确撤销 | REJECT（两组） |
| 评估时点等于有效期上界 | REJECT |
| 实取对象末字节变化，或检查点不符 | REJECT（两组） |

[实现](../../tools/verification_profile/authorization_evidence.py)和[测试](../../tests/verification_profile/test_authorization_evidence.py)使用 Linux x86_64、CPython 3.14.4。本轮为 Python 报告接入，13 项新增测试及 33 项原有定向回归通过。没有重跑物理机或增加 Rust 授权实现。

```bash
python3 -B -m unittest discover -s tests/verification_profile -p test_authorization_evidence.py
python3 -B -m unittest discover -s tests/verification_profile -p test_object_evidence.py
python3 -B -m unittest discover -s tests/verification_profile -p test_external_schema.py
python3 -B -m unittest discover -s tests/verification_profile -p test_encoding_objects.py \
  -k profile_report -k proof_ -k import_evidence -k resource_roles -k typed_schema_view -k type_evidence -k unfrozen_wire
```

[现有主网种子](../../registries/verification-profile/mainnet_assurance.disabled.seed.json)仍未注册。[FM-S3 的撤销事件](../../schemas/formal-migration/deployment-revocation.md)适用于冻结的非主网测试部署，不能替代官方 MAP 的授权依据。当前未核实记录是谁签发、是否来自真实检查点、是否最新或注册事件是否先于某份 Receipt。OQ-03、OQ-13 的发布权限及轮换、EF-6 和 EF-7 的日志证据仍须独立接入。SHA 一致性门禁未启用。SV-62、SV-118 维持部分实现，[#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) 保持开放。
