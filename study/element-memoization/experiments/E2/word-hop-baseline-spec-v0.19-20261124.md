# ACLt 词长-跳数参考计量口径草案（拟并入白皮书 v0.19 §5、§6、§7）

日期：2026-11-24  
对应实验：`agents/gemini/drafts/word-hop-accounting-20261123.py`（70 组对照）、`agents/gemini/drafts/zero-probe-convex-discovery-20261124.py`（`[E1]`）  
定位：为白皮书提供**可实例化、量纲统一、与多带图灵机及 LogP [R5] 渐近相容**的基线计步与空间模型，并顺手消除 §7 中观察区间与输入集合的符号 `I` 冲突。

---

## 一、拟增补至 §5 的正文条款（置于「严格为负的时间贡献」之前或之中）

### 词长-跳数参考计量口径

为使不同操作（基本计算、本地读写、状态键构造、跨节点转发）及不同存储形态（常驻答案、索引/映射、网络在途数据）能够在同一本账内直接相加比较，本基线采用**词长-跳数计量口径** $\mathcal{U}$。

- **空间计量（基本单位：1 词 / word）**：每个常驻于节点的数据对象 $x$（要素答案、输入绑定、逻辑交付位置句柄、状态表项、交付映射或反向订阅表项）均记其词长 $|x|$；每条在网络链路上正在传输的消息 $m$ 记其协议头与有效载荷之和 $h_{\text{hdr}} + |m|$。时刻 $t$ 的全网瞬时空间占用 $M(t)$ 定义为该时刻所有节点常驻对象词长与所有在途消息词长之和。
- **步数计量（基本单位：1 步 / step）**：全网各节点实际执行的全部动作归入四类互斥计步项：
  1. **基本指令计算步**：执行指令集 $L$ 中的一次基本运算或控制操作计 $1$ 步；
  2. **本地读写与表项维护步**：在本地读取、写入、复制或更新长度为 $|x|$ 词的对象，计 $\alpha_{\text{loc}} + \beta_{\text{loc}} |x|$ 步（固定访问开销与按词线性扫描之和）；
  3. **键与结构编码步**：将已绑定的输入或表达式结构编码为长度为 $|\kappa|$ 词的状态键或结构键，计 $\alpha_{\text{loc}} + \beta_{\text{loc}} |\kappa|$ 步；若构造过程沿表达式树递归遍历多个节点，则按实际访问的节点与写入词长逐项展开计步，不得略去递归开销；
  4. **跨节点转发步**：将有效载荷为 $|m|$ 词的消息沿通信路径经 $d$ 跳送达目的节点，沿途发送端、各中继节点与接收端合计产生 $d \cdot \bigl(\alpha_{\text{hop}} + \beta_{\text{hop}}(h_{\text{hdr}} + |m|)\bigr)$ 步（固定逐跳协议/选路开销与按词搬运开销之和，与 [R5] LogP 口径一致；同节点本地传值 $d = 0$，不计跨网转发步）。

上述参数 $(\alpha_{\text{loc}}, \beta_{\text{loc}}, \alpha_{\text{hop}}, \beta_{\text{hop}}, h_{\text{hdr}}, w_{\text{addr}})$ 在理论推导中保持符号形式，不绑定特定物理硬件；在实验回放与对照核验中，可固定一组显式参考参数（如原型参考口径 `ref_v0.1`：$\alpha_{\text{loc}}=1,\;\beta_{\text{loc}}=1,\;\alpha_{\text{hop}}=4,\;\beta_{\text{hop}}=1,\;h_{\text{hdr}}=1,\;w_{\text{addr}}=1$）给出可复现的数值判定。更换参数实例化时，事件轨迹本身保持不变，净步数符号及阈值随参数重新核算。

### 对比上下文与执行安排的归账规则

相同要素集合 $B$ 在不同放置与交付策略下可产生不同的步数与空间结果。因此，核算净步数贡献时须显式固定对比上下文 $\Omega = (\mathcal{Q}, \mathcal{I}_0, G_{\text{net}}, \mathcal{A}_0, \mathcal{U})$，依次标明需求与输入序列 $\mathcal{Q}$、初始记忆状态 $\mathcal{I}_0$、网络基底与固定边界条件 $G_{\text{net}}$（可用逻辑节点集、通信拓扑与跳数矩阵，以及题目预先钉死的固定位置，如输入来源、最终输出位置或本次对照中固定不动的节点）、对照用的原执行安排 $\mathcal{A}_0$ 以及计量口径 $\mathcal{U}$。

候选执行安排 $\mathcal{A} = (B, \pi, \rho)$ 仅在 $\Omega$ 允许自由选择的范围内决定排程、未钉死要素的执行/存放位置 $\pi$ 与交付或重定向策略 $\rho$（若求解器在给定 $B$ 后按固定规则 $\mathcal{S}$ 唯一确定排程与交付，则记 $\mathcal{A} = \mathcal{S}(B)$）；题目给定的固定位置与候选安排的可选位置互不重叠。

一次安排的前置准备支出按三项互斥动作分别记录、汇总时各加一次：发现搜索步数 $W_{\text{search}}$、表示改写步数 $W_{\text{rw}}$（含引入 $t$）与规划/绑定准备步数 $W_{\text{plan}}$，合记为 $W_{\text{prep}} = W_{\text{search}} + W_{\text{rw}} + W_{\text{plan}}$。上述前置支出连同执行期新增的本地读写、构键、查表、维护、定位、转发与重定向准备步骤均计入 $W^+$；仅当某步原安排中真实存在的计算、定位或传输动作在新安排中实际消失时，才计入 $W^-$。

---

## 二、拟同步更新至 §6 项目术语字典的词条

**词长-跳数计量口径 $\mathcal{U}$**　本基线采用的参数化步数与空间模型：空间按常驻对象与在途消息的词长求和；步数按基本指令步、本地按词读写/构键步与逐跳按词转发步累加。

**对比上下文 $\Omega$**　进行净步数与峰值空间核算前必须固定的五元组 $(\mathcal{Q}, \mathcal{I}_0, G_{\text{net}}, \mathcal{A}_0, \mathcal{U})$，其中 $G_{\text{net}}$ 仅含可用节点、链路跳数及题目预先钉死的固定位置，不与候选安排的可选位置重叠。

**执行安排 $\mathcal{A}$**　在给定 $\Omega$ 允许的选择范围内可完整回放的求解方案，由要素集合 $B$ 及配套的未钉死位置排程 $\pi$ 与交付策略 $\rho$ 共同构成。

---

## 三、拟替换/修订至 §7「全网步数、空间与偏好」的数学记号（同步修复 `I` 符号冲突）

固定对比上下文 $\Omega = (\mathcal{Q}, \mathcal{I}_0, G_{\text{net}}, \mathcal{A}_0, \mathcal{U})$，其中 $G_{\text{net}}$ 给出可用节点集、跳数矩阵及题目钉死的固定边界位置，$\mathcal{U} = (\alpha_{\text{loc}}, \beta_{\text{loc}}, \alpha_{\text{hop}}, \beta_{\text{hop}}, h_{\text{hdr}}, w_{\text{addr}})$ 为全正参数化的词长-跳数计量口径（步数以基本操作/词步计，空间以词计），$\mathcal{A}_0$ 为对照原安排。

对采用要素集合 $B$ 的完整执行安排 $\mathcal{A} = (B, \pi, \rho)$（或在固定求解器规则 $\mathcal{S}$ 下取 $\mathcal{A} = \mathcal{S}(B)$；$\pi$ 仅作用于 $G_{\text{net}}$ 未钉死的自由位置），记：
- $W_{\text{search}}(\mathcal{A}, \Omega)$、$W_{\text{rw}}(\mathcal{A}, \Omega)$、$W_{\text{plan}}(\mathcal{A}, \Omega)$ 分别为互斥计量的发现搜索步数、表示改写步数与规划准备步数，前置准备总步数 $W_{\text{prep}} = W_{\text{search}} + W_{\text{rw}} + W_{\text{plan}}$；
- $W_{\text{run}}(\mathcal{A}, \Omega)$ 为执行与交付阶段全网总步数；
- $W^+(\mathcal{A}, \Omega)$ 为相对 $\mathcal{A}_0$ 实际新增的全网步数（含 $W_{\text{prep}}$ 及执行期新增开销），$W^-(\mathcal{A}, \Omega)$ 为相对 $\mathcal{A}_0$ 实际消失的执行、定位或传输步数。

步数硬约束写作：

$$\Delta W(\mathcal{A}, \Omega) \;=\; W^+(\mathcal{A}, \Omega) - W^-(\mathcal{A}, \Omega) \;=\; \bigl(W_{\text{prep}}(\mathcal{A}, \Omega) + W_{\text{run}}(\mathcal{A}, \Omega)\bigr) - W_{\text{run}}(\mathcal{A}_0, \Omega) \;<\; 0$$

该差值按整个安排 $\mathcal{A}$ 在 $\Omega$ 上累计结算，共享支出与省去工作各计一次。当同一计划跨 $R$ 次相同模式激活沿用且仅做一次搜索、改写与规划时，记单次执行净差为 $\Delta W_{\text{exec}}$，总净差写作 $W_{\text{search}} + W_{\text{rw}} + W_{\text{plan}} + R \cdot \Delta W_{\text{exec}}$；当 $\Delta W_{\text{exec}} < 0$ 时，全账转负的最小摊还次数为 $R_{\min} = \lfloor (W_{\text{search}} + W_{\text{rw}} + W_{\text{plan}}) / (-\Delta W_{\text{exec}}) \rfloor + 1$（例如 `[E1]` 重例中 $W_{\text{search}}=367, W_{\text{rw}}=2, W_{\text{plan}}=0, \Delta W_{\text{exec}}=-9$，第 $41$ 次恰好持平，第 $42$ 次首次转负）。

空间口径下，记时刻 $t$ 节点常驻对象集合为 $\mathrm{Stored}(t)$、链路在途消息集合为 $\mathrm{InFlight}(t)$，则全网瞬时空间占用（单位：词）为：

$$M(t) \;=\; \sum_{x \in \mathrm{Stored}(t)} |x| \;+\; \sum_{m \in \mathrm{InFlight}(t)} \bigl(h_{\text{hdr}} + |m|\bigr)$$

记有限观察时间区间为 **$J$**（与接口输入集合 $I$ 区分），区间内峰值空间记为：

$$S_{\text{peak}}(\mathcal{A}, J) \;=\; \max_{t \in J} M(t)$$

$\gamma \in [0, 1]$ 在满足 $\Delta W(\mathcal{A}, \Omega) < 0$ 的可行安排集合中调节对 $S_{\text{peak}}(\mathcal{A}, J)$ 的偏好；具体取舍函数与边界条件见后续研究。
