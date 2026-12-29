# TG-5 一份执行记录查询多组额度

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [单次查询](RECORDED-RESOURCES-TG5-20261227.md) · [记录压缩](METER-COMPRESSION-TG5-20261227.md) · [批查入口](../../experiments/aclt-minimal-verifier-baseline/recorded_resources.py)

**同一份记录、同一工件、同一输入和同一执行规则下，一批查询只需检查一次工件。** 每项仍单独检查 gas、输出字节数、调用深度和内存页。按输入顺序逐项给出候选、未知或拒绝，重复项也有各自的结果。

## 例子

在仓库根目录执行。示例先做一次原求值，停在最后一笔写出付费之前。已有记录时从 `predict_many` 开始即可，不需要重新求值。

```sh
cd experiments/aclt-minimal-verifier-baseline
python3 -B - <<'PY'
from dualhost import fixture
from recorded_resources import record_execution
from tools.verification_profile import codec

artifact, data, limits = fixture()
old = dict(limits, gas_limit=9392, output_limit=143, call_depth_limit=1)
record = record_execution(artifact, data, old)
pairs = [(9408, 143), (8191, 143), (9409, 143), (9425, 96), (9408, 143)]
targets = (dict(old, gas_limit=g, output_limit=n) for g, n in pairs)
for pair, item in zip(pairs, record.predict_many(artifact, data, targets), strict=True):
    detail = codec.decode(item.outcome) if item.outcome is not None else item.rejection
    print(pair, item.status, detail)
PY
```

| gas 上限 | 输出上限 B | 状态 | 含义 |
| ---: | ---: | --- | --- |
| 9,408 | 143 | `CANDIDATE` | 下一笔需付 17，gas 耗尽，已用 9,392 |
| 8,191 | 143 | `REJECTED` | `RIR_REJECT_LIMITS`，未达到实例化下限 |
| 9,409 | 143 | `UNKNOWN` | 可以支付原来未付的那一步，记录缺少后续观察 |
| 9,425 | 96 | `CANDIDATE` | 更早一次写出已触发输出限制，已用 9,284 |
| 9,408 | 143 | `CANDIDATE` | 与第一项重复，仍返回同样的候选 |

`Prediction.outcome` 仅在有候选时携带规范 CBOR，包含任务 trap 的结果也属于候选。`Prediction.rejection` 仅在题目被拒绝时给出原因。二者均为空表示记录不足以判断。读取输入流失败或宿主故障直接传播，不能推断剩余各项的任务结果。批查本身不发起求解、核验、派发、交付或计费。

## 共享的检查与逐项检查

- [题目入口](../../experiments/aclt-minimal-verifier-baseline/baseline.py)检查规则、工件和输入的字节类型与长度。每消费一行就复制当次的额度字典，检查四个字段、字段类型和无符号整数范围。`True` 不能作为 1，字段也不能多给或少给。
- 首次遇到形状合格的额度字典时，调用[独立执行子集](../../experiments/aclt-rir-stats-probe/independent.py)的工件检查，核对规范 CBOR、Wasm、类型与输入元数。成功或拒绝都只在本批内复用。每条形状合格的记录仍须通过工件检查后再检查额度范围。这样，即使工件有误，后续行的字段错误也能按单查顺序报告。空批和全部字段非法的批次不解析工件。
- 在首次通过准入的行逐字节比较工件和输入原文，来源不同的合法题目保留未知。后续行只允许改变上限。只查本地记录时不构造新的 `Question`，摘要不参与比较。调用方仍须掌握来源对应的实际执行条件，适用范围沿用 `aclt.exp.rir-stats-exact@1`。
- 单查和批查共用结果推导逻辑。批查只为[分块记录](../../experiments/aclt-minimal-verifier-baseline/meter_blocks.py)的三列各临时保留最近解开的一个块。一个块至多 1,024 个值，三列合计至多 3,072 个累计值，不含临时解码和 Python 对象开销。回访已替换的块时重新解压。不同批次各自持有这些数据，迭代结束或关闭后不保留在来源记录中。
- 原始数组、旧宿主报告和仅有终态的记录也可批查。没有补录缺失的步骤。批查按普通执行问题检查上限，M9 已有答案的零求解预算复用仍走原有的 `describe_reuse` 路径。

**发现并修复的差异。** 省去逐次构造题目后，初版批查会接受内容相同的 Python 字符串子类字段名，原单查在规范编码时抛出 `CodecError`。现在先在公共入口检查实际字段名类型。此类输入单查抛出 `QuestionRejected("INVALID_LIMITS")`，批查为该项返回对应的拒绝原因。正常字符串字段的表示保持原样。

## 工作量与耗时

[复测工具](../../experiments/aclt-minimal-verifier-baseline/measure_batch.py)只对比已有压缩记录的查询。两条路径使用同一份记录、同一组目标和同一顺序。每轮分别收集全部结果，每批重新建立迭代器并核对完整字节。表中的时间是处理整批的 CPU 毫秒数。计时使用 `process_time_ns`，交替先后次序跑五轮，取中位数。解析与解压次数在计时之外单独统计。

| 样例 | 组数 | 逐项调用 ms | 批查 ms | 工件解析次数 | 解压次数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 五元素 | 1 | 5.519 | 5.282 | 1 → 1 | 1 → 1 |
| 五元素 | 16 | 109.601 | 6.699 | 16 → 1 | 17 → 3 |
| 五元素 | 128 | 780.671 | 12.152 | 128 → 1 | 141 → 3 |
| 五元素 | 1,378 | 8,434.852 | 74.391 | 1,378 → 1 | 1,521 → 3 |
| 千行，依次 | 128 | 782.899 | 17.653 | 128 → 1 | 256 → 12 |
| 千行，打乱 | 128 | 896.031 | 55.890 | 128 → 1 | 256 → 214 |

- 五元素记录用 `[3, -1, 5, 8, -2]`，块大小 2。先固定 144 字节，按 gas 从 8,192 到 9,425 排列。再固定 9,425 gas，按输出从 0 到 143 排列。小批次在同一序列按位置等距取样。每列都只占一块。初版只共享工件检查时，1,378 组仍解压 1,521 次。保留各列最近读取的一块后只需 3 次。
- 千行记录用 1,000 个零，块大小 1。gas 充足，输出上限由 0 起每隔 375 字节取一次，第二次以种子 122 打乱相同的 128 组额度。打乱后同一块需要多次解压。当前实现优先保留流式返回和固定数量的临时块，不重排请求。旧宿主报告仍按原顺序查找调用，表中没有测量它的耗时。
- 单项查询仍须支付一次工件检查的开销。时间仅适用于这台机器和这些样例，不能据此推算其他工件的加速比。来源求值、独立执行对照和计时后的比较没有计入查询时间。CPU 时间没有折算为协议 gas。

## 复跑与验证范围

继续在 `experiments/aclt-minimal-verifier-baseline` 目录运行。

```sh
python3 -B tests/test_batch_predictions.py -v
python3 -B tests/test_recorded_resources.py -v
python3 -B tests/test_meter_blocks.py -v
python3 -B tests/test_resource_outcomes.py -v
python3 -B tests/test_m9_auto_reuse.py -v
make -C ../.. test-rir-independent
python3 -B measure_batch.py
```

本次为 Linux x86_64、CPython 3.14.4、zlib 1.3.1、rustc 1.93.1 的本地实验。

- [批查专项](../../experiments/aclt-minimal-verifier-baseline/tests/test_batch_predictions.py) 8 项通过。含空批、混合错误、修改后重新提交同一个字典、交错迭代器、跨块回访、输入流中断及宿主故障。另对照历史向量的 12 份任务结果和 24 项拒绝原因。2 个依赖宿主设置的故障向量另由独立执行回归覆盖。
- [记录推导回归](../../experiments/aclt-minimal-verifier-baseline/tests/test_recorded_resources.py) 16 项通过。五元素 1,378 个目标逐项比对仅有终态、旧宿主调用、原始数组、原件转换和记录时压缩五种来源，分别保留原来的判断能力。四份递归失败记录各查 300 个目标，批查与单查同样得到 964 项候选、236 项未知。可确定项另与 Python 和 Rust 执行对照。
- 分块专项 7 项、整题资源回归 19 项、M9 自动复用 13 项和 RIR 独立回归 161 个用例通过。没有改变固定统计工件分配或 M9 接纳规则。未验证跨部署等价、来源真实性或历史记录完整性。摘要按[当前政策](../development-policy.md)只作记录。

下一步可对频繁跨块回访的有限批次，比较不同临时内存用量与读取次数。若考虑跨批保留解析结果，还需分别说明适用版本、记录生命周期及失效条件。本次没有启用跨批缓存。
