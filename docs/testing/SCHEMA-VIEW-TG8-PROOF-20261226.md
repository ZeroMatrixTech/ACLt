# TG-8　Proof 模板、静态引用与跨输入比较

采用 [inPac 对 #213 的两项裁定](https://github.com/ZeroMatrixTech/ACLt/issues/213#issuecomment-8081877224)。槽位及来源见 [Profile §5.2](../03-protocol/verification-profile-schema.md)，字段类型见同一规范 §7.2。此前 [Direct 编码与两项资源裁定](https://github.com/ZeroMatrixTech/ACLt/issues/213#issuecomment-8081786310)另有记录。

## 已实现行为

只核对两份输入声明是否一致，会遗漏两份声明都少了同一个槽位的情形。现在 [Python](../../tools/verification_profile/commitments.py) 和 [Rust](../../tools/verification_profile/rust/commitments.rs) 先将 Profile 与 §5.2 的要求核对，再按各入口能拿到的材料做比较。

| 入口 | 检查内容 | 未取得或未核实 |
|---|---|---|
| R8 `registration` | 六个必需槽位、类型和来源，四项静态引用与方法字段，独立传入的模板和注册快照 | 具体运行期绑定、外部对象身份 |
| R8 `claim-guard`（带 ClaimBinding） | 上述槽位和静态引用，模板与快照，具体绑定的键及静态值 | 证据链中的实际输出和证明，完整注册判定 |
| R9 `ROUND_TRANSITION_NO_SNAPSHOT`（Proof 样例） | Profile 内的模板 ID、槽位及其来源、类型、静态值和对应导入 | 未单独传入模板原件与具体绑定，未重做注册 |

R9 在输入结构检查时拒绝错误绑定，未执行状态提交。R8 测试专用 `NativeValue` 仍须由对应的测试 Schema 以 `NATIVE_CBOR` 声明。无论使用原测试包装还是字段自己的 Schema，引用都须符合其字段类型。四种外部类型在本批输入中仍使用不透明字节串。未采用从值的外观推断类型的规则。

## 哪些替换会被发现

在修改前的 `68f9efa`，以 `verifier_ref` 为例，Python 和 Rust 都放行了以下输入。

- 从模板、绑定声明和静态值中同时移除该槽位。有具体绑定时也将其移除。
- 将两份声明一同改为运行期取值，或把类型一同换成 `VERSION`。
- 保持载荷不变，在静态值和已有的具体值上都标记为 `SystemRef`。
- 在 R8 的 `claim-guard` 中把方法字段、静态值与具体值一同换成整数，或撤去 `VerifierRef` 导入。
- 在 R9 只替换方法字段或静态值。R8 注册已能拒绝这种单侧更改。

这些情况现已拒绝。编码往返与组件接受分开报告。例如 `verifier_ref` 引用了 `SystemRef`，载荷仍可逐字节还原，报告显示 `static_value=MATCH` 和 `static_schema=WRONG_SCHEMA`，注册组件拒绝。对应字段 Schema 与原 R8 测试包装分别显示 `FIELD_SCHEMA` 和 `TEST_NATIVE`。

### 仍能通过的例子

把验证器引用换为另一段合法字节，并把所有随输入提供的副本一起换掉。三个入口都可以通过。若只检查这份材料，缺少独立的原值用来发现变化。

[单份诊断与两份输入比较](../../scripts/report-profile-view.py)增加可选参数 `--compare-registration`。比较双方都须通过 R8 注册组件及投影往返，且是同一 Profile ID 和版本的 Proof 输入。输出逐项区分外部 Schema 声明（ID、版本、表示）和引用字节是否相同。单独比较方法引用，不比较整个 Profile。该功能不影响协议判定。两份输入的来源均由调用者掌握，工具不赋予其中任何一份权威性。

以下本地例子保持同一 Profile ID 和版本，在第二份材料里单独更换验证器引用及其静态副本。

```bash
python3 -B - <<'PROFILE_EXAMPLE' | python3 -B scripts/report-profile-view.py --example PROOF_VERIFIED --compare-registration /dev/stdin
import runpy, sys
d = runpy.run_path('scripts/check-profile-imports.py')
data = next(data for group, label, mode, data, expected in d['registration_cases']()
            if group == 'both-static' and label == 'PROOF_VERIFIED/verifier_ref')
sys.stdout.buffer.write(d['c'].encode(data))
PROFILE_EXAMPLE
```

本轮实测两份输入均通过。四个字段的 `same_schema_declaration` 均为真，只有 `verifier_ref` 的 `same_reference_bytes` 为假。另测四项各自只换 Schema ID 而不改变载荷，比较可指出是哪一个声明变化。所有情形均保留 `external_identity=NOT_VERIFIED`。

## 证据与复跑

[导入对照](../../scripts/check-profile-imports.py)共 344 个请求，含[前轮 168 个](SCHEMA-VIEW-TG8-BOUNDS-20261226.md)。新增 176 个 Proof 请求，Python 和 Rust 共用输入与部分类型声明，按预期结果逐端检查，一个请求只计一次。

| 变化 | 通过 | 拒绝 |
|---|---:|---:|
| 三个入口的原样输入 | 3 | 0 |
| 四项引用在三个入口中只改方法字段，或只改静态值 | 0 | 24 |
| 同步更换所有随附副本，仍使用合法类型 | 12 | 0 |
| 同步改用整数，或移除对应的导入定义 | 0 | 24 |
| 四个字段 × 四种外部 Schema × 三个入口 | 12 | 36 |
| 保留 NativeValue 别名，改掉测试包装表示 | 0 | 3 |
| 六槽位分别删除、改来源或改类型，相关副本一起改 | 0 | 54 |
| 有具体绑定时只改具体值，或只保留旧的具体值 | 0 | 8 |

Linux x86_64，CPython 3.14.4，Rust 1.93.1。以下命令在仓库根目录运行。本轮跨语言脚本复用了同一次编译的 Rust 程序。

```bash
python3 -B scripts/check-profile-imports.py
python3 -B scripts/check-schema-view-coverage.py
python3 -B -m unittest discover -s tests/verification_profile -p test_encoding_objects.py -k proof_ -k import_context -k import_evidence -v
python3 -B -m unittest discover -s tests/verification_profile -p test_commitments.py -k static_ -k binding_schema -k native_declarations -k template_mapping -k registration_all_methods -k version_range -k trusted_requires -v
```

344 个导入请求、2,036 个组合请求及 13 项定向单元测试通过。同一 Rust 二进制另复跑 287 条承诺绑定与 367 条运行期向量，均通过。比较工具首次测试使用的 `acl.vp.other` 不符合 Profile ID 语法，投影先行拒绝。换成合法的 `acl.vp.stats.alternate` 后，工具报告 `DIFFERENT_PROFILE`。本轮没有启用摘要一致性门禁。

## 适用边界

历史向量保留。依赖缺槽位、跨类型包装或部分 Proof Profile 通过上述入口的调用方须补全输入。未规定额外槽位的通用扩展政策，也未新增四项外部 Schema 的官方 ID。对两份同样改过的输入无法推断原始引用。外部对象身份、运行期出证依据以及全域往返仍待独立核实。SV-62、SV-118 维持 `PARTIAL`，[#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) 保持开放。
