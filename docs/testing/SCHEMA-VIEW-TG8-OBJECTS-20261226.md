# TG-8　用独立材料核对外部引用与对象内容

## 已实现行为

[Profile §3.2.1](../03-protocol/verification-profile-schema.md) 记录维护者批准的对象定位、字段预期与有限内容核对三项原则。前序的[四项类型裁定](https://github.com/ZeroMatrixTech/ACLt/issues/213#issuecomment-8082618389)和[19 个导入别名](SCHEMA-VIEW-TG8-TYPES-20261226.md)规定了引用自身的最低要求。这里另行回答两个问题。字段的值与独立给定的预期是否一致？在给定材料中，这个引用下的完整内容是否与预期相同？

在原有 Proof 样例里，同时改动 `method_parameters.verifier_ref` 和对应的静态槽位，编码往返、R8 注册组件、原外部规则均通过。分别改动证据版本、签发者，或让验证器与证明系统使用相同引用字节，也得到这三个结果。现有材料能核对声明和副本，未提供字段应当指向哪个对象的独立依据。

[诊断工具](../../scripts/report-profile-view.py)新增单列 `object_resolution`。原有线上字段、注册结果和规则表的默认解释不变。只看这一列不能推断整份 Profile 是否合法。

| 独立材料 | 作用 |
|---|---|
| `--schema-rules` | 只有精确匹配的规则显式声明 `object_lookup` 时才定位对象。支持 `LOCATE_ONLY` 与 `EXACT_BYTES` |
| `--expected-objects` | 逐字段提供预期引用，可以另给预期对象的完整字节 |
| `--observed-objects` | 列出本次取得的对象及其引用条件。每行使用 `content_hex` 或 `file_key`，二者选一 |
| `--object-file KEY=FILE` | 明确指定要读取的原始文件。可重复使用不同的键。观测文件中的键不能自行指定路径 |

[Python 对象核对](../../tools/verification_profile/object_evidence.py)使用以下本地约定。它们没有增加线上编码或扩张 UVP 注册域。

- 四份测试 Profile 的 ID 和版本都是 `acl.vp.stats.audit`、`1.0.0`。预期表还按验证方法和完整字段路径区分，假设行另核对 `assumption_id`。同一物件可供多个字段使用，各字段仍须分别有适用的预期。
- 对象按别名、Schema ID、完整 Schema 版本和引用原始字节定位。`ref_hex` 表示引用内容，不含外层 CBOR 头。EvidenceRef 另带证据版本和签发者的完整类型引用，证据版本可以不同于 Schema 版本。签发者的引用需要适用的 Schema 依据，核对证据时无需强制取回签发者对象。
- Proof 的四项静态值是方法字段的副本。按字段类型核实包装及副本一致性后，以方法字段为定位入口。其他对象的自述不能添加定位规则。
- `LOCATE_ONLY` 仅查找材料。`EXACT_BYTES` 比较完整字节，包括前导或末尾零字节。完全相同的重复记录不会改变结果，矛盾记录不按先后次序取舍。没有内容时不推断对象不存在。
- `observed_rows` 用从零起的下标指出对应观测，报告不附对象内容。明确拒绝优先于其他字段尚未核实。没有声明定位且无独立绑定的字段不计入核对范围。原样例中的环境、故障域和地域标识不会自动触发查找。

## 有限示例

下列三个文件均为 UTF-8 JSON。假设 `rules.json` 只对测试验证器声明逐字节核对。

```json
[{"alias":"VerifierRef","id":"acl.schema.test-verifierref@1","version":["1","0","0"],"representation":"OPAQUE_BSTR","object_lookup":"EXACT_BYTES"}]
```

`expected.json` 由调用方独立提供。这里使用四字节示意内容，不能据此测试验证器程序的行为。

```json
[{
  "profile_id":"acl.vp.stats.audit","profile_version":["1","0","0"],
  "verification_method":"PROOF_VERIFIED","path":"method_parameters.verifier_ref",
  "reference":{"alias":"VerifierRef","id":"acl.schema.test-verifierref@1","version":["1","0","0"],"ref_hex":"7665726966696572"},
  "content_hex":"00ff0100"
}]
```

`observed.json` 给出本次观测。可用 `"content_hex":"00ff0100"` 替代 `"file_key":"verifier"`，这样可省略文件参数。

```json
[{
  "reference":{"alias":"VerifierRef","id":"acl.schema.test-verifierref@1","version":["1","0","0"],"ref_hex":"7665726966696572"},
  "file_key":"verifier"
}]
```

```bash
python3 -B scripts/report-profile-view.py --example PROOF_VERIFIED \
  --schema-rules rules.json --expected-objects expected.json \
  --observed-objects observed.json --object-file verifier=object.bin
```

文件内容为 `00 ff 01 00` 时，该字段可报告 `EXACT_MATCH`。仅提供上面一条规则时，其他别名仍缺规则，整份 `schema_resolution` 保持 `INCOMPLETE`。应分别读取报告各列。命令成功生成报告不表示各列通过。

## 实测结果与边界

下面六组命令行对照使用原测试规则表并仅对 VerifierRef 加入定位声明，均得到原注册组件 `PASS`。改引用的例子同步改了静态副本，两个不同的引用都能定位到内容相同的文件。

| 输入 | 对象核对 | 理由 |
|---|---|---|
| 原引用，文件与独立预期一致 | EXACT_MATCH | FULL_BYTES_EQUAL |
| 没有预期绑定 | INCOMPLETE | NO_EXPECTED_BINDING |
| 没有提交对象 | INCOMPLETE | NOT_SUPPLIED |
| 文件末字节从 00 改为 01 | REJECT | CONTENT_MISMATCH |
| 同步改用另一条已有观测的引用 | REJECT | UNEXPECTED_REFERENCE |
| 同一条件下两条观测内容不同 | REJECT | OBSERVATIONS_CONFLICT |

[对象测试](../../tests/verification_profile/test_object_evidence.py)另给 15 类引用全部显式配置测试定位规则。Direct 12、Proof 16、Bounded 41、Audit 7，共 76 个直接引用位置。四个 Proof 静态副本另查一致性。15 份人造材料覆盖这些位置，数量不表示部署中存在 15 个真实对象。还检查跨字段同字节、证据版本与签发者、观测次序、预期冲突和来源缺失。

[跨语言脚本](../../scripts/check-external-schemas.py)含 388 个请求，其中新增 30 个定位声明和 9 个配置与边界请求。Python 与 Rust 对照到规则解析、载体和内层检查为止。完整 Profile 遍历、对象材料与文件比较由 Python 完成。另复跑 344 个导入请求和 33 项定向单元测试。环境为 Linux x86_64、CPython 3.14.4、Rust 1.93.1。两组跨语言请求共用同一次编译的程序。

```bash
python3 -B scripts/check-external-schemas.py
python3 -B scripts/check-profile-imports.py
python3 -B -m unittest discover -s tests/verification_profile -p test_object_evidence.py -v
python3 -B -m unittest discover -s tests/verification_profile -p test_external_schema.py -v
python3 -B -m unittest discover -s tests/verification_profile -p test_encoding_objects.py \
  -k profile_report -k proof_ -k import_evidence -k resource_roles -k typed_schema_view -k type_evidence -k unfrozen_wire -v
```

**下一步。** 预期绑定的独立性、取得对象的来源和授权须由调用方及适用的外部机制提供。当前[主网种子](../../registries/verification-profile/mainnet_assurance.disabled.seed.json)未注册，未提供实际授权清单。工具不执行对象、不证明内容语义、不认证来源，也不据此授予主网资格。REF-6 与 §3.6 的外部组件注册及日志职责保持原范围。SV-62、SV-118 维持部分实现，一般往返性质仍由 [#213](https://github.com/ZeroMatrixTech/ACLt/issues/213) 跟踪。
