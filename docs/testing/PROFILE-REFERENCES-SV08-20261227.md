# SV-08 排除项注册表引用的跨实现对照

2026-12-27 · [#246](https://github.com/ZeroMatrixTech/ACLt/issues/246) · 单机 x86_64，Python 3.14.4，rustc 1.93.1。修复前基线为合入 #250 的 `b8041f2`。

## 两个入口的判定

对同一份[历史向量](../../tests/verification_profile/codec/profile-references-vectors.json)逐条调用两端。下表两例只改动了注册表头部的摘要记录。

| 向量 ID | 修复前 Python | 修复前 Rust | 修复后 Python / Rust |
| --- | --- | --- | --- |
| `registry-digest-phase-r3` | 接受 | SV-08 身份不符 | 接受 / 接受 |
| `registry-digest-excluded-selection` | 接受 | SV-08 身份不符 | 接受 / 接受 |

[Python](../../tools/verification_profile/references.py) 已按业务身份比较。[Rust](../../tools/verification_profile/rust/registration.rs) 原先比较整个引用，现在使用已有的 `same_reference`。引用先通过字段和类型检查，再按注册表 ID 与完整版本核对，快照仍须包含匹配的注册表条目。按[开发政策 §2](../development-policy.md)保留摘要记录，未核实来源真实性、摘要绑定或注册授权。

## 反例与兼容影响

[双语言对照](../../scripts/check-profile-references.py)保留 [R3 历史报告](PROFILE-REFERENCES-R3-20261108.md)和 [B1 差异记录](PROFILE-ENCODING-B1-20261225.md#已知差异)。原 104 条向量中，11 条历史拒绝预期已停用。现在仍把这些输入送入两端，按对应入口的基线核对业务结果。报告中 `historical_positive` 记录原来的 12 条正例，`positive` 记录现行预期下的 23 条正例。

| 入口 | 原向量接受 | 原向量拒绝 | 另加的结构反例拒绝 |
| --- | ---: | ---: | ---: |
| `phase-r3` | 18 | 53 | 3 |
| `excluded-selection` | 5 | 28 | 3 |

两个入口各核对 20 条具体拒绝原因。缺少任一基线排除项的 14 例触发 SV-07。引用 ID 或版本不符、快照缺项或版本不符、选择了注册表中没有的项各两例，分别触发 SV-08 对应的身份、解析、成员检查。每个入口另测引用的 `digest` 字段缺失、31 字节和文本三种结构错误，均拒绝。

[R8 导入对照](../../scripts/check-profile-imports.py)共 356 个请求。新增的 12 个请求覆盖 Direct、Proof、Bounded、Audit 四种注册样例。只改变排除项引用中的摘要记录，四例接受。改 ID，或只把版本从 `1.0.0` 改到 `1.0.1`，各四例触发 SV-08。以上结论限于这些输入，未验证全域往返性质（[#213](https://github.com/ZeroMatrixTech/ACLt/issues/213)）。

## 复跑

从仓库根目录执行，保留 Python 断言。前两条命令分别编译 Rust 并与 Python 对照，后两条运行七项定向单元测试。

```bash
make test-profile-references
python3 -B scripts/check-profile-imports.py
python3 -B -m unittest discover -s tests/verification_profile -p test_references.py \
    -k frozen_vectors -k registry_reference_record -k membership_uses \
    -k all_fourteen -k external_canonical -k cli_compatibility -v
python3 -B -m unittest discover -s tests/verification_profile -p test_encoding_objects.py \
    -k import_context_and_snapshot_controls -v
```
