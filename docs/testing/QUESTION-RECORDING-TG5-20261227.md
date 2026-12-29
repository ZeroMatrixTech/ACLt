# TG-5 提问时直接读取工件和输入

2026-12-27 · [#122 维护者裁定](https://github.com/ZeroMatrixTech/ACLt/issues/122#issuecomment-8126190802) · [上一轮 CBOR 逐段检查](STREAMING-CBOR-CHECK-TG5-20261227.md)

## 已实现行为

[`ask` 和 `describe_reuse`](../../experiments/aclt-minimal-verifier-baseline/baseline.py)在工件和额度检查完成后为工件、输入各生成一项记录。原先每次都将一个字节的标签长度、ASCII 标签和整份正文拼成一个临时字节串。现在[共享函数 `domain_hash`](../../tools/verification_profile/codec.py)先传入长度与标签，再用标准库的 `update` 直接读取调用方提供的不可变 `bytes`。每个字段使用独立的记录对象。

- 两个提问入口只接受确切的 `bytes` 类型。其他调用方传入可变缓冲区等对象时，继续先拼接取得快照，避免处理期间外部修改改变读取内容。共享函数的其他不可变 `bytes` 调用也会使用新路径。
- 题目字段、标签、额度检查、零 gas 复用条件和拒绝顺序不变。批查的 `query_limits` 仍不构造题目。遵循[当前政策](../development-policy.md)，摘要只作记录，未验证摘要绑定、来源真实性或历史记录完整性。
- 这次减少的是临时复制。原始工件和输入仍在内存中，每次生成题目仍读取两份材料。其他入口若在调用前已自行拼接字节，相关分配不受此处改动影响。

## 实测

[测量脚本](../../experiments/aclt-minimal-verifier-baseline/measure_question.py)在 Linux x86_64、CPython 3.14.4、Unicode 16.0.0 上分别运行于 `dcb2ee1` 与本轮实现。提前构造输入，分开测量两个记录字段和整个题目生成入口。每次先回收垃圾，再开启 `tracemalloc`，在返回结果仍存活时读取峰值。下表为 Python 新增分配字节，不包括原始工件、输入及解释器常驻量。

| 入口 | 工件字节 | 输入字节 | 原记录峰值 | 新记录峰值 | 原入口峰值 | 新入口峰值 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `ask` | 287 | 0 | 611 | 467 | 7,809 | 7,809 |
| `ask` | 287 | 2,000,000 | 2,000,395 | 419 | 2,004,451 | 7,718 |
| `ask` | 1,048,576 | 0 | 1,048,852 | 419 | 1,053,004 | 10,211 |
| `ask` | 1,048,576 | 2,000,000 | 2,000,395 | 419 | 2,004,547 | 10,203 |
| `describe_reuse` | 287 | 2,000,000 | 2,000,395 | 419 | 2,004,451 | 7,694 |

小工件仅含一个 `nop`，大工件沿用[上限样本](../../experiments/aclt-minimal-verifier-baseline/measure_function_parse.py)的 32 个函数。输入为空或 2,000,000 个 `x` 字节。`ask` 的 gas 上限为 8,192，`describe_reuse` 为 0，其他条件均为零输出字节、调用深度 1、两页内存。两种入口的题目长度分别为 204 和 202 字节。

- 工件和输入的临时分配先后发生，两个记录字段的峰值和入口峰值也不能相加。对于小工件和空输入，整体峰值由其他步骤决定。
- 仅计生成两个记录字段的 CPU 时间，关闭分配跟踪后取五轮中位数。两个上限同时使用时，复测从 22.05 ms 降到 19.85 ms。大工件配空输入时，复测从 6.36 ms 增到 6.85 ms，初测则从 7.85 ms 降到 7.39 ms。同期还有其他回归运行，未据此推断稳定加速。
- 另用八个线程共用小工件，分别使用填充值 0 至 7 的 2,000,000 字节输入和 8,192 至 8,199 的 gas 上限。线程在屏障会合后各提问一次，按提交顺序检查返回额度。两版各测一次，新增分配峰值从 10,078,411 降到 81,731 字节。计入线程启动、调度及返回值，不含预先准备的八份输入。调用重叠程度受线程调度影响。

## 实际检查

[四项专项](../../experiments/aclt-minimal-verifier-baseline/tests/test_question_recording.py)以观测对象记录标准库接口收到的参数。核对长度和标签前缀，并检查随后传入的正文与调用方提供的对象相同。另覆盖空输入、零 gas 复用、拒绝及只查额度时不生成记录、标签长度边界、非 ASCII 标签和可变缓冲区快照。题目中的记录字段只检查类型和长度。

本轮共通过 130 项针对性回归，包括上述 4 项、编解码器及工件入口 18 项、记录推导 18 项、批查与分块缓存 35 项、单件和并发解析 19 项、整题资源 19 项、M9 复用 13 项、探针专项 4 项。另有 Rust 1.93.1 参与的 RIR 独立检查 161 个用例通过。1,378 组额度与 1,200 组递归查询继续通过，递归组仍有 964 项可推导、236 项未知。

## 复跑

以下命令使用 Bash，在 `experiments/aclt-minimal-verifier-baseline` 目录执行。旧版源码只读导出到独立临时目录。`TMPDIR` 按本机 Codex 工作区设置，其他环境可调整目录。

```bash
set -eo pipefail
export TMPDIR="$(realpath ../../../../tmp)"
ref=$(mktemp -d "$TMPDIR/tg5-122-ask-XXXXXX")
base=experiments/aclt-minimal-verifier-baseline
git -C ../.. archive dcb2ee1 tools/check_policy.py tools/verification_profile/{__init__,codec}.py tools/formal_migration/{__init__,s2_transport}.py \
    "$base"/*.py experiments/aclt-rir-stats-probe/{independent,runtime,wasm}.py \
    experiments/aclt-rir-stats-probe/{independent-contract.json,tests/independent-vectors.json} | tar -xf - -C "$ref"
cp measure_question.py "$ref/$base/"
(cd "$ref/$base" && python3 -B measure_question.py)
python3 -B measure_question.py
python3 -B tests/test_question_recording.py -v
```

其余回归沿用[CBOR 检查报告中的测试命令](STREAMING-CBOR-CHECK-TG5-20261227.md#复跑)，从仓库根目录运行编解码器和 RIR 用例，以及实验目录的九组历史测试、`test_cbor_check.py` 和两组探针专项。没有用摘要相等或内存阈值判断通过。

## 下一步

单次 `record.predict` 仍会先构造题目，再解码提取额度。可核对它能否直接使用已检查的额度快照，保留与 `ask` 相同的材料检查、拒绝原因和未知结果。
