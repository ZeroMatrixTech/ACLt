# Monte Carlo 故障实验的重放与跨轮比较

2026-12-27，按[当前开发政策](../development-policy.md)第 2、2A 节调整[实验工具](../../experiments/aclt-minimal-verifier-baseline/montecarlo.py)。[R4 报告](R4-SAFETY-MC-20261116.md)和公开实验包保留当时的内容与结论。

## 已实现行为

- `run` 在 `report.json` 中记录 `sha_consistency` 为 `DISABLED`。工具不再生成、读取或要求 `manifest.sha256`。旧文件是否存在也不参与后端选择。指定 `--backend dualhost` 时，改写汇总报告不能把检查降为进程内实验。
- `check` 从种子重建调度、Profile 和作业，按日志逐步核对预算、接纳、交接和发布。用实际工件与输入、两端请求和答复、故障注入记录、终态及计数检查运行。种子派生的 nonce 仍是调度输入。双机记录按阶段核对来宾放置、物理链路和锁。暂存镜像时保留远端报告值，传输错误继续上报。
- [主机采集入口](../../experiments/aclt-minimal-verifier-baseline/multivm.py)在新故障观测中直接保存槽位和尝试编号。新 Profile 的丢答复、工作进程退出、连接中断记录带有 `attempt_observations` 标记。检查器按角色、事件、槽位和尝试编号核对次数，带标记的运行缺项时拒绝。C1 的进程重启没有对应派发，仍按进程记录。
- `check --compare` 先分别检查两轮，再比较文件集合和约定可复现的内容。[按类型处理的字段](../../experiments/aclt-minimal-verifier-baseline/montecarlo_content.py)包括计划、执行记录、请求内的问题、答复及发布结果中的摘要。只在内存中排除这些记录值。规定为 32 字节的字段仍检查编码，依赖为空和已有依赖分开处理，接纳证据保留项数。实际载荷逐字节比较。两侧都缺调度也会失败。
- 保留原来的时钟、临时地址、原始工作目录和协调跟踪等跨轮比较例外。跟踪中是否在暂停后继续提交仍逐轮检查。历史实验的 Python 和 Rust 版本按记录保存，当前重放主机无须安装相同版本。通用作业重放仍使用原有比较方式，只有 Monte Carlo 入口选择上述比较规则。

## 实测范围与结果

Linux x86_64，Python 3.14.4，rustc 1.93.1。本次为本地进程、模拟来宾记录和历史记录重放，未启动新虚拟机或新双机实验。

| 入口 | 检查结果 |
| --- | --- |
| [Monte Carlo 回归](../../experiments/aclt-minimal-verifier-baseline/tests/test_montecarlo.py) | 62 项通过。单改嵌套摘要值，重放及比较仍通过。改动输入、工件、故障槽位或计费后能定位差异。新观测的槽位或尝试编号错配、类型错误、标记仍在但编号全部删除，均会被拒绝。 |
| [命令行退出码](../../experiments/aclt-minimal-verifier-baseline/tests/test_negative_exit_codes.py) | 14 项通过。正常记录及只改变摘要值的对照返回 0。现行 12 类负例返回 1。第 1 类改为接纳数量或 Profile 预算与其他材料不符。 |
| 通用作业、留存重放和输入域 | 15 项通过。 |
| 双机辅助逻辑、C1、M9 和排序契约 | 27 项通过。 |
| M9 自动复用和 C2 崩溃边界 | 28 项通过。 |
| [R4 公开数据](public-evidence/R4-SAFETY-MC-public-evidence.tar.gz) | 种子 20261115、20261116 各两轮，每轮 16 次，共 64 次。两组命令均报告 `violations=0 reproducible=yes`，退出码 0。 |

另在临时副本中，移除第一轮种子 20261115 的 `run-0000` 各阶段镜像摘要后，拓扑检查通过。再把 `before` 阶段的远端角色从 B、C、D 改为仅 B，检查报告 `run-0000/before: phase metadata differs from placement`。

## 复跑

从仓库根目录运行以下测试。Rust 执行器按本地环境编译。

```sh
tests=experiments/aclt-minimal-verifier-baseline/tests
for pattern in test_montecarlo.py test_negative_exit_codes.py 'test_general*.py' \
               test_dualhost_multivm.py test_c1_evidence_checks.py test_m9_contract.py test_sort_contract.py \
               test_m9_auto_reuse.py test_c2_crash_boundary.py
do
    python3 -B -m unittest discover -s "$tests" -p "$pattern" -v || exit 1
done
```

历史实验只取 CBOR 和 JSON 文件。下列命令在临时目录中重放，不写回原包。

```sh
cd experiments/aclt-minimal-verifier-baseline
python3 -B - <<'PY'
from pathlib import Path
import tarfile
import tempfile
import montecarlo as m

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    with tarfile.open(m.ROOT / "docs/testing/public-evidence/R4-SAFETY-MC-public-evidence.tar.gz") as archive:
        files = (x for x in archive if x.isfile() and x.name.endswith((".cbor", ".json")))
        archive.extractall(root, members=files, filter="data")
    executor = m.build_executor(root / "executor")
    for seed in (20261115, 20261116):
        a, b = [root / "R4-SAFETY-MC" / f"pass{i}" / f"seed-{seed}" for i in (1, 2)]
        if m.main(["check", "--backend", "dualhost", "--executor", str(executor),
                   "--output", str(a), "--compare", str(b)]):
            raise SystemExit(1)
PY
```

## 边界与下一步

旧 R4 计时记录缺少槽位和尝试编号。对既无新标记也无这两个字段的记录，主机一侧只能按角色和事件核对出现次数，逐次故障另查注入记录、日志和两端的帧。仅靠旧计时记录无法区分同一角色的多次同类事件。若标记和全部编号一同缺失，仅凭文件不能分辨是否来自旧采集器。新记录中的时间仍为主机 A 的采集时间。下一次实际来宾实验需另行核对新字段从来宾报告到主机记录的采集过程。

本次结果限于上述输入与检查范围。未验证摘要绑定、来源真实性或记录完整性，不能据此推导故障概率、主机独立性或普遍的跨部署等价性。后者仍见 [#214](https://github.com/ZeroMatrixTech/ACLt/issues/214)。
