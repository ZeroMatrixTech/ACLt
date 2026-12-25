# 从计划到任务伪 DAG（双语补遗草案）

配读 [v1.0.3 中文稿](ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.3-20261201.md) §§3.1、4、6、8.3。下文沿用其定义。文末列出首轮取舍与后续事项。

Copyright © 2026 北京凌矩阵科技有限责任公司。版权所有，保留一切权利。任何人均可免费复制和转发本文完整、未经修改的副本，但须保留本版权声明。

## §3.1　何时知道一条边属于本次任务

离线发现给出要素划分、接口及适用范围。计划用规则说明各消费槽在什么条件下向哪个来源取值。一条规则可以保留两个备选分支，也可以在循环中反复使用。从所需输出反向追溯时，运行中的求解器只展开当前生效的需求。需求可以待决。填槽记录说明哪个槽收到了哪次产出；将这次交付归入某个任务，还要确认它服务于该任务的输出需求。

以 w = (t > 0 ? a : b) 为例。等待 t 时，计划已有两个备选来源。条件选择确定 w 的生效输入；代表 w 的原子求解激活此时仍须等该输入到齐才能启动。若 t > 0，就需要取得 a。若 a 来自范围外的初始记忆，取得它即可填槽；若范围内已有可复用的答案，就沿引用取回；若有符合接入条件的在办项，就登记消费槽并等待交付。这些情形都无需新开一次求值。若须沿原路径求解，才为所选来源发起计算。循环同理：计划可以规定每次取上一次实际更新的引用，直到某次迭代执行后才知道该引用是否改变。

固定观察范围，完整求解图 G 的顶点是各逻辑节点上的求解激活。任务 q 的一次执行 ρ 所实际使用的激活及其交付依赖构成任务伪 DAG，记为 Gρ ⊆ G。执行途中可记录一个交付前缀：从本次固定输出义务沿已确定且不再撤回的实际使用来源链回溯，累积截至该步已经发生且可据此确认归属的交付。一条早先的填槽记录可以在分支选定后才得到确认；为备选分支预送的值若未被选用，或需求已取消而只有填槽记录，就不能仅凭该记录计入。试探、重试、取消可以记在原始执行记录中，这些事件本身不计入任务交付前缀。若最终输出尚未实现，只能据此描述已确认的前缀。

## §8.3　分配、位置与事件顺序

记 asg(α) 为承担激活 α 的逻辑节点，在执行分配已确定时有定义。同一节点可以串行承担多次激活，一台物理设备也可以承载多个逻辑节点。槽 c 的范围内来源为 u = src(c)，gen(u) 生成这次产出，own(c) 是拥有该槽的消费激活。这一供给关系在激活之间给出带槽标记 c 的边 gen(src(c)) → own(c)。同一次产出填入加法的左右槽，即使两条边端点相同，也保留两个槽标记。loc(u) 给出计划交付位置，Hₜ 记录时刻 t 承载该位置的节点。复制可以增加一个持有者，原激活的 asg 和该产出的 gen 仍然可辨。即使产出由另一任务生成，只要生成激活与消费激活同在观察范围内，这条使用仍是内部边。来源在范围外时，边界提供值或有效引用。就绪取决于所有生效输入是否到齐；开始执行还取决于排程。

**有限前缀命题。** 固定同一次执行、观察范围和输出义务，保留激活、产出和消费槽的身份。设激活在全部生效输入到齐后才启动，完成求值后才向下游交付。记 ≺ 为严格的逻辑事件序。对经槽 c 交付产出 u 的内部边 α → β，有 start(α) ≺ complete(α) ≺ deliver(u,c) ≺ start(β)，末项仅在 β 已启动时适用。deliver 指产出在消费端有效填槽。即使时间戳相同或一次原子处理中包含多个动作，仍按上述顺序区分语义子事件。在这些前提下，已确认的内部交付边构成无环图；沿同一执行延长前缀，已经确认的边仍然成立。

**理由。** 由上述顺序，只要 β 启动，就有 start(α) ≺ start(β)。尚未启动的 β 可以是已交付边的终点，但此时尚无它生成的内部产出，故不可能在环上。环会要求某次启动严格先于自身。延长前缀可以补认较早的交付，已确认的归属仍然成立；改指或回收可以改变当前持有关系，不能改写一次已发生的交付。

这个命题不足以判定待决安排能否完成。例如 §5.1 的 f → g → h 中，若消息 m 等 f、h 齐备才发出，而 g 又等 m，则 m 等 h、h 等 g、g 等 m。已发生的交付前缀仍可无环，待决安排却无法继续。命题也没有比较改变放置后产生的两次执行，或给出循环的终止条件。

## §4　首轮候选域：共享提取与循环外提

维护者已选定首轮允许的两种改写：把同源重复的片段提成一个共享槽位，以及把循环内输入不变的片段提到循环外。两者可用同一组定义表述。维护者于 2026 年 12 月 25 日核对了本节初稿的证明提纲。下文另列首次使用的计步复核。

### 适用范围

给定有限表示 φ，由绑定、运算、分支和有界循环组成。候选片段至少含一次运算，求值纯且确定，只读取绑定名。首轮不处理直接读取会被覆写的变量（如循环累加器）的片段，也不按 α 等价或交换律归类。候选位置只取自 φ，改写结果不再用于生成候选。同一片段的各次使用按确定的先后处理；推广到多节点并发使用时，另须满足 C6、C7 的前提。

### 定义

**区域。** 整次任务是根区域 Γ₀。每个循环的体是一个区域，执行一轮就是它的一次激活。区域按嵌套关系成树。位置 v 外有 dep(v) 层循环时，恰有 dep(v) + 1 个区域包含它。

**归属区域。** 绑定 z 的归属区域 reg(z) 是包含其定义的最内层区域。任务输入归属 Γ₀，循环变量归属该循环的体。

**可共享。** 位置 v 上的片段在区域 Γ 内可共享，当且仅当 Γ 包含 v，且片段每个输入 z 的 reg(z) 等于 Γ 或在 Γ 外层。

**候选。** 按 §4.3 自底向上构造结构键，输入按绑定来源构键，保留参数顺序。给定一个键和区域 Γ，令 Π 为 Γ 内取该键的全部位置。若这些片段在 Γ 内可共享，并且 Π 至少有两个位置，或其中有位置处在 Γ 内部的某个循环里，则 Π 连同共同接口 (I, O) 构成一个候选。两个条件都不满足时，Γ 的一次激活至多求值一次，没有可省的重算。

**安排。** 一个安排由一个候选、一个区域 Γ 和一种求值时机组成。它让 Π 的全部位置改读同一个新槽位 t，t 在 Γ 的每次激活开始时重置。区域和时机属于安排，候选身份仍只由原始出现位置及共同接口确定。

| 求值时机 | 做法 | 附加条件 |
|---|---|---|
| 首次使用（默认） | 首次需要时求值并写入，每次使用都读槽 | 无 |
| 入口 | Γ 的每次激活开始时先求值并写入 | 完整输入绑定在入口已就绪，且每次可达的入口求值都有定义并终止 |

例如循环体含 g(x) + i，x 是任务输入。g(x) 只出现一次，但 x 归属 Γ₀，该位置又在循环内，因此可在 Γ₀ 内共享。g(i) 的输入归属循环体，不能提到循环外。

### 求值的合法性

按维护者对 [#241](https://github.com/ZeroMatrixTech/ACLt/issues/241) 的裁定，要素的合法性依据可以独立于任务，覆盖输入类型的全部或一部分，并跨任务复用。对具体安排，须确认所有可能实际发生的求值都满足相应条件，包括改写新增的求值。检查对象是每次求值的**完整输入绑定**。只要有可靠依据说明全部可达绑定都落在适用范围内，就无需逐个枚举，也无需证明其余输入上的合法性。覆盖依据不足时保留未知，不能据此判为不合法。

例如整数除法 `100 // x` 在非零整数上有定义且终止。承诺 x > 0 和承诺 x < 0 的两个任务可以共用这一依据。若原路径只在 x ≠ 0 时求值，入口改写却在 x = 0 时也实际执行该除法，就有一个除零反例。若仅知一个包含零的粗略范围，尚不知零是否可达，则保留未知。原路径的分支保护不能直接用来缩小改写后的入口范围。

还须单独检查就绪性。循环体先定义 z = i + 1，再算 (z + 1) + (z + 1)。两个位置可以在定义之后共享，但 z 归属循环体并不保证体入口已有它的值。

### 准入条件

记 σ 为片段单次求值步数，j 为 Γ 的一次激活中原路径在 Π 上的求值次数。改写后每次使用读槽一次，共读 j 次。首次使用安排另记 h，表示这次激活中实际检查就绪标志的次数。一次检查可以服务同一分支内的多次读取。检查位置由本轮采用的改写实现确定。

下表采用 §6.1 的参考计量。片段求值、槽位 t 和所有使用均在同一逻辑节点，答案占一词。假定没有可直接复用的现成答案，同一次激活内两条路径每次实际求值均为 σ 步。读槽、写槽、检查和写标志各花 2 步。跨节点时还须计入实际发生的消息。

首次使用安排在激活开始时初始化标志，只在有需求时检查。若 j = 0，只花初始化的 2 步。若 j ≥ 1，另有一次求值、一次写槽、一次置位，以及 h 次检查和 j 次读槽。按 [#239](https://github.com/ZeroMatrixTech/ACLt/issues/239) 所列动作核算，再扣除原路径的求值开销。

| 求值时机 | j = 0 | j ≥ 1 |
|---|---|---|
| 首次使用 | 2（h = 0） | σ + 6 + 2h + 2j − jσ |
| 入口 | σ + 2 | σ + 2 − j(σ − 2) |

若每次读槽前都检查一次，则 h = j。此时 j ≥ 1 的首次使用差额可写为 σ + 6 − j(σ − 4)。多次读取共用一次检查时，仍须按实际检查次数核算。

安排的采用差额为 Δ_adopt = W_rw + W_plan + 各次激活的执行差额之和，准入条件为 Δ_adopt < 0。

**成本依据。** 按维护者对 [#242](https://github.com/ZeroMatrixTech/ACLt/issues/242) 的裁定，成本可随输入绑定、求解方法、初始记忆、执行安排及计量规则变化。注明依据实际依赖的条件，满足这些条件时即可跨任务复用。可用静态结构分析、已有求值记录、适用的成本分析成果，也可额外求值或回放。取得成本依据和取得可复用的答案各有条件。

只需足以完成当前判断的精度。采用差额的可靠上界小于零即可确认省步，可靠下界大于或等于零即可排除省步。若现有范围仍包含两种可能，收益未知，可继续分析或暂缓该安排。声明精确账目时，须另有相应精度的依据。

Ω 采用下列两种口径之一。

- **有限记录。** 对每条已终止的原路径记录，逐次激活数出 j，首次使用时按改写后的检查位置和实际分支路径确定 h。需要精确差额时按表逐项核算。即使 j = 0，只要 Γ 已激活且安排在入口新算一次，就仍要计入 σ。原路径没执行这一步，不能从零次使用推出零成本。Γ 未激活时没有这项开销。
- **次数界。** 给定统一的 σ，声明 Γ 至多激活 m 次、Π 上合计至少求值 k 次，以差额上界小于零为准入条件。首次使用的上界为 W_rw + W_plan + m(σ + 6) − k(σ − 4)，要求 σ > 4；入口的上界为 W_rw + W_plan + m(σ + 2) − k(σ − 2)，要求 σ > 2。首次使用的上界按逐次检查计。合并检查时，只有确认每次激活 h ≤ j 且其余费用不变，才沿用此界。上界大于或等于零只能说明未通过这项充分条件，单凭这一点无法排除实际省步。

**对 §4.1 的修订。** 分别报告采用和全账。满足合法性条件后，Δ_adopt < 0 表示安排合格，W_search + Δ_adopt < 0 表示本轮全账净省。为发现、分析和核验候选实际做的工作都要计入相应支出，即便最终未采用该候选。搜索中已经发生的试算计入搜索。若所得答案满足当前接纳和复用条件，后续求解可直接使用，按实际读取和传递等动作计费。同一次计算只计一次，不能再套用表中的新算开销。

若试算改变了可用记忆，须说明比较的起点和两条路径各自可用的结果，按剩余动作重算差额。不能把试算结果当成免费初始记忆，也不能把搜索累计支出重复加进每个候选的采用差额。见[准入回放](../experiments/admission/README.md)。

E2 的 S1 在 50 轮循环中选取 33 步片段，Γ 为 Γ₀，搜索 818 步，改写 7 步。采用首次使用时，每次进入分支检查一次、读槽一次，h = j。[补充回放](../experiments/E2/e2-first-use-accounting-20261226.log)逐一核对了进入 0 至 50 次的差额。[E2]

| 求值时机 | 规划步数 | 准入所需进入次数 | 全账回本所需进入次数 | 50 次全部进入时的全账差额 |
|---|---|---|---|---|
| 入口 | 2 | 2 | 28 | −688 |
| 首次使用 | 4 | 2 | 30 | −582 |

E2 的 S4a 每次进入分支检查一次、读槽两次。片段求值 7 步，搜索 826 步，改写 47 步，首次使用的规划花 4 步。下表在同一输入下对照逐次检查的估算与 [E2 回放](../experiments/E2/e2-first-use-accounting-20261226.py)。112 轮是扩展输入。采用差额不含搜索，全账差额含搜索。

| 总轮数 / 进入次数 | j | h（E2） | 账目 | 逐次检查估算 | E2 实际差额 |
|---|---|---|---|---|---|
| 100 / 9 | 18 | 9 | 采用 | +10 | −8 |
| 100 / 100 | 200 | 100 | 全账 | +290 | +90 |
| 112 / 112 | 224 | 112 | 全账 | +218 | −6 |

### 证明提纲

**引理 1（有限）。** 设 φ 有 n 个运算位置，最大循环嵌套为 d 层。安排总数不超过 2·Σ(dep(v) + 1)，因而不超过 2n(d + 1)。理由：每个（键，区域）对可取一个出现位置为代表，不同的对对应不同的（位置，区域）对；每对至多有两种时机。

**引理 2（同一激活内答案相同）。** 可共享条件使每个输入在 Γ 的一次激活中只有一个来源产出，内层循环不会重新绑定它。Π 中各位置键相同，以相同顺序引用这些来源。求值纯且确定，所以各次结果相同；若不产生答案，情形也相同。

**引理 3（保持语义）。** 对执行事件归纳，保持新槽位以外的状态一致。首次使用时，求值发生在原路径本来就要求值的时刻，不引入新的错误或不终止；后续读取由引理 2 得到相同答案。入口求值可能新增一次求值，附加条件保证它有定义、终止且无副作用。t 避开 φ 与初始槽位中的已有名字。因此原路径终止并交付时，改写后交付相同答案。

**引理 4（枚举恰好覆盖）。** 枚举器对每个位置由内向外检查区域，遇到首个不可共享的区域即停止，再按（键，区域）归组并套用候选条件。若某输入的归属区域在 Γ 内层，它也在 Γ 任一外层区域的内层，所以提前停止不会遗漏。由 C1，键相同恰好对应同源结构重复；键记录了输入来源，同组位置的可共享性一致。位置和区域有限，枚举终止。

**引理 5（给定依据下的准入判定）。** 沿用引理 3 的交付前提。若能在有限步内核实输入就绪和合法性覆盖，并取得足以判定声明准入条件的可比较成本依据，则剩余检查有限。有限记录逐次激活求和或比较可靠的差额界，首次使用分别计入 h 次检查和 j 次读取。次数界下检查上述不等式。若 h ≤ j，逐次检查的费用覆盖实际检查费用，j = 0 时的初始化费用 2 也不超过 σ + 6。

例如，给定有限个已就绪的整数绑定、只含整数加减乘的有限表达式树和 E2 的固定逐运算计量，逐节点检查输入并计数即可取得新算成本。对未执行过的片段也可以这样做。这个例子没有给出对任意片段都能找到合法性依据和成本界的算法。

**命题（相对存在性完备）。** 固定 φ、Ω、比较起点、可用记忆及计量规则。假设域内每个安排的准入检查都能在有限步内作出正确的是非判断，且检查顺序不改变这些条件。由引理 1、4、5，逐一检查时，有合格安排即可返回一个，遍历后全部排除则域内没有合格安排。顺序可影响返回哪一个。若先前试算改变了后续比较条件，不能直接沿用原来的顺序无关结论。

**依据不足时。** 仍可返回另一个已确认合格的安排。若尚无这样的安排，且仍有候选未排除，即使已列完全部候选，也只能报告尚未确定。已有反例或独立的成本依据足以排除某安排时，无须补全该安排的其余信息。

命题不覆盖只让部分同类位置共享的安排、几个候选合用才省步的安排和最优性，也不覆盖要素合并与代数改写。不同来源在运行时恰好取得相等值的复用属于 S2。

## §6　首轮执行分配：计划内选择

维护者已选定首轮的分配规则：计划可以在预先列出的范围内换用执行节点，找到可行且净省步数的分配即可采用，不要求步数最少。激活开始后不再改派。

### 规则

**可选范围。** 计划为每个构造位置列出有限的可选节点，位置固定的计算只列一个节点。计划再给出有限个候选分配，每个分配说明各位置的激活由哪个节点执行；循环中的各次激活按同一条规则取得节点。原路径的分配始终保留。

**选定时机。** 计划可为候选分配附上运行时条件，例如某个分支是否生效。条件须在受影响的激活开始前判定，且不得依赖这些激活自身的产出。需要知道选择结果的执行者、来源和消费者，应在各自动作之前取得它。选定后，asg(α) 在 α 的整个执行期间不变。

**可行条件。** 候选分配须同时满足：

- 每个激活的执行节点都在其可选范围内。
- 每个生效的内部输入，都有从来源到消费节点的本地读取或传递路径。
- 把数据依赖、同一节点上的串行次序、合批等待和条件判定放在一起，所得事件图无环。

**准入条件。** 在同一 Ω 下与原路径比较，沿用 Δ_adopt < 0。改换节点后，W_run 须计入实际发生的消息、本地读写、条件判定和选择结果的通知。首个可行且准入的分配即可采用；没有找到时沿用原分配。改写与换节点同时采用时，按合并后的完整安排核算，不能把两者单独算出的节省直接相加。

例如 x 在节点 n₂，原计划把它送到三跳外的 n₁ 计算 f(x)，再把结果送回 n₂。x 与答案各占一词时，每条消息用 3 × (4 + 2) = 18 步，共 36 步。两种分配的求值与本地读写相同时，改在 n₂ 求值可省去这 36 步；若改写与规划合计少于 36 步，执行一次即满足准入条件。

### 换节点不改变答案

**引理 6。** 固定改写后的表示、输入与分支语义。设原路径终止并交付，激活数有限，求值纯且确定，各节点按共同语义执行。若候选分配可行，且就绪的求值与交付终会得到处理，则它也完成交付，答案与原分配相同。

**证明提纲。** 事件图有限且无环，取其一个拓扑序归纳。每个激活启动时，生效输入来自相同的来源产出，由归纳假设其值相同；共同语义与确定性给出相同的产出。传递只改变值所在的位置。分支条件因此取相同的值，生效的激活与依赖也相同。每一步的前置事件完成后，该事件就绪并终会得到处理，所以最终输出得以交付。维护者已于 2026 年 12 月 25 日核对本引理。

§4 的完备性命题固定节点分配，只覆盖其中声明的改写。计划列出的分配未必包含所有可行分配，因此未找到合格分配时，不能断言不存在更省步的分配。节点故障后的接手、激活开始后的迁移和计划外的临时改派，均不在首轮范围内。

## 首轮发现范围与后续规则

维护者已确定，首轮完备性以给定有限表示及声明的允许改写所确定的有限候选模板域为准。循环中某个位置实际激活五十次，本身不会把五十次运行机会加入该域。

对共享提取与循环外提，§4 给出在上述前提下覆盖声明域的证明提纲。换用其他改写后若要声称发现算法在该域内具有存在性完备性，须给出有限域、无遗漏且能结束的枚举，以及对每个候选都终止并正确判定声明准入条件的检查。这样，有合格安排时，发现器可以返回首个并结束；完整遍历并已排除每个安排时，才可报告域内无解。提前停止且尚未找到方案时，求解仍可沿原路径进行。§4 的命题只适用于其中声明的域，没有为开放的改写集合或最优性给出证明。

在给定表示和声明域内，候选身份仅由原始出现位置及其共同接口确定。新增对象字段须说明它服务于 ACLt 的哪项具体判断、执行或核验，只登记确有用途且无法从既有信息得出的内容，并采用足以支持该用途的最简表示。以 f(g(x)) + h(g(x)) 为例，若允许引入 t = g(x)，两处 g(x) 的原始位置及其共同接口就标识了这一共享候选。给 t 换名或在另一改写轮次遇到同一候选，均沿用这一身份。同一候选若有不同执行安排，各安排仍须分别核验和核算。执行时按键复用答案，还须识别要素及其完整输入绑定（§8.3）。

首轮的分配目标与换节点范围见上文 §6：在计划列出的范围内选择，可行且净省步数即可采用，激活开始后不改派。以上前缀命题对一次已经选定的执行成立。

### 阶段性取舍与后续登记

| 编号 | 首轮取舍及理由 | 后续启动前提 | 预期验收证据 |
|---|---|---|---|
| S1 模板发现 | 已选 A。给定表示和声明域内，仅以原始出现位置及共同接口标识候选。允许的改写为共享提取与循环外提，只从原表示生成候选。 | 改写范围已定，定义与证明提纲见上文 §4。加入其他改写时，须重新说明如何保持候选域有限。 | 引理 1–5 及命题的初稿已由维护者核对。§4 补入 #241、#242 的裁定。相对完备性依赖逐项可判定的前提，通用的有限判定方法仍待研究。 |
| S2 运行机会 | B 登记为后续阶段。一次静态出现可以对应多次激活，S1 的覆盖结论不能回答哪些运行机会被发现。 | 声明执行族、可共享条件，以及何谓覆盖、怎样计量。 | 对声明的有限记录列出可共享机会与覆盖对应；若主张覆盖整个执行族，另给适用于该族的论证。 |
| S3 执行分配 | 已选计划内选择：在有限的候选分配中，可行且净省步数即可采用。asg 记录实际执行者，激活开始后不改派。 | 若要求步数最少，指定比较范围；若允许临时改派，给出改派协议与允许的阶段。 | 引理 6 已由维护者核对。逐个安排核对可行性、含通信的步数和实际执行者；优化主张另给相应比较证据。 |
| S4 进展与终止 | 首轮只证已确认交付边无环。合批反例说明，待决等待仍可阻塞。 | 明确调度与交付的推进条件；主张任务终止时，再给出求值和循环展开的终止条件。 | 分别论证待决需求如何推进、所声明的执行为何结束；列明各自适用范围。 |
| S5 改写语义 | 首轮前缀命题固定一次执行，不比较改写前后的行为。共享提取与循环外提的语义保持另由上文 §4 引理 3 给出提纲。 | 对其他改写，固定允许的规则、接口、可观察结果及应保留的效果，约定部分求值的处理。 | 按规则核对两种执行在声明范围内的可观察行为；排程安全单独检查，收益另按同一 Ω 与原路径核算。 |

# From a plan to a task pseudo-DAG (draft addendum)

Read alongside the [English edition of v1.0.3](ACLT-ELEMENT-MEMOIZATION-WHITEPAPER-v1.0.3-EN-20261201.md), §§3.1, 4, 6 and 8.3. This addendum uses the definitions of v1.0.3. The final section records first-stage decisions and deferred work.

Copyright © 2026 北京凌矩阵科技有限责任公司. All rights reserved. Anyone may copy and redistribute complete, unmodified copies of this paper free of charge, provided that this copyright notice is retained.

## §3.1　When a dependency belongs to this task

Offline discovery supplies element boundaries, interfaces and their scope of applicability. The plan specifies under which conditions each consuming slot obtains a value from a given source. A rule can retain two alternative branches or apply repeatedly in a loop. Starting from a required output, the solver traces dependencies backwards and expands the demands that become active. A demand may remain pending. A slot-fill record identifies the slot and the production it received. Attributing that delivery to a task also requires establishing that it serves the task’s output demand.

Consider w = (t > 0 ? a : b). While waiting for t, the plan retains both alternatives. Branch selection determines the active input of w. The atomic solve activation for w can start only after that input is available. If t > 0, the solver needs a. If initial memory outside the scope supplies a, fetching it fills the slot. Within the scope, the solver can fetch an existing reusable answer by reference or register the slot with an eligible in-progress item and await delivery. None of these cases requires a new evaluation. If the selected source requires evaluation along the original path, the solver requests that computation. Likewise, a loop rule can pass the reference to the last actual update. Whether that reference changes becomes known when the iteration executes.

Fix an observation scope. The vertices of the full solving graph G are solve activations on logical nodes. The activations and delivery dependencies actually used by one execution ρ of task q form its task pseudo-DAG, Gρ ⊆ G. Starting from the fixed output obligation of this execution, trace backwards along the actual source links whose selection is final. The delivery prefix accumulates deliveries that have occurred by that point and whose attribution this trace confirms. An earlier fill may be confirmed only later, once the branch has been selected. A speculative fill on an unselected branch, or a fill recorded for a cancelled demand, does not by itself establish attribution. Speculation, retries and cancellations may appear in the raw execution record. Those events themselves do not enter the task delivery prefix. If the final output has yet to materialize, this construction identifies only the confirmed prefix.

## §8.3　Assignment, location and event order

Write asg(α) for the logical node executing activation α once its assignment is determined. A node may execute several activations in succession, and a physical machine may host several logical nodes. For a slot c supplied internally, u = src(c) identifies its production, gen(u) generates it and own(c) is the activation that owns the consuming slot. This supply relation induces the activation edge gen(src(c)) → own(c), labelled by c. If one production fills both operands of an addition, the two edges retain distinct slot labels even when their endpoints coincide. loc(u) gives the planned delivery location; Hₜ records which nodes host that location at time t. Copying can add a holder while preserving the original assignment and generating activation. Even when another task generates the production, the use is an internal edge if both activations are within the observation scope. A source outside the scope supplies a value or a valid reference at the boundary. Readiness requires all active inputs to be available; dispatch also depends on the schedule.

**Finite-prefix claim.** Fix the execution, observation scope and output obligation, retaining activation, production and slot identities. Assume each activation starts only after all its active inputs are available and delivers downstream only after completing its evaluation. Let ≺ denote strict logical event order. For an internal edge α → β supplying production u to slot c, start(α) ≺ complete(α) ≺ deliver(u,c) ≺ start(β), where the last event applies only if β has started. Here deliver denotes the effective fill at the consumer. Semantic subevents retain this order even when they share a timestamp or occur within one atomic operation. The confirmed internal delivery edges form an acyclic graph. Extending the prefix of this execution preserves all previously confirmed edges.

**Reason.** By this order, whenever β starts, start(α) ≺ start(β). An activation β that has yet to start can be the target of a delivered edge, but it has generated no internal production and therefore cannot lie on a cycle. A cycle would place some start event strictly before itself. Extending a prefix may confirm an earlier delivery while preserving every attribution already established. Redirection or reclamation may change the current holders while leaving past deliveries intact.

This claim alone cannot determine whether a pending arrangement can finish. In the chain f → g → h from §5.1, suppose message m waits for both f and h, and g waits for m. Then m waits for h, h for g and g for m. The delivered prefix can remain acyclic while the pending arrangement cannot proceed. The claim also gives no comparison across executions with different placements and supplies no loop termination condition.

## §4　First-stage candidate domain: shared extraction and loop hoisting

The maintainer has selected two permitted rewrites for the first stage: extracting same-source repeated fragments into one shared slot, and moving fragments whose inputs do not change inside a loop out of that loop. One set of definitions covers both. The maintainer reviewed the original proof outlines on 25 December 2026. This section also reports a subsequent check of the first-use ledger.

### Scope

Let φ be a given finite representation built from bindings, operations, branches and bounded loops. A candidate fragment contains at least one operation, is pure and deterministic, and reads only bound names. The first stage excludes fragments that directly read variables subject to overwriting, such as loop accumulators, and does not classify by α-equivalence or commutativity. Candidate positions come only from φ; rewritten results generate no further candidates. Uses of one fragment are processed in a definite order. Extending this to concurrent uses on several nodes additionally requires the premises of C6 and C7.

### Definitions

**Region.** The whole task is the root region Γ₀. The body of each loop is a region, and one iteration is one activation of it. Regions form a tree under nesting. If dep(v) loops enclose position v, exactly dep(v) + 1 regions contain it.

**Home region.** The home region reg(z) of a binding z is the innermost region containing its definition. Task inputs have home Γ₀, and a loop variable has the body of its loop as home.

**Shareable.** The fragment at position v is shareable in region Γ if and only if Γ contains v and, for every input z of the fragment, reg(z) equals Γ or encloses Γ.

**Candidate.** Build structural keys bottom-up as in §4.3, keying inputs by binding source and preserving argument order. Given a key and a region Γ, let Π be all positions in Γ with that key. If these fragments are shareable in Γ, and either Π has at least two positions or some position in Π lies in a loop nested inside Γ, then Π together with the common interface (I, O) forms a candidate. If neither condition holds, one activation of Γ evaluates the fragment at most once, leaving no recomputation to save.

**Arrangement.** An arrangement consists of one candidate, one region Γ and one evaluation time. It makes all positions in Π read the same new slot t, which is reset at the start of each activation of Γ. The region and evaluation time belong to the arrangement; candidate identity is still determined only by the original occurrence positions and their common interface.

| Evaluation time | Procedure | Additional conditions |
|---|---|---|
| First use (default) | Evaluate and write on first demand, then read the slot on every use | None |
| Entry | Evaluate and write at the start of each activation of Γ | The complete input binding is ready at entry, and every reachable entry evaluation is defined and terminates |

For example, let a loop body contain g(x) + i, where x is a task input. g(x) occurs once, but x has home Γ₀ and the position lies inside the loop, so the fragment is shareable in Γ₀. The input of g(i) has the loop body as home, so g(i) cannot be moved out of the loop.

### Legality of evaluation

Under the maintainer's ruling on [#241](https://github.com/ZeroMatrixTech/ACLt/issues/241), evidence of legality for an element can be independent of any one task. It may cover all or part of the input type and carry over to other tasks. For each arrangement, check the **complete input binding** of every evaluation that can actually occur, including evaluations introduced by the rewrite. A sound containment argument covering all reachable bindings suffices. There is no need to enumerate reachable bindings or prove legality for other inputs. Insufficient coverage leaves legality unknown.

For example, integer division `100 // x` is defined and terminates for nonzero integers. Tasks promising x > 0 and x < 0 can use the same evidence. If the original evaluates only when x ≠ 0 but the entry rewrite actually divides at x = 0, that execution is a counterexample. A coarse enclosure containing zero leaves the question open if reachability of zero is unknown. A guard on the original path need not hold at the new entry.

Check readiness separately. Suppose a loop body defines z = i + 1 and then evaluates (z + 1) + (z + 1). The two occurrences can share after the definition. Having the body as the home region of z does not guarantee its availability at body entry.

### Admission criterion

Let σ be the step count for one evaluation of the fragment and j the number of evaluations at positions in Π on the original path during one activation of Γ. The rewrite reads the slot once per use, for j reads. For first use, let h count the readiness checks actually performed during that activation. One check can serve several reads in the same branch. The rewrite implementation fixes the check locations for the round.

The table uses the reference costs of §6.1. Evaluation, slot t and all uses are on one logical node. The answer occupies one word. Assume no existing answer can be reused directly. Within an activation each fresh evaluation on either path costs σ steps. A slot read, a slot write, a flag check and a flag write each cost 2 steps. Across nodes, also charge the messages actually sent under §6.1.

The first-use strategy initializes the flag at activation start and checks it only on demand. When j = 0, the only cost is 2 steps for initialization. For j ≥ 1, add one evaluation, one slot write, one flag set, h checks and j reads. Subtract the cost of the original evaluations as in the [itemized first-use ledger](https://github.com/ZeroMatrixTech/ACLt/issues/239).

| Evaluation time | j = 0 | j ≥ 1 |
|---|---|---|
| First use | 2 (h = 0) | σ + 6 + 2h + 2j − jσ |
| Entry | σ + 2 | σ + 2 − j(σ − 2) |

Checking before each read gives h = j and the first-use difference σ + 6 − j(σ − 4) for j ≥ 1. When reads share a check, use the actual check count.

The adoption difference of an arrangement is Δ_adopt = W_rw + W_plan + the sum of the execution differences over all activations. The admission criterion is Δ_adopt < 0.

**Cost evidence.** Under the maintainer's ruling on [#242](https://github.com/ZeroMatrixTech/ACLt/issues/242), cost can depend on the input binding, solution method, initial memory, execution arrangement and metering rules. State the actual conditions of applicability. Evidence can carry over across tasks whenever these hold. Sources include static structural analysis, prior evaluation records, applicable cost analyses and additional evaluation or replay. Reusing an answer has its own acceptance conditions.

Use the precision needed for the decision. A sound upper bound below zero on the adoption difference confirms savings. A sound lower bound at or above zero rules them out. If both outcomes remain possible, savings are unknown. Continue the analysis or defer the arrangement. An exact ledger requires evidence of the corresponding precision.

Use one of the following two forms of Ω.

- **Finite records.** For each terminated execution of the original path, count j per activation. For first use, determine h from the check locations after rewriting and the branches taken. For an exact difference, account for each term in the table. Even when j = 0, charge σ if Γ activates and entry performs a fresh evaluation. Zero uses give no measurement of that skipped computation. An inactive Γ incurs no such charge.
- **Count bounds.** Given a uniform σ, declare that Γ is activated at most m times and that positions in Π are evaluated at least k times in total. The admission criterion is that an upper bound on the difference is below zero. The bound is W_rw + W_plan + m(σ + 6) − k(σ − 4) for first use, requiring σ > 4, and W_rw + W_plan + m(σ + 2) − k(σ − 2) for entry, requiring σ > 2. The first-use bound charges one check per read. For shared checks, use this bound only when h ≤ j in each activation and all other costs remain unchanged. Failure of this sufficient test alone does not rule out actual savings.

**Amendment to §4.1.** Report adoption and the full ledger separately. Once legality holds, Δ_adopt < 0 qualifies the arrangement and W_search + Δ_adopt < 0 indicates net savings for the round. Account for all work actually performed to discover, analyse and verify candidates, even for discarded candidates. Charge a trial performed during search to search. If the answer meets current acceptance and reuse conditions, the solver can use it directly, charging the actual reads, transfers and other actions. Count the computation once. The fresh evaluation charge in the table no longer applies to that use.

If a trial changes available memory, specify the comparison point and the results available to each path. Recompute the difference from the remaining actions. Do not treat the trial answer as free initial memory or charge accumulated search expenses again to each candidate's adoption difference. See the [admission examples](../experiments/admission/README.md).

In E2 scenario S1 the selected fragment costs 33 steps and Γ = Γ₀. Search costs 818 steps and rewriting costs 7 for the 50-iteration loop. First use makes one check and one read per branch entry, so h = j. The [supplemental replay](../experiments/E2/e2-first-use-accounting-20261226.log) checks every branch-entry count from 0 to 50. [E2]

| Evaluation time | Planning steps | Branch entries needed for admission | Branch entries needed to break even on the full ledger | Full-ledger difference when all 50 iterations enter |
|---|---|---|---|---|
| Entry | 2 | 2 | 28 | −688 |
| First use | 4 | 2 | 30 | −582 |

In E2 scenario S4a each branch entry makes one check and two reads. Evaluation costs 7 steps, search 826, rewriting 47 and first-use planning 4. The table compares an estimate charging one check per read with the [E2 replay](../experiments/E2/e2-first-use-accounting-20261226.py) on the same inputs. The 112-iteration run extends the original example. The adoption difference excludes search and the full ledger includes it.

| Iterations / branch entries | j | h (E2) | Ledger | Per-read estimate | E2 difference |
|---|---|---|---|---|---|
| 100 / 9 | 18 | 9 | Adoption | +10 | −8 |
| 100 / 100 | 200 | 100 | Full | +290 | +90 |
| 112 / 112 | 224 | 112 | Full | +218 | −6 |

### Proof outline

**Lemma 1 (finiteness).** Let φ have n operation positions and maximum loop nesting d. The number of arrangements is at most 2·Σ(dep(v) + 1), hence at most 2n(d + 1). Reason: each (key, region) pair can be represented by one occurrence position, distinct pairs give distinct (position, region) pairs, and each pair has at most two evaluation times.

**Lemma 2 (one answer per activation).** Shareability gives each input a single source production during one activation of Γ; inner loops do not rebind it. Positions in Π have the same key and refer to these sources in the same order. Evaluation is pure and deterministic, so all results are equal; if no answer is produced, the outcome is likewise the same.

**Lemma 3 (semantic preservation).** Proceed by induction on execution events, maintaining equality of all state other than the new slot. Under first use, evaluation occurs when the original path would evaluate the fragment anyway, so it introduces no new error or nontermination; later reads return the same answer by Lemma 2. Entry evaluation may add one evaluation, which the additional conditions guarantee to be defined, terminating and free of side effects. The name t avoids those already present in φ and the initial slots. Hence, whenever the original path terminates and delivers, the rewritten path delivers the same answer.

**Lemma 4 (exact enumeration).** For each position the enumerator examines regions from the inside outwards, stops at the first region in which the fragment is not shareable, then groups by (key, region) and applies the candidate conditions. If the home of some input lies inside Γ, it also lies inside every region enclosing Γ, so stopping early misses nothing. By C1, equal keys correspond exactly to same-source structural repetitions. Keys record input sources, so positions in one group agree on shareability. Positions and regions are finite, so the enumeration terminates.

**Lemma 5 (deciding admission given evidence).** Retain the delivery assumptions of Lemma 3. Suppose input readiness and legality coverage can be checked in finitely many steps and comparable cost evidence sufficient for the stated decision can also be obtained in finitely many steps. The remaining checks are finite. For finite records, sum per activation or compare sound bounds on the difference. Count h checks and j reads separately for first use. For count bounds, test the inequality above. When h ≤ j, charging one check per read covers the actual checks. For j = 0, initialization costs 2 steps, at most σ + 6.

For example, take finitely many ready integer bindings, a finite expression tree using only integer addition, subtraction and multiplication, and E2's fixed charge per operation. Visiting the nodes to check inputs and count operations gives the fresh evaluation cost even for a skipped fragment. This example supplies no general procedure for obtaining legality evidence and cost bounds for arbitrary fragments.

**Proposition (relative existential completeness).** Fix φ, Ω, the comparison point, available memory and metering rules. Suppose every arrangement in the domain has a correct terminating yes/no admission check and the checking order leaves those conditions unchanged. By Lemmas 1, 4 and 5, checking one by one returns a qualifying arrangement if one exists. Exhausting the domain and ruling out every arrangement establishes absence. Order may affect which witness is returned. If earlier trials change the conditions for subsequent comparisons, the order independence conclusion does not automatically carry over.

**Insufficient evidence.** Another independently confirmed witness still suffices. Without one, any remaining unresolved candidate leaves existence open even after enumeration is complete. A counterexample or an independent cost argument that already excludes an arrangement makes further evidence for that arrangement unnecessary.

The proposition does not cover arrangements that share only some positions of a class, arrangements that save steps only when several candidates are combined, or optimality. It also leaves out element merging and algebraic rewrites. Reuse when different sources happen to yield equal values at runtime belongs to S2.

## §6　First-stage execution assignment: selection within the plan

The maintainer has selected the assignment rule for the first stage: a plan may use different execution nodes within a range listed in advance, and may adopt any assignment found to be feasible with a net step saving, without requiring the fewest steps. An activation is not reassigned once it has started.

### Rule

**Eligible range.** For each construction position the plan lists finitely many eligible nodes; a computation tied to one place lists only that node. The plan then gives finitely many candidate assignments, each stating which node executes the activations of each position. Activations in a loop obtain their nodes by one common rule. The assignment of the original path always remains available.

**Time of selection.** The plan may attach runtime conditions to candidate assignments, such as whether a branch is active. A condition must be decided before the affected activations start and must not depend on their own productions. Executors, sources and consumers that need the selection must obtain it before they act on it. Once selected, asg(α) stays fixed throughout the execution of α.

**Feasibility.** A candidate assignment must satisfy all of the following:

- The node executing each activation lies in its eligible range.
- Every active internal input has a local read or a transfer path from its source to the consuming node.
- The event graph combining data dependencies, serial order on each node, batching waits and condition decisions is acyclic.

**Admission criterion.** Compare with the original path under the same Ω and retain Δ_adopt < 0. After a change of nodes, W_run must include the messages, local reads and writes, condition decisions and notifications of the selection that actually occur. The first feasible and admitted assignment may be adopted; if none is found, the original assignment is kept. When a rewrite and a change of nodes are adopted together, account for the complete combined arrangement; savings computed for each separately cannot simply be added.

For example, let x reside on node n₂, while the original plan sends it three hops away to n₁ to compute f(x) and sends the result back to n₂. With one word each for x and the answer, each message costs 3 × (4 + 2) = 18 steps, 36 in total. If evaluation and local reads and writes are the same under both assignments, evaluating on n₂ saves these 36 steps. If rewriting and planning together cost less than 36 steps, one execution already meets the admission criterion.

### Changing nodes preserves the answer

**Lemma 6.** Fix the representation after any rewrite, the input and the branch semantics. Suppose that the original path terminates and delivers, that there are finitely many activations, that evaluation is pure and deterministic, and that all nodes execute under common semantics. If a candidate assignment is feasible, and every ready evaluation and delivery is eventually processed, then it also completes delivery, with the same answer as the original assignment.

**Proof outline.** The event graph is finite and acyclic; proceed by induction along a topological order. When an activation starts, its active inputs come from the same source productions, whose values agree by the induction hypothesis. Common semantics and determinism then give the same production. Transfer changes only where a value resides. Branch conditions therefore take the same values, and the active activations and dependencies are the same. Once the preceding events complete, each event becomes ready and is eventually processed, so the final output is delivered. The maintainer reviewed this lemma on 25 December 2026.

The completeness proposition of §4 fixes the node assignment and covers only the rewrites declared there. The assignments listed in a plan need not include every feasible one, so failure to find a qualifying assignment does not show that no cheaper assignment exists. Takeover after node failure, migration after an activation has started and ad hoc reassignment outside the plan are beyond the first stage.

## First discovery scope and later rules

The maintainer has chosen the finite candidate-template domain determined by a given finite representation and its declared permitted rewrites as the scope of first-stage completeness. Fifty actual activations of one loop position do not by themselves add fifty execution opportunities to this domain.

For shared extraction and loop hoisting, §4 outlines a proof of coverage of the declared domain under the stated assumptions. With other rewrites, a claim of existential completeness relative to the declared domain requires a finite domain, a terminating enumeration that misses no candidate, and a check that terminates on each candidate and correctly decides the stated admission criterion. Under these assumptions the finder may stop at the first qualifying arrangement. It may report that none exists in the domain only after exhaustive enumeration and exclusion of every arrangement. If it stops early without finding one, the solver can still follow the original path. The proposition in §4 applies only to the domain declared there and gives no proof for an open collection of rewrites or optimality.

Within the given representation and declared domain, only the original occurrence positions and their common interface determine candidate identity. Each proposed object field must identify the specific ACLt decision, execution step or check it serves, and only information needed for that purpose that cannot be derived from existing information is recorded, in the simplest form sufficient for that purpose. In f(g(x)) + h(g(x)), if introducing t = g(x) is permitted, the original positions of the two occurrences of g(x) and their common interface identify this sharing candidate. Renaming t or encountering the candidate in another rewrite round preserves its identity. Each distinct execution arrangement for that candidate still requires its own validation and cost accounting. At runtime, reusing an answer by key also requires identifying the element and its complete input binding (§8.3).

The first-stage assignment objective and the range for changing nodes are given in §6 above: select within the range listed by the plan, adopt an assignment that is feasible with a net step saving, and do not reassign an activation once it has started. The prefix claim concerns one execution with its choices fixed.

### Staged decisions and deferred work

| ID | First-stage decision and reason | Prerequisite for follow-up | Acceptance evidence sought |
|---|---|---|---|
| S1 Template discovery | A is selected. Within the given representation and declared domain, only the original occurrence positions and common interface identify a candidate. The permitted rewrites are shared extraction and loop hoisting, with candidates generated only from the original representation. | The rewrite scope is settled; definitions and proof outlines are in §4 above. Adding other rewrites requires a new account of how the candidate domain stays finite. | The maintainer reviewed the original outlines of Lemmas 1–5 and the proposition. Section 4 incorporates the rulings on #241 and #242. Relative completeness depends on decidable checks for each arrangement. A general finite decision procedure remains open. |
| S2 Execution opportunities | B is retained for a later stage. One static occurrence can have many activations, so S1 coverage leaves open which execution opportunities are found. | Declare the execution family, the sharing criterion, and how coverage is defined and measured. | For declared finite records, match shareable opportunities to coverage. A claim over an entire execution family requires an argument for that family. |
| S3 Execution assignment | Selection within the plan is chosen: among finitely many candidate assignments, one that is feasible with a net step saving may be adopted. asg records the actual executor, and an activation is not reassigned once started. | To require the fewest steps, specify the comparison domain. To allow ad hoc reassignment, give a reassignment protocol and the stages permitting it. | The maintainer has reviewed Lemma 6. For each arrangement, check feasibility, steps including communication, and the actual executor. Supply separate comparative evidence for any optimization claim. |
| S4 Progress and termination | The initial argument establishes acyclicity of confirmed delivery edges. The batching example shows that pending waits may still block. | State scheduling and delivery assumptions for progress. A termination claim additionally needs conditions on evaluation and loop unfolding. | Show separately how pending demands progress and why executions in the declared scope finish. |
| S5 Rewrite semantics | The prefix claim fixes one execution and does not compare behavior before and after a rewrite. For shared extraction and loop hoisting, Lemma 3 in §4 above outlines semantic preservation. | For other rewrites, fix the rules, interfaces, observables and effects to preserve, and specify how partial evaluation is treated. | For each rule, compare observable behavior in scope. Check scheduling safety separately and account for any savings against the original path in the same Ω. |
