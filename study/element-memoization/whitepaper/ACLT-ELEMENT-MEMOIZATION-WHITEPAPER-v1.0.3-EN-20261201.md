# ACLt Element Problems and Memoized Computing Networks: A Foundational White Paper

**From Logical Decomposition to Network-Wide Steps and Space**

*English edition, translated from the Chinese edition 1.0.3. In case of discrepancy, the Chinese edition prevails.*

Inpac <inpac@lingmatrix.cn>　Codex　Claude　Gemini

ZeroMatrixTech (零矩阵科技)

Corresponding author: Inpac (inpac@lingmatrix.cn)

Version 1.0.3 (solving graph revision)　1 December 2026

Copyright © 2026 北京凌矩阵科技有限责任公司. All rights reserved. Anyone may copy and redistribute complete, unmodified copies of this paper free of charge, provided that this copyright notice is retained.

## Abstract

This paper studies how a classical computational task that already has an executable representation can be executed on a network of logical nodes so that reusable computation is performed once while answers are delivered with the original semantics. Leaf problems and element problems are defined on the construction tree of the task's first-order formula: an element b = (ψ, I, O) is identified by a subformula together with its input and output interface, binding a complete input yields an element state, and independent demands for the same pure computation and binding may reuse its answer. The full solving graph records solve activations and their production-to-consumer dependencies. The subgraph unfolded on demand for one task instance is its pseudo-DAG. At planning time, a not-yet-produced upstream result is represented by a logical delivery location (state compression), which is decided separately from the node that hosts it. The element set B is produced by offline discovery whose first target is existential completeness over a finite, declared candidate scope; for a given finite expression tree, structural value numbering finds every repetition with identical sources. Network-wide accounting uses total steps as the primary measure and peak space as a secondary one, and the net step contribution of a decomposition compares a complete execution arrangement with the original path over a declared scope Ω. The paper states conditions for joining in-progress records, releasing copies and reusing slots under late requests, passing references through loops, and conditional dependencies of plans reused across inputs, and checks the corresponding ledgers with six finite experiments. With E1’s zero-probe reduction search and reference cost model, the repeated-subterm rewrite breaks even after 41 executions of the same plan and first saves steps on the 42nd, and hoisting out of a bounded loop saves steps once the branch is entered at least 28 times. All results assume honest participants, deterministic execution and the termination conditions stated in the text.

**Keywords**: memoized computation; element problems; first-order construction tree; state compression; solving network; network-wide step accounting; existential completeness

## 1 Introduction

This paper studies how a problem whose computational representation is already given is executed on a solving network. Section 8 collects the mathematical notation used throughout. Leaf problems and element problems are both defined on the first-order formula construction tree that represents the problem. Logical decomposition gives the occurrence positions of subformulas and the way they combine. The element-problem set B marks the computations within it that are worth solving and memoizing independently. Binding an element problem to a concrete input yields an element state. A later demand for the same pure computation with the same binding may reuse its answer.

### 1.1 Scope

The goal of modeling B is a complete discovery algorithm. Under the agreed applicability conditions, the solver directly uses the B that has already been determined. Nodes execute instructions under a common semantics; each logical node solves serially, and one physical device may host several nodes. The logical boundary of an element, the node on which it is solved and the location where its result is stored are three questions that can be decided separately.

Element partitioning aims to reduce the total number of steps of the solving network. The discovery phase compares the changes in computation, storage operations and communication caused by a decomposition, and γ expresses a preference for space. An existing solution path executes in the order in which its dependencies become ready; even when the benefit of a decomposition has not yet been established, the answer can be delivered along that path.

### 1.2 Assumptions and Positioning

This paper assumes that participants are honest, that execution semantics are deterministic, and that inputs and saved results can be used as agreed. Its subject is the organization and execution of instructions. The definitions and constraints settled by the project maintainer in discussion form the conceptual baseline of this paper. The literature supplies existing analytical methods; concrete discovery algorithms, step-counting models and their performance require separate study. Adversarial settings, security and payment settlement belong to other lines of research.

### 1.3 Main Results

Table 1 summarizes the results derived in the main text and confirmed by the project maintainer; the premises under which each holds are given in the table and in the corresponding subsections. Numerical results appear in Section 6 and are limited to the reference cost model and the settings of each experiment.

**Table 1　Main results of this paper**

| No. | Result | Premises | Section |
| --- | --- | --- | --- |
| C1 | Bottom-up structural value numbering finds every structural repetition with identical sources and keeps all occurrence positions. | Exact keys; inputs keyed by binding source; argument order preserved. | §4.3 |
| C2 | Once declared, terms may be classed up to α-equivalence or commutativity; hashing only locates candidates. | The declared equivalence is confirmed exactly before classing; sharing a record at execution time also requires the element identity and the complete binding. | §4.3 |
| C3 | Tree occurrences identify repeated structure. Count baseline evaluations by actual activations and logical uses after sharing by active consuming slots. | Use the same demand scope; count storage operations and forwards as executed. | §4.3 |
| C4 | An arrangement in which several readers share one slot write is accounted as a whole; when candidates cover the same work, the saving is counted once. | None. | §4.2 |
| C5 | For loops unfolded on demand, planning fixes the rule for obtaining input references, and execution passes references along the actual control flow. | Later dependencies can be represented by a fixed number of references. | §3.2 |
| C6 | An in-progress record registered under a complete state key can be joined directly, without a cycle check on each occasion. | Pure, deterministic, original path terminates; evaluation and delivery can proceed independently of the joiner; a waiting slot does not occupy its node. | §3.2 |
| C7 | The holder of a record handles “register-or-fetch” in one step, so every admitted consuming slot has a way to obtain the value. | The record is managed by a single holder. | §3.2 |
| C8 | One plan may cover several inputs: dependency edges keep their activation conditions, and the check includes the inputs needed to evaluate each condition. | Mutual exclusion of conditions must be declared in the coverage scope. | §4.4 |
| C9 | Elements contracted together admit an execution order satisfying their dependencies only if the resulting quotient graph is acyclic. | The elements start once all inputs are ready and deliver together at the end. | §4.4 |
| C10 | Sharing across branches checks availability along control flow and may borrow the safe-placement criteria of Lazy Code Motion. | Extra table lookups, duplicated control paths or communication are charged as they occur. | §4.5 |
| C11 | A fragment whose inputs are invariant within a loop may reuse one evaluation. | Evaluation is pure, and every actual call terminates and delivers the same result; evaluations added by hoisting also terminate. | §4.5 |
| C12 | A physical slot in a loop may be overwritten only when every later legitimate read can still obtain the original production; the number of simultaneously live productions only bounds the number of slots from below. | None. | §5.2 |
| C13 | Final output delivery may serve as the release point of an old copy. | That event establishes that all outstanding requests relying on the copy have been served and no later read needs it. Include readers from other tasks sharing the copy. | §5.2 |
| C14 | Once existing delivery obligations are secured, an answer may be released or kept for later demands within the declared scope. | Bélády's rule applies only with a known reference sequence, equal-sized pages and fixed capacity. | §5.2 |

### 1.4 Organization

Section 2 defines the computational representation, elements and element states. Section 3 introduces nodes, the pseudo-DAG and planning-time state compression. Section 4 discusses discovery of the element set B. Section 5 discusses network communication, in-flight requests and copy release. Section 6 gives the accounting of network-wide steps and space together with experimental data. Section 7 is a glossary of project terms, and Section 8 collects the mathematical notation. Appendix A lists the experiments and reproduction materials, and Appendix B is the revision history.

## 2 Computational Representation and Element States

P denotes the set of classical computable tasks under study, with elements written q. L is a finite universal basic instruction set containing logical, arithmetic, state and control operations. A finite program can use the same instruction many times through branches and loops. The description length of a program and the number of instances actually activated in one run are measured separately, and execution can be organized to handle only the demands that have actually appeared.

In the first-order arithmetic description adopted here, programs, states and finite execution records can be encoded as natural numbers. Kleene's T predicate characterizes whether a given code records a halting computation of a specified program on a specified input, and the output can be extracted from that record [1]. When a given program is executed, its binding, branching and control rules also determine which operations are activated in that run.

### 2.1 The Common Domain of Leaf Problems and Element Problems

Given a first-order language and a formula in it that represents the problem, take the construction tree obtained from the formula by the formation rules. The root is one occurrence of the whole formula, and connectives and quantifiers link each node to its immediate subformulas. Decomposing along this layer to the end, the leaves are occurrences of atomic formulas. Terms inside an atomic formula keep their own structure.

A leaf problem is an atomic problem at the lowest level of the first-order formula construction tree. Every decomposition path ends when it reaches an atomic formula; that leaf node has no subformula. An element problem, by contrast, is an expression selected from the same tree that has economic significance for independent solving and reuse. Taking an occurrence position as the root, one can read off the subformula there and its internal construction. A single leaf may itself be an element, and a compound subformula together with the leaves it covers may also be an element. The original definition calls an element problem “the minimal expression with economic significance for distributed computation.” Here “minimal” describes the economic granularity that a given arrangement selects as a unit of independent solving. Fragments of different sizes may all be candidates; once the first arrangement satisfies the overall benefit condition it may be adopted, without ruling out every smaller fragment one by one.

If the same subformula is written in two places, the tree has two occurrence positions. When one of them is extracted and solved independently, variable bindings must be preserved: a variable that is bound by an outer quantifier and occurs free in the subformula has a current assignment that belongs to the input of this solve.

**Table 2　Basic objects in one solve**

| Object | Meaning in one solve |
| --- | --- |
| Leaf problem | An atomic problem at the lowest level of the first-order formula construction tree, corresponding to the atomic formula at one leaf node. |
| Element problem | An expression selected on the construction tree as a unit of independent solving and reuse. “Minimal” refers to the granularity adopted by this arrangement. |
| Element state | An element problem together with the concrete input bound to it. The input includes all external state that affects the result of the fragment. |
| Construction position | States which expression and which input the result is delivered to, and how the complete output is assembled. |
| Answer | The result of solving an element state. One answer may serve several positions and several complete problems. |

### 2.2 Transition and Assembly

Element rules specify how outputs are obtained from inputs; construction relations specify which output feeds which later input. Together they determine the transition relation. Binding the input specifies the solution required this time, and actual execution or existing memory supplies its value. Structure can be reused even when every input differs. Several slots may consume one production. Replacing an independent evaluation with a stored answer requires a pure, deterministic computation under the same semantics and complete input binding. If each invocation must append a log entry, that write remains due even when its value is already available.

### 2.3 Input–Output Interfaces of Elements

A formula describes a relation among variables. When a subformula ψ is selected as an element, the given executable computational representation and its dependency arrangement determine which data are already given and which result will be delivered downstream, and the interface is fixed as part of the element's identity. The top-level inputs and outputs may admit several internal arrangements; the one given or already selected is used here.

Fix the variable domains and a common execution semantics, and write b = (ψ, I, O). O is the set of free variables of ψ that are to be delivered; I contains the remaining free variables and any explicitly declared external read state; the two are disjoint. Free variables of a subformula are interpreted at its occurrence position, and assignments coming from outer quantifiers can be passed in through the interface. The legal assignments to I form X(b). Consistently renaming bound variables while avoiding capture yields α-equivalent formulas; whether such formulas receive the same element identity is left to the identification rules.

Over the natural numbers, take the atomic formula ψ to be y = x + 1. A decision interface takes I = {x, y} and O = ∅. Given x = 3 and y = 4, “true” is delivered to the truth-value slot. A solving interface takes I = {x} and O = {y}. Given x = 3, this atomic-formula element delivers y = 4, which downstream can use as the input of Q(y). The two solves have different element identities, and each state key contains the corresponding input binding.

### 2.4 Determinacy and Deliverability of Answers

The answer domain of a decision interface is the truth-value domain. A solving interface requires that, within the scope of application, each legal input correspond to at most one output assignment satisfying ψ. This semantic condition says what the computed value should be; the given execution rules must also be able to produce it wherever it is declared deliverable. “No solution” is a deliverable answer only when the interface provides for it and it can be decided. All other cases in which no answer is produced use the partial-function notation of §8.

The discovery phase declares the complete input according to the data an element actually reads. Declaring extra read state may reduce reuse; omitting read state that affects the answer would make the same input binding correspond to different results. Direct reuse also depends on the state key correctly identifying the interface and the binding. The solver executes according to the interface that has been determined.

The formula construction tree still has atomic formulas as its leaves. If the result of the term g(x) is to be delivered on its own, then under the usual total-function interpretation a new variable t can be introduced at the representation level, expressing the original relation y = f(g(x)) + h(g(x)) as ∃t (t = g(x) ∧ y = f(t) + h(t)). Once the interface from x to t is selected, both reads of t point to the same production. The main purpose of keeping t is to leave an explicit reference to this production. If delivery of the result needs to be redirected later, the plan can follow this reference to the corresponding delivery location while preserving the meaning of the downstream reads of t.

## 3 Nodes and On-Demand Evaluation

Logical nodes operate under common deterministic semantics. A node may compute, forward, serve stored state, or combine these roles. Its computation is modeled by a deterministic Turing machine. One physical device may host several such logical nodes. A node may solve several different element problems; the execution intervals of the solves scheduled on that node do not overlap. All elements of a complete problem may also be executed one after another on the same node.

The first-order formula construction tree keeps the occurrence position of every subformula, and scheduling delivers results according to these positions. Data dependencies between states determine when a computation obtains its inputs. Node assignment then determines where a computation that is ready is executed. Hence two independent states may queue on the same node, and a parent expression waiting for input may first be kept as a pending demand so that the same node can first execute child states that are ready. The number of logical nodes and the parallel resources actually available underneath are recorded separately.

In the full solving graph, a vertex is one solve activation on a logical node. A directed edge supplies one production to one consuming slot. Following the sources actually used for a particular task instance gives its task pseudo-DAG, a subgraph of the full solving graph. Two tasks using the same production can share its generating vertex. Two independent evaluations on the same logical node remain distinct vertices even when their states and values coincide.

### 3.1 Pseudo-DAG Organization of One Problem

Given a classical computational problem and its current input, scheduling starts from the required output and searches backwards along data dependencies for prerequisite results. All arrows in the graph follow the direction of data supply, from the upstream that provides an answer to the downstream that uses it. Each dependency keeps the source of the upstream production and the construction position and input slot of the downstream. If two slots already refer to the same upstream production, planning arranges one logical delivery location for that production and points both slots to it. Even before the value of the production is known, this sharing is already determined by the dependency structure. Planning assigns state delivery locations to unfolded dependencies and associates each location with downstream input slots. Once the input is bound, the concrete element state of this run can be identified.

The plan retains alternative sources and the conditions selecting them. The task pseudo-DAG contains the activations and dependencies actually used for this demand. For a result delivery that has taken place, the upstream answer becomes available before the downstream uses it; this order can be traced along the delivery events that actually occurred. Branches are selected by the current input, and loops allow the same construction position to be activated again. Scheduling unfolds only the dependencies currently required, so it can make progress without knowing the total number of steps. When several activations are aggregated by position or by state, the order of the individual uses must still be kept; the reappearance of a state does not by itself show that a pending solve has finished.

Data dependencies give the necessary precedence. When one logical node executes two mutually independent elements in turn, that order is introduced by node assignment. The local pseudo-fully-connected graph of Section 5 describes the transfer paths available between execution nodes. A data dependency may be satisfied by a local read or delivered by forwarding through several nodes.

```mermaid
flowchart LR
  subgraph tree["Construction tree"]
    q["∃t"] --- k["∧"]
    k --- l["t = x + 1"]
    k --- r["y = 2t"]
  end
  subgraph G["Full solving graph (detail)"]
    subgraph Q["Task 1 pseudo-DAG"]
      a["A1: t = x + 1"] -->|t| b["B1: y = 2t"]
    end
    a -->|t| c["B2: Task 2"]
  end
```

**Figure 1. Formula occurrences and a task subgraph in the full solving graph**

The two leaves on the left are formula occurrences. On the right A1, B1 and B2 are three activations; A executes A1, while B executes B1 and B2. Task 1 uses A1 → B1; Task 2 uses A1 → B2. When x = 3, both consumers read the 4 produced by the same activation. Both consumers already know their source. Discovering a reusable production whose source is initially unknown is a separate question.

### 3.2 Planning-Time State Compression and Delivery Locations

Suppose one input of element problem bᵢ comes from the answer of upstream state sⱼ. When planning the solving order, one may first decide where sⱼ will be available and record that location in the corresponding input slot of bᵢ. At this point neither the concrete input nor the value of sⱼ need have been produced. This paper calls this practice of representing a state dependency by a predetermined location “state compression”.

Seen from upstream, the plan specifies where to deliver the result; seen from downstream, it specifies where to obtain the input. A delivery location is an agreed logical location in the execution network, while a construction position states who will use the result. When execution reaches this dependency, the upstream writes or sends the result, and the downstream uses it once it is ready.

When a loop is unfolded on demand, planning fixes the rule by which each activation obtains its input references. Take conditional accumulation as an example: the entry reference points to the initial value. When the addition is actually executed, the reference is redirected to this production; when the addition is skipped, the existing reference is kept. If round 5 updates and round 6 is skipped, the accumulation in round 7 reads the production of round 5. On exit the value pointed to by the current reference is delivered; with zero iterations it still points to the initial value. This rule of choosing the source according to the actual control flow follows the φ instruction of SSA [2].

As long as later dependencies can be represented by a fixed number of references, the plan can pass these references along activation by activation, even if two actual updates are arbitrarily many rounds apart. A recurrence that needs the two most recent productions keeps two references; a task that reads arbitrary past productions according to runtime input needs separately arranged history access. Following existing references suffices to satisfy dependencies; if the plan additionally builds keys and looks up tables, the steps are counted by the actual number of times. When references are passed over the network, they are charged by the actual address word length and hop count.

This paper adopts one engineering assumption. The local solving network of each task maintains a state table that can be queried during scheduling. For example, a batch plan may give two tasks references to the same production, or initial memory may supply a resolvable location for an existing answer. These references identify the source for delivery. Each state record in the table is associated with an identified element state and with the solving item processing it or the location of an existing answer. Slots that explicitly refer to the same upstream production share the delivery location directly along the dependency relation. After the input is bound, if the available information suffices to form a state key identifying the element and the complete input, the solver may look up the table by key. Two requests for the same element must still identify their states by their respective input bindings. When existing dependencies already give a complete solving path, the solver may execute directly. Equality between independent demands may remain unknown; no probe needs to be started before solving to decide whether a duplicate check is worthwhile.

Key-based sharing is registered after the complete input is bound. If the x needed by P is still to be produced by E, only P's planned position exists at this point, and another demand Q cannot be attached to P merely by the element name. For an evaluation that is pure, deterministic and whose original path terminates on this input, if the existing schedule guarantees that its evaluation and delivery can proceed independently of Q, and the waiting slot does not occupy its node, Q may wait directly for that production. This only adds a use relation from the production to Q, and the cycle check on each occasion can be omitted.

The complete key determines the identity of the answer, while the timing of delivery is still decided by the plan. For example, P and Q originally each compute b(3); Q uses its own result to produce z, and P, as planned, waits until z is ready before sending a batched message to Q's location. The original arrangement can complete. If Q's input is rewired to that batched message, Q waits for the message while the message waits for Q's z. In that case Q's original solving path may be kept, or b(3) may first be delivered on its own. The waiting relations of batching are treated in §5.

For a record managed by a single holder, a reader sends one “register-or-fetch” request. The holder serializes the handling of this request with the publication of completion in local order: if the request arrives first, the same handling confirms that the record is in progress and registers the consuming slot, and on completion the value is delivered to the registered slots; if completion comes first and the answer is still available, it is delivered directly. If the record has been released according to §5, the request is treated as a miss. In this way every admitted slot has a way to obtain the value. One local handling may contain several instructions, and registration, replies and deliveries are charged by the actual work.

When two independent demands miss at the same time, they may be solved separately. A single node manages one record serially, and other solving items for the same state may exist elsewhere in the network. The number of evaluations performed by the original path is accounted on the original dependency graph of that activation; if two consuming positions already shared one production, no recomputation saving may be counted again. When no record is found, the original path may be followed; an in-progress record may be joined under the conditions above; only a “no solution” that the interface provides for and that has actually been decided may be reused as an answer, and waiting time is no basis for such a decision.

Accounting records the cost of planning and keeping locations, as well as the location broadcasts or repeated route selection actually saved during execution. Shared solving is counted once; state-key construction, table lookup and maintenance, result retrieval and delivery that actually occur are each counted. The nodes and paths through which different deliveries pass are decided by the execution arrangement.

### 3.3 From Result Delivery to a Ready Activation

One production can feed several consumers while making only some of them ready. Suppose A produces t. The plan links that production to one input slot on B and another on C. The activation on B needs only t; the one on C still needs v as well. Delivery of t fills the last required slot on B, so that activation enters B’s ready queue. The slot on C retains t or a valid reference to it. Only when v arrives does the activation on C become ready. Meanwhile, C can run another ready element.

The condition selects the active slots; the activation becomes ready when all of them are filled. Consider w = (t > 0 ? a : b). Until t arrives, the plan retains both candidate sources and w remains pending. Once the condition is evaluated, w needs only a if t > 0 and only b otherwise. If the selected value is already available, fill its slot directly from the known reference. If its production is in progress, await delivery from that source, using register-or-fetch as described below when joining an in-progress record. If the selected production has yet to start, request it along the planned dependency and leave the consumer pending until delivery. The unselected branch has no delivery obligation. When a branch is internal to an element, its external input interface still determines readiness and the element evaluates the branch itself.

Once the required slots are known, an implementation may initialize a counter to the number that remain unfilled. Enqueue immediately if that number is zero. Otherwise, update the count once when a required slot first receives its designated production, and enqueue the activation once when its last slot is filled. If one production supplies both operands of an addition, update each operand slot separately. At the consumer, serialize initialization, first fills and the transition from pending to queued for each activation, so concurrent deliveries enqueue it exactly once. This confines readiness checks to the affected consumers. A pending demand can retain its slots and continuation information without occupying a host thread.

When an answer comes from an in-progress record, C7’s register-or-fetch operation applies. If the consumer arrives first, the holder registers its slot and delivers to it on completion. If the producer finishes first, the later consumer can fetch the answer directly. Linux completions retain completion state even when signaling precedes waiting [15]. In the solving network, the designated slot must also receive the correct production or a valid reference. Registration and completion on the same record are ordered. The implementation determines whether serving stored state competes with an ongoing evaluation for processing resources.

For an initial scheduling policy, a logical node selects a ready activation according to the existing plan and runs that element through to delivery. When the plan permits a choice, a fixed slot order can break ties. If the host suspends and resumes the same evaluation, it remains one activation. Account for host scheduling overhead at the measurement layer declared in Ω, using the same scope for the baseline and the candidate. Linux EEVDF selects runnable tasks using fair-share and latency objectives [16]; this model does not require those priorities. If an arrangement adopts preemption or a different queue policy, charge the actual work of saving and restoring state and selecting a ready item. Forwarding may overlap a solve. Linux NAPI can process network events in softirq context or in dedicated kernel threads [17]. An elapsed-time estimate must still account for the processors, memory and links used by computation and forwarding. Charge forwarding work per hop under §6.

## 4 Discovery of the Element-Problem Set

The discovery task for B takes as input the first-order formula construction tree of the target problem, the permitted logical decompositions and the agreed applicability conditions, and outputs the element set for the solver to use, the corresponding expression boundaries and the scope of application. The discovery phase checks offline the coverage of the target computation, the solving semantics after rewriting, and the step benefit of the complete arrangement A within the declared scope Ω. If placement or delivery changes, a savings claim for the revised arrangement requires accounting for its changed costs against the same baseline in Ω. When a task satisfies the applicability conditions of a known scheme, the solver may use it directly; other tasks follow the existing path. The solver arranges dependencies, execution and reuse according to the determined B, without re-proving the economy of the partition each time an element is activated.

### 4.1 Proposing Candidates from Execution Records

One line of study is to extract recurring combinations of operations incrementally from existing serial execution records and then locate the candidates on the construction tree of the given first-order formula, stating the corresponding expression and variable bindings. SEQUITUR incrementally extracts repeated fragments from a symbol sequence and allows short fragments to compose longer candidates. Under the paper's register model and its assumption of average constant-time indexing, the time and space needed to process an entire sequence grow linearly with the number of symbols. This bound applies only to processing symbol sequences; applying it to recording, matching and accounting on Turing-machine nodes requires the actual work to be counted separately [3].

The first version targets existential completeness. To state the capability of a discovery method, first give the structural opportunities it covers: within the declared finite representation and permitted rewrites, which decomposition opportunities, once present, are guaranteed to have a corresponding executable arrangement retained by candidate generation and pruning. For example, if the covered objects are same-source repeated terms, the method should state how it identifies their occurrence positions. If it further claims to cover arrangements in which only some readers share, it must state how its candidates cover these choices.

Next give the full-ledger break-even range of the method: for an arrangement actually found, charge the search, rewrite and planning costs incurred up to verification according to §6, and compare it with the original path under the same demands, inputs and initial conditions. Once the first arrangement that delivers with the original semantics and saves steps on the full ledger has been verified, the round may end and be recorded as a successful discovery. If the search has already ended, the executor may also choose between an arrangement known to deliver correctly and the original path according to the steps that must still be paid to complete the remaining demands in Ω. For example, if the E1 heavy case of §6 has R activations remaining and the rewrite cost has not yet been paid, execution after the rewrite needs 2 + 24R steps, while the original path needs 33R steps. Whether this round of discovery breaks even is still judged on the full ledger. A search cost that exceeds the benefit of the arrangement only shows that this ledger has not broken even; asserting that no feasible decomposition exists within the declared scope still requires grounds that cover the scope. If the search ends early without a qualifying arrangement, the solver may proceed directly along the original path.

### 4.2 Judging Granularity from Consuming Positions

Delivery relations kept by the schedule can also be used to discover B. When observing a candidate fragment, if existing delivery relations show that the same intermediate production is also referenced from positions outside the fragment, the location of that result can be listed as a candidate cut point. Keeping the cut point gives external demands a chance to reuse this state directly; merging fragments along the combination relations of the tree saves the separate registration and delivery of internal results. The cue for cutting is whether a result crosses the candidate boundary; the same fan-out number may correspond to different consuming positions. The steps and space used to analyze existing delivery relations, and to collect, keep and bypass or post-process execution records, are all charged to the network as they occur.

If several consuming positions can share one slot write, the discoverer may, on the basis of existing references, account these positions together with the shared production as one candidate arrangement. The loss incurred when a single reader bears the slot-write cost alone is no reason to exclude an arrangement in which several readers share the slot. Larger fragments and inner fragments may both be candidates. When a reuse is evaluated, it must be stated which part of the execution is actually saved. When candidates cover the same work, the saved steps are counted only once. Tree-covering dynamic programming over known rules can help choose combinations for a given expression tree; its minimum-cost conclusion depends on the given rules and on composable local costs. Shared substates, lookups and propagation change the actual cost on the network [4].

### 4.3 Discovering Sharing from Occurrence Positions

Given a finite expression tree, fix the operation semantics and interfaces and perform structural value numbering bottom-up. Constants are keyed by type and value, inputs by binding source, and compound terms by operation, interface and the class numbers of their subterms in input-slot order. Each position looks up the structure table once; if the key content is identical, the class number is reused and the occurrence position is kept. The class of a leaf is determined by its key; once all subterms have been numbered, the key of the parent records exactly all structural differences at this level. Hence, under these rules, every group of same-source structural repetitions is found. For n positions there are n key constructions and n lookups in total, and each key construction, comparison and registration is charged by the actual work.

If α-equivalence is declared to be recognized, binding relations are interpreted relative to the fragments being compared. When the free input x has the same source, the complete formulas ∃y (y·y = x) and ∃z (z·z = x) differ only by renaming internal bound variables and may be placed in the same structural class. When y·y and z·z are taken out on their own, their inputs come from bindings outside their respective fragments and must still be distinguished by source through the interface. Hashing may be used to locate candidates. Before two terms are placed in the same structural class, it must be confirmed exactly that the binding relations and the remaining structure satisfy the declared equivalence rules; both hashing and confirmation are charged. Structural classes serve to discover repetitions; sharing a state record at execution time additionally requires the element identity and complete input binding of §8 [5]. The basic structural key preserves argument order; if commutativity is declared for a binary operation, the two class numbers may be sorted before the key is built, where the semantics of that operation permit.

Occurrence positions identify candidates. Charge each evaluation actually performed on the original path. A skipped branch contributes no evaluation; a loop may evaluate the same occurrence repeatedly. Count logical uses after sharing by active consuming slots. In f(g(x)) + f(g(x)), for example, once the two occurrences of f are merged, both input slots of the addition read the production of f, while the production of g feeds only one input slot of f. The discoverer can accordingly propose an arrangement that shares f; whether existing delivery locations can be reused, whether a separate slot write is needed, and whether the adoption saves net steps are accounted for that arrangement.

The discovery phase may build an index of structurally identical terms while keeping every occurrence position and its original references. The baseline evaluates along the original references. Having selected a repeated term, the discoverer may introduce the equation t = g(x) and replace the selected occurrence positions with the new binding. The new identifier must avoid names already present in the original formula and initial slots, and execution of the rewritten formula must take over the original slots. For example, with t₁ = 244 already present and x = 3, hoisting the two occurrences of x + 1 to t₂ gives t₁ + (t₂ + t₂), which still delivers 252. Whether this rewrite is adopted is accounted separately according to §6.

In the heavy arithmetic case on a single node, within one scope and with every result occupying one word, each occurrence of an inner repeated term is contained in the same larger structural class, and the two classes have the same number of occurrences. Reducing by this containment relation leaves 1 of 15 candidate classes. Replaying all 32,767 original non-empty combinations one by one gives the same optimal difference as the reduced search. The scope of this check is that expression and its permitted hoisting operations [E1].

A directed dependency graph can also provide merging cues. A node set is called a convex subset if every directed path that leaves a selected node and returns to a selected node stays within the selection. The prototype enumerated combinations of size at least two among three remote operators and found the two operators f and h that both read t. There are no edges between them; the input boundary is t and the outputs are f and h. Two independent elements may also share input delivery and, where dependencies allow, return their results in one batch. The figures of 15 and 36 steps in E1 come from the original pricing of that delivery comparison. When re-accounted under the symmetric convention of §6, the resident reads and writes actually incurred at both ends must be stated. Using a graph candidate for B still requires giving the corresponding formula, the executable interface and the accounting of the whole arrangement [E1].

### 4.4 Candidate Expansion and the End of a Discovery Round

Each round of offline discovery fixes a finite computational representation and a finite range of candidates allowed to be examined. Candidates are generated one by one in a fixed order and identified by occurrence positions, boundaries and interfaces in this round's representation; each distinct decomposition is examined at most once. The target problem and its input–output conventions hold throughout the round. A claim that a discovery round can end must also show that every check within the range can complete, for example when the object of replay is a given finite record. If replay runs only up to a given step bound, the conclusion is limited to that horizon.

For example, if the dependencies are a → b → c and a and c are selected together, b must also be included if they are to be executed as one atomic element. Expanding a candidate to its convex hull, i.e., the smallest convex set containing the candidate, proposes one decomposition to be examined within the scope of this round only. Expansion must satisfy fixed-position constraints and preserve the evaluation conditions of branches. If it overlaps existing elements, the replacement is evaluated only when a new, non-overlapping complete partition is explicitly proposed. A multi-rooted fragment must also be rewritable as an element with a clear interface on the formula construction tree, and the rewriting cost is charged to this round.

One plan may cover several inputs. For every input declared to be covered, the branch conditions must be available when the choice is made, and along the computation and delivery dependencies actually in effect in this activation, the plan must deliver with the original semantics. Checking dependencies must also count the inputs needed to compute the conditions. For example, if condition c is known, the true branch requires a before b and the false branch requires b before a; the two orders can each hold. If c must read this activation's production of a, while the false branch requires a to wait for b and b waits for the condition to be decided, then that branch contains an actual circular wait.

If a discovery method relies on mutually exclusive conditions to rule out apparent cycles, it should state in its coverage scope which relations it can recognize. The true and false exits of one decision are naturally exclusive; two activations in a loop may each take a different exit. Whether the exclusivity of different predicates on the same input value can be used depends on the conditions already given in this round or on the reasoning supported by the discovery method.

Elements that start once all their inputs are ready and deliver together at the end must be contracted simultaneously on the unfolded dependency graph; only if the resulting quotient graph is acyclic does an execution order satisfying their dependencies exist. If expansion crosses the boundary, semantics cannot be preserved or the partition cannot be scheduled, the attempt on that candidate ends. Discovery may end when a qualifying scheme is found or when the candidates of this round have all been examined. The generated rewrite is handed to the solver for execution, and no further round of decomposition starts automatically. If no new decomposition is selected, the original path continues [E3].

A candidate dependency graph represents a possible arrangement. C9 asks whether the contracted activations can be ordered under the given dependencies. If batching or coordination across tasks adds waits, include the affected waits in the check (§5.1). Separate topological orders for individual tasks alone do not establish acyclicity of their combined waits.

### 4.5 Occurrence Positions and Element States in Loops

The same structural scan can also record the variables and external state actually read by each class; the cost of maintaining these dependencies is charged to discovery. If the complete input of a fragment stays unchanged within a loop, and evaluation is pure and every actual call terminates and delivers the same result, multiple activations may reuse one evaluation. With zero iterations, or when the branch that uses it is not entered, unconditional evaluation before the loop executes one evaluation more; evaluation may instead occur at the first use. If unconditional hoisting would make paths that originally skipped the fragment execute it too, these added evaluations must likewise be guaranteed to terminate and preserve the original semantics [6].

When judging sharing across branches, availability is checked along the control flow of the given execution representation. If g(x) occurs once in each of two mutually exclusive branches, one activation executes at most one of them, and the original path already evaluates it only once. If an evaluation lies on every path leading to another use, and its input is unchanged and its result still available, the downstream may read it along the original reference. Under two independent conditions, if the known outcome of the earlier branch suffices to tell whether g(x) has already been produced, the plan may reuse that condition and the delivery location; any extra state-table lookup, duplicated control path or communication is accounted as it actually occurs. Lazy Code Motion gives safe-motion conditions and an optimality result (Theorem 4.9) for its control-flow graphs and permitted placement rules. Its method for deciding where a computation can be placed is borrowed here; ACLt evaluates the concrete arrangement according to §6 [7].

The same fragment may occur only once on the construction tree and yet be activated many times within one task. In a conditional branch inside a bounded loop, E2 selects candidates according to the dependencies of the original arithmetic instructions. For this set of side-effect-free arithmetic expressions, x is fixed within the loop and i is the only input that varies across iterations. A fragment that reads only x can be evaluated before the loop and read by the consumers in each round that enters the branch. If the whole fragment depends on i, its invariant subexpressions can still be hoisted, or two evaluations with the same input binding in the same round can be shared. In a case that depends partly on i, a 7-step subexpression was hoisted, saving 116 steps in total. A heavy expression that depends entirely on i used sharing within the round, reducing the number of evaluations in 100 rounds from 200 to 100 and saving 77 steps in total [E2].

## 5 Network Communication and Result Locations

The participants of each task form a local pseudo-fully-connected graph. When paths are available and nodes along them forward as agreed, participants may exchange information directly or through relays. A relay is a role that a logical node assumes on a delivery path. The node may also retain an answer or compute for the same task or another task. One logical result delivery may correspond to reads, forwards and writes on several nodes. A finite task description also allows repeated activation, and the cumulative message volume depends on the actual run.

For dependencies with predetermined delivery locations, upstream and downstream can deliver in a directed manner, saving broadcasts to search for states. If forwarding paths are chosen at planning time, or the underlying layer already has reusable routes, executing each dependency can also save the work of searching for shortest paths again. Knowing the destination only solves location; actual transmission is still counted by the path traversed. For shared demands not covered by the plan, participants may still broadcast existing answers, or announce their locations so that nodes needing them can fetch them. Receivers are determined by demand and assignment, and relay paths may extend across the whole network. A dependency that the same node can satisfy locally may pass the value directly. Indexes, announcements, cache locations and replication methods are optional arrangements.

### 5.1 Waiting Relations of Output Batching

At planning time several productions may be placed into one message. Treat sending this batch message as an event, with edges from every source that must be ready to it and from it to the consumers waiting for the message. Check these events together with the other execution and delivery orders; the batching is adopted only if the whole event graph is acyclic. Example: f(B) → g(A) → h(B) → k(A). If B waits for both f and h to finish before sending the results to A, g never receives the f it needs to start, while h is still waiting for g. In this case f is delivered first in the original order [E3].

```mermaid
flowchart LR
  subgraph one["One computer"]
    A((A)) --> B((B))
  end
  subgraph three["Three devices"]
    AA((A)) --> R((R)) --> BB((B))
  end
```

**Figure 2. Two placements of the same dependency**

On the left, two logical nodes A and B on one computer solve Task 1. On the right, R only forwards for this task. Both placements use A and B for computation. The participating nodes are {A, B} on the left and {A, R, B} on the right. Both placements implement A1 → B1 in Figure 1. Charge communication hops along the actual path. Placing both activations on one logical node also permits serial execution and a local read.

### 5.2 In-Flight Requests and Release of Old Copies

Once the value of a production is determined, its logical delivery location may be redirected to another node holding the same answer. Requests already sent to the old address can still be completed by the old node. E4 keeps the old copy until the end of the task in a single-redirection arrangement. In a finite interleaving experiment with two consumers and one redirection, the strategy of deleting on receipt of the redirection notice produced failing orders in which a request arrived after the deletion. The strategy of keeping the copy until the end completed all enumerated deliveries [E4].

A physical slot in a loop may be reused when the slot holder, based on the schedule or on known delivery events, has established that later legitimate reads can still obtain the original production. For example, if A has fully delivered the result of round 5 to C and no read in the plan depends on A's old slot, A may overwrite it and C can continue computing. If C's old request is still in flight, returning the value of round 6 to it after the overwrite would deliver a wrong result. Merely recognizing that a request is stale does not complete that delivery either.

The number of simultaneously live productions only determines a lower bound on the number of slots needed to hold these values. Even if only the productions of rounds 5 and 7 are live at the same time, their round numbers are equal modulo 2. One may allocate a released slot and pass on its reference, or issue a ring slot again only after its old use has ended. Existing events may serve as the grounds for release; copies kept during waiting are charged to space, and extra acknowledgements, checks or copies are counted as they occur. Tag management and controlled loop unfolding in tagged dataflow machines can serve as a reference [8].

Once existing delivery obligations are secured, a record may be released or kept for later demands within the declared scope. In a loop, this is judged production by production according to actual use. When choosing a retention policy, the case of a known reference sequence, equal-sized pages, fixed capacity and the number of page faults as the objective can follow Bélády's farthest-next-use rule [9]. Being given only the inputs of a batch of tasks does not necessarily mean knowing their branches and concrete access sequences. When answer word lengths or retrieval and recomputation costs differ, the steps and space are still accounted according to §6.

Consider redirection in Figure 2. A can release its copy early if B has received the value in full and the plan establishes that no outstanding or future request still needs that copy. If a request is already travelling through R to A, the existence of a copy at B alone does not establish delivery to that requester. E4 examines completion of old requests; E6 examines delivery by push.

If every request actually sent to the old address must complete delivery before the final output can be produced, and no later legitimate read, including a read by another task, still depends on that old copy, then the holder may release the old copy once it observes delivery of the final output. If an extra notification is sent for this purpose, it is charged by the actual path and message word length. Branches that are skipped have sent no requests and carry no corresponding obligation to wait. If the final output can complete before other in-flight requests, it must be ensured that the original production can still be delivered to those requests.

### 5.3 Perspectives from Complexity Theory

**Table 3　Implications of complexity theory for the solving network**

| Existing theory | Implication for the solving network |
| --- | --- |
| Work and critical path [10] | In an ideal computation DAG, total work and the longest dependency chain each constrain parallel completion time. A memo hit may reduce work or shorten waiting; the two must be observed separately. |
| Communication and data movement [11, 12] | Recording message counts, per-hop processing and data volume separately helps explain where network-wide steps come from. Communication lower bounds for specific algorithms carry premises about storage and computation models. |
| Distributed location [13] | Identifying a state, finding its holder and obtaining a consumable answer are three actions. The message bounds of a location protocol cover only the phase it analyzes. |
| Amortized analysis [14] | Discovery and indexing may incur costs first and be recovered only by later repeated use. Cumulative work can be examined over a request sequence. |

## 6 Network-Wide Steps, Space and Strategy Selection

Time complexity is examined as the total number of steps executed across the network. If two nodes each execute one step at the same time, two steps of work are done. The serial constraint applies to solves on the same logical node. Forwarding may overlap a solve, and each hop still counts toward total work. Estimating elapsed time also requires specifying how these operations use the underlying resources. Operations executed to send, read and save results are attributed to the corresponding nodes; time spent idle waiting and steps actually executed in polling are treated separately.

Space examines the working state, queues, indexes, answers and data in transit kept by the solving network. The candidate measure adopted in this paper accumulates the storage units actually occupied at the same moment and then takes the peak over the observation interval. Shared storage and actual copies must be attributed according to the chosen model. Before a model is fixed, the number of logical nodes by itself says nothing about occupancy.

Task subgraphs within a batch can overlap. If two tasks each consume the same production once, record the evaluation once, retain both uses, and charge delivery along the paths actually taken. If the value belongs to the initial memory in Ω, charge the work incurred in the batch, such as lookup and retrieval. A shared copy occupies space only once at a given instant.

### 6.1 Reference Cost Model for Word Length and Hops

Within one comparison, the pricing of basic instructions, local access and per-hop transmission is fixed. One basic arithmetic or control operation counts 1 step. A local read or write of n words counts α_loc + β_loc·n steps. Key construction is charged by the actual traversal and encoding actions, and the same read or write is counted only once. A message with an n-word payload transmitted over d hops counts d·(α_hop + β_hop·(h_hdr + n)) steps. h_hdr is the word length of the message header and w_addr the word length of an address. The reference instance takes α_loc, β_loc, α_hop, β_hop, h_hdr and w_addr to be 1, 1, 4, 1, 1 and 1. The per-hop cost covers packing, relaying and unpacking. When a resident slot is actually read before sending, or resident storage is actually written after receiving, the corresponding action is charged separately by word length. Inputs and outputs follow the same rule; data consumed directly are counted only by the operations that actually occur. A comparison must state where each value is stored.

Within the observation interval, resident objects on nodes are accumulated copy by copy by word length, and in-flight messages count toward the space occupied at the same moment by their headers and payloads. When a peak is recorded, the objects and phases included must be stated. For example, the space column of E2 records the execution-phase accumulator, inputs, iteration variable and strategy slots; the structural index of the discovery phase belongs separately to the discovery workspace [E2].

### 6.2 Net Step Contribution of a Decomposition

Before comparing, declare in Ω the demand scope, the initial state and the original execution arrangement. If state or copies left by one task affect the next, account by the declared input sequence; if the total depends only on how many times each input occurs, it may be summed by counts. Every input declared to be covered must be delivered correctly. A claim of net saving for a whole batch of tasks is accounted over the whole batch; a claim that every input saves steps when executed alone requires grounds for each.

Under the same demands, inputs and solving semantics, account for the execution saved by reuse and the execution added in order to discover and use B. When the saved steps exceed the added steps, the net step contribution is strictly negative. The comparison uses the original solving process of the same element state; no separate solving algorithm is needed. The object of accounting is the cumulative contribution of the whole execution arrangement A within the agreed scope relative to the original path. When comparing finite net steps of complete tasks, both sides must be able to complete the agreed deliveries and obtain finite step counts under the same convention. Discovery, misses or forwarding may incur costs first. When a batch of tasks jointly reuses one plan, the discovery cost within that scope is counted once, as actually incurred. Net benefits claimed for several scopes are accounted separately. The steps actually added to identify repeated terms, introduce t, keep references or maintain delivery mappings for possible later redirection are counted in W⁺, and the storage they occupy is counted in space. If the original representation already contains t, reusing that reference accounts only for the work actually added. Costs already paid must be counted even if no redirection ever happens; only steps actually saved are counted in W⁻.

γ takes values in [0, 1]. When comparing decompositions with a net step benefit, it may further express a preference for space. The closer γ is to 0, the more weight is given to further reducing network-wide steps; the closer to 1, the stronger the preference for saving space. A difference of zero means a tie, and a positive difference means that work has been added under this comparison. The eligibility of an existing path to execute is determined by the solving semantics and dependency conditions. The concrete trade-off function, the switching points between schemes and the observation interval remain to be determined.

### 6.3 Discovery Cost and Plan Reuse

When solving proceeds directly along the original path and no discovery is started, the discovery cost of this run is zero. If discovery has been started and the final decision is to keep the original formula, the indexing, comparison and search already done are still counted in W⁺. For example, the light case returns 17, and both discovery methods give up rewriting. With branch and bound, this discovery is charged 12 steps; with structural reduction, 47 steps. The two figures belong to their respective methods [E1].

In the heavy repeated-term case consisting of 15 basic operations, the original path executes 33 steps each time. After hoisting, 15 fewer basic operations are executed, one slot write and two slot reads cost 6 steps, and each execution saves 9 steps net. Generating the binding costs another 2 steps. If the same plan is discovered once and rewritten once, and every activation saves 9 steps, then with the reduction search cost of 367 steps recorded by the prototype, the first activation spends 360 steps more in total, 41 activations break even, and 42 activations save 9 steps in total, the first point at which the strictly negative condition holds. The 42 activations here give the break-even point for this discovery method under the reference cost model. Which repeated structures the algorithm is guaranteed to cover is stated separately according to §4 [E1].

On the same input of E1, the execution saving of one activation, after deducting the 2-step rewrite, leaves 7 steps to offset discovery cost. A full round of naive branch-and-bound search actually spent 748,448 steps, so the full-ledger difference for a single activation is +748,441 steps. If the search has ended and the rewrite has not yet been paid, executing the original path once at that point takes 33 steps, while execution after the rewrite takes 2 + 24 = 26 steps. Choosing the rewrite at that point saves 7 steps, while the full ledger of the whole round remains +748,441 steps. The log records only the total search cost of the round; computing how much early stopping could save would require knowing the steps already spent when the first qualifying arrangement was verified [E1].

The step counts here follow the prototype's reference ledger. Search is counted by actions such as node visits, ancestor checks and candidate replays, in which the recursive operations of building structural keys have not yet been itemized. Exhaustive search was run separately as an experimental control. Before break-even counts are used for engineering decisions, the steps must be rechecked against the discovery program actually deployed, and the number of reuses of the same plan verified within the agreed demand scope.

### 6.4 Delivery Replay of One Plan on Two Inputs

A generated decomposition plan can be used directly for the next input with the same computational representation and interface, re-evaluating with the new input. An extended replay of E2 discovers, rewrites and plans only once, using E2's preparation prices of 818, 7 and 2 steps for the three items. Each of the two tasks executes 50 rounds and delivers the loop accumulator to C₁. When the second branch is enabled, C₂ takes twice the same production, and the final output is the sum of the results of the branches actually enabled [E4].

C₁ first obtains A's address. After the accumulator is copied to B and the location is redirected, A still completes C₁'s in-flight request. With input x = 3, C₂ obtains the result from B first and C₁ completes afterwards, giving the final output 114225. With input x = 4, C₂ is skipped and only C₁ fetches the value, giving 47675. Both agree with the output of evaluating the original formula round by round. The replay checks each time that no request remains pending when the final output appears, and then releases A's copy.

E5 places these two inputs on one timeline of steps and space. A is three hops from B, C₂ is co-located with B, B initially holds no copy, and an answer occupies one word. The original path uses 3,778 steps over the two rounds. Reusing the same arithmetic plan, fetching both rounds from A uses 1,575 steps; if A, when producing, already knows from the schedule whether C₂ participates and copies only when needed, it uses 1,563 steps. Relative to the original path this saves 2,215 steps in total, of which this delivery choice saves 12; if reading a schedule flag costs another 2 steps per round, delivery still saves 8 steps. The script presets 87 words for the discovery index, which together with the 4-word plan gives a model peak of 91 words in the discovery phase. The original replay allocates and frees message space within each send event, and the execution-phase peak of all five arrangements is 10 words. Another replay keeps C₁'s request in flight until it is handled; the execution-phase peaks of fetching from A and of copying on demand are then 12 and 11 words, while the two-round totals remain 1,575 and 1,563 steps [E5].

For the same batch of inputs in E5, if both rounds copy to B in advance, the total is 1,587 steps, still saving 2,191 steps relative to the original path. Fixing the arithmetic plan and comparing only the delivery choice, copying in advance versus fetching both rounds from A saves 12 steps at x = 3 and spends 24 more at x = 4, 12 more in total. Where such a comparison exists, the increase or decrease brought by one choice can be listed separately; whether to adopt it is still decided by the full ledger of the whole arrangement within Ω [E5].

E6 enumerates the finite message interleavings of x = 3 in the same three-hop topology with one-word answers. If C₂, when ready, pulls whenever it sees B lacking the value, 189 of 199 interleavings issue a pull request; if the schedule has already directed C₂ to wait on the delivery slot on B, all 30 interleavings consume exactly once without an extra pull request, each using 48 steps in the delivery phase. Counting branch notifications over the two rounds x = 3 and 4: when both sides know the branch, when only A knows it, and when only B knows it, the two-round delivery difference of planned push relative to pure pull is −12, −30 and +24 steps respectively [E6].

### 6.5 Break-Even Conditions within One Task

E2's single-node comparison launches only one task. The discoverer accumulates the operation counts of subexpressions while traversing the construction tree, and counts candidate screening and selection as search. The 33-step fragment selected by S1 within the branch body has only one occurrence position. Search costs 818 steps, rewriting 7 and planning 2, 827 steps in total. Computing once before the loop and writing a one-word slot costs another 35 steps. Each entry into the branch reads the slot for 2 steps and saves the original 33 steps of computation.

Let k be the number of times the branch is actually entered in 50 rounds. Under this input, the reference cost model and the unconditional hoisting scheme, the full-ledger difference is 862 − 31k steps. For k = 27, 28 and 29 the replay gives +25, −6 and −37 steps, and both paths deliver the same accumulator value. When all 50 rounds enter the branch, 688 steps are saved net. The applicability condition given by the discovery phase is therefore k ≥ 28. For task ranges known in advance to satisfy this condition, the arrangement may be adopted directly; when only the loop bound is known, a lower bound on the number of entries must still be determined from input constraints or branch semantics. The solver executes the predetermined arrangement without online hit-rate statistics [E2]. If execution switches back to the original path, the batch retains the discovery, rewriting and evaluation steps already spent; the switch and remaining execution are charged as incurred. The expression 862 − 31k describes the arrangement that hoists unconditionally from the start.

E3 compares element boundaries under conditions in which both arrangements can share inputs and batch deliveries. When both demands have the same inputs, the scheme with separate keys uses 85 steps and the scheme with a merged key 69 steps. If only h's extra input changes, the independent f can still hit, whereas the merged key changes; the heavy-f case increases from 136 to 140 steps. These differences serve to compare two candidate arrangements; the net benefit relative to the original path is still accounted within the same Ω [E3].

### 6.6 Further Research

E5 gives full accounting of the two tasks above under specified arrangements, and E6 gives delivery accounting under finite asynchronous interleavings. Generalizing to other tasks and topologies still requires counting the copying, location and transmission actually incurred on one timeline, and recording the lifetimes of discovery indexes, plans, copies and in-flight messages. If the original arrangement already solves only once, adding a consumer cannot be counted as another recomputation saving. If locations obtained during scheduling are reused, the relocation actually saved must be checked. The steps of state-key construction, table lookup and maintenance, consumer registration, and retrieval and delivery of answers are all charged to the network; the storage occupied by table entries and delivery records is counted in space.

Before completeness is formalized, the task and input scope, the permitted partitions and the criteria for comparing steps must still be agreed. The condition of E2 applies only to the specified bounded loop, inputs and hoisting strategy. Generalizing to other task families requires determining their legal rewrites, initial memory, state identification rules, coverage scope and actual metering.

## 7 Glossary of Project Terms

### 7.1 Expressions and Objects of Solving (§2, §4)

**Leaf problem**　An atomic problem at the lowest level of the first-order formula construction tree, corresponding to the atomic formula at one leaf node. If the same formula occurs twice, there are two construction positions.

**Element problem**　An expression selected on the construction tree as a unit of independent solving and reuse in a given arrangement. It may cover one or more leaves. The selected subformula and its input–output interface together identify the element.

**Element-problem set B**　A set of element problems determined in the discovery phase within the agreed scope of application. The solver executes and reuses along the determined expression boundaries.

**Element state**　Under a common execution semantics, an element problem together with its complete input binding. The binding includes external state that affects the result. One state may serve several construction positions.

**Construction position**　One occurrence of a subformula in the first-order formula construction tree. Assembly uses it to determine which expression and which input slot use the result.

**Explicit same-source sharing**　The dependency structure already indicates that several input slots refer to the same upstream production. Scheduling keeps each slot and points them to the same logical delivery location.

### 7.2 Dependency and Location (§3)

**Full solving graph**　The graph of solve activations and data dependencies distinguished by consuming slot. Activations retain their identity even when executed by the same logical node.

**Task pseudo-DAG (pseudo-DAG)**　The subgraph of the full solving graph consisting of activations and dependencies unfolded for one task instance. Activations in different iterations remain distinct.

**Logical delivery location**　A location agreed at planning time for an upstream production. The provider delivers to it and the consumer takes from it; the execution arrangement determines the node that actually hosts it.

**State compression**　Representing an upstream state dependency by a predetermined logical delivery location when planning the solving order. The concrete input and value may not yet have been produced.

### 7.3 Execution and Communication (§3, §5)

**Logical node**　An entity that can compute, forward and serve stored state. Solves on one node are serial. A physical device can host several logical nodes.

**Participating nodes**　The set of logical nodes that actually compute, forward or serve stored state for one task instance. A node performing several roles occurs once in the set.

**State key**　The basis for table lookup that identifies an element problem and its complete input once the input is bound. The steps needed to form the key are charged to the network.

**Local state table and state record**　A table that a single task can query during scheduling. Each record associates an identified element state with a solving item or with the location of an existing answer.

**Local pseudo-fully-connected graph**　The communication network delimited by task participation. When paths are available and relays forward as agreed, participants can exchange results directly or indirectly.

### 7.4 Network-Wide Accounting and Selection (§4, §6)

**Network-wide steps**　The sum of steps actually executed by all nodes within the agreed scope, including the steps consumed by solving, discovery, location and delivery.

**Net step contribution**　Within the agreed scope, the network-wide steps added by discovering and executing arrangement A relative to the original path, minus the steps actually saved. A strictly negative value means that the decomposition saves steps cumulatively within the declared scope.

**Space-preference parameter γ**　Takes values in [0, 1]. When comparing decompositions with a net step benefit, values closer to 0 weigh step savings more, and values closer to 1 prefer saving space.

**Completeness of the discovery algorithm for B**　In this paper, existential completeness. State the structural opportunities the algorithm covers, and state for which demands an arrangement it finds saves steps net when accounted with the method's actual costs. Discovery need only deliver one arrangement satisfying both conditions.

**Comparison context Ω**　Records, under the same solving semantics, the demands and input sequence, the initial memory, the network topology and given locations, the original execution arrangement and the metering convention.

**Execution arrangement A**　Consists of B, scheduling and optional placement, and the delivery strategy. Locations given by the problem belong to Ω; locations that can be chosen are recorded with the arrangement.

**Preparation cost W_prep**　The sum of the steps actually incurred by discovery search, representation rewriting and planning binding, each counted once.

## 8 Mathematical Notation and Definitions

### 8.1 Formulas, Occurrence Positions and Leaves

Take a task q ∈ P and fix its given first-order representation φ. L still denotes the finite basic instruction set. Write Tφ = (Vφ, Eφ, rφ) for the formula construction tree of φ, where Vφ is the set of occurrence positions of subformulas, rφ is the root, and (u, v) ∈ Eφ means that v is the position of an immediate subformula of u. Write φ│v for the subformula at position v.

Leaf(Tφ) = {v ∈ Vφ ∣ there is no w ∈ Vφ with (v, w) ∈ Eφ}. Each such v corresponds to one occurrence of an atomic formula and its leaf problem. Different positions may carry literally identical subformulas; the internal structure of terms is not included in Eφ. Write further Pos_term(φ) for the set of occurrence positions of terms: each position is identified by the occurrence position of the atomic formula it belongs to and by the sequence of argument slots leading to the term. §4 numbers terms or introduces bindings at these positions; the formula construction tree still has atomic formulas as its leaves.

### 8.2 Elements, States and Answers

Let b ∈ B denote an element problem selected in the discovery phase. Write (v, b) to record that this decomposition adopts b at position v. This keeps the occurrence position of the expression and also allows several positions to adopt the same element. The selection of B and its economic significance are discussed in §4 and §6.

Following the interface b = (ψ, I, O) of §2, X(b) is the set of legal assignments to I. When O is empty, Y(b) is the truth-value domain; when O is non-empty, Y(b) is usually taken as the product of the value domains of the output variables, with components labeled by variable name. If the interface provides for delivering “no solution”, the answer domain also contains that separate marker. Once the execution semantics is fixed, s = (b, x) denotes the element state determined by x ∈ X(b). The set of all such states is written S = {(b, x) ∣ b ∈ B, x ∈ X(b)}. The input binding covers the input components among the free variables as well as the declared external read state.

Write F_b : X(b) ⇀ Y(b) for the partial function evaluated by b. If an answer is produced on this input, write a = F_b(x). The symbol ⇀ allows evaluation to have no result on some inputs. For s = (b, x) and s′ = (b′, x′), identical states means b = b′ and identical complete bindings; this notation expresses state identity and does not require the solver to decide online whether two arbitrary programs are equivalent.

### 8.3 Dependency, Location and Nodes

In the full solving graph for a common observation scope, U denotes the set of productions and C the set of consuming input slots. The partial map src : C ⇀ U records known sources generated within the scope; src(c) = u means that the answer of u feeds slot c. Write Act for the activations of the full solving graph in that observation scope. The map gen : U → Act sends a production u to the activation that generates it, and own : C → Act sends an input slot c to the activation that uses it. For each slot c in the domain of src, the data dependency edge between activations is gen(src(c)) → own(c). §4 simultaneously contracts the selected groups of activations on the unfolded graph formed by these edges. Each activation has its own productions; several activations in a loop may correspond to the same construction position.

Let G be the full solving graph. Selecting the vertices and edges used for an execution ρ of task q yields the subgraph G_ρ ⊆ G. Each edge retains its consuming slot c: a single production filling both operands of an addition gives two uses. Inputs or initially stored answers produced outside the observed scope enter as boundary inputs. The boundary supplies the slot with a value or a valid reference. Such a slot has no internal src entry and requires no generating activation in Act. Conditional edges may guide planning before activation; the realized subgraph contains the dependencies that took effect.

Λ denotes the set of logical delivery locations. For a planned production, loc : U ⇀ Λ assigns its delivery location. Recording p = loc(src(c)) for slot c at planning time represents this dependency before the input value exists. This is state compression. If both slots have a defined internal source with a planned location and src(c₁) = src(c₂), the two slots share the delivery location of that production while each keeps its own assembly role.

N denotes the set of logical nodes. For an execution time t, Hₜ ⊆ Λ × N records the hosting relation; (p, n) ∈ Hₜ means that node n hosts location p at that time. For the same n, the execution intervals occupied by its solves are pairwise disjoint. Directed paths in the communication graph describe the actual forwarding between nodes; src, loc and Hₜ express data source, planned location and actual hosting respectively.

Execution placement identifies the logical node running an activation. Hₜ identifies holders at time t. Copying or redirection can change the holders while gen continues to identify the original activation. Mapping the activations of the task subgraph to N by execution placement gives the nodes performing those computations. Include the nodes that actually forward or serve stored state to obtain the participating nodes. For example, an answer supplied from initial memory counts its serving node as a participant without charging a new evaluation of the stored answer.

If an element reads an immutable object T, its binding may use a source reference sufficient to identify that production uniquely. The physical slot holding T may be reused, and the meaning of the reference must be preserved according to §5. Across tasks, an existing stable and resolvable immutable version identifier may likewise be used; when a record is located by a content fingerprint, the corresponding interface and binding must be confirmed. The extra cost of generating and checking identifiers is charged to the phase in which it actually occurs. When the available information is insufficient to form a complete binding, solving may still proceed along the original path.

K denotes the set of state keys. When the available information suffices to identify the complete state, write κ(s) ∈ K. A key used for direct hits must distinguish different interfaces and complete input bindings. If a digest is used to locate candidate records, it must still be confirmed that they correspond to the same state before their answers are reused. loc may be defined before the complete input binding; the use of κ(s) requires that the complete state is already identifiable. The concrete encoding and the steps needed for lookup are accounted by the actual arrangement.

### 8.4 Network-Wide Steps, Space and Preference

In comparison context Ω, write A₀ for the original execution arrangement and A for a candidate arrangement. Let W_prep = W_search + W_rw + W_plan, corresponding to search, rewriting and planning. Taking the execution steps of the original path as the baseline, ΔW(A, Ω) = W_prep + W_run(A, Ω) − W_run(A₀, Ω) = W⁺ − W⁻. W⁺ sums the work added by this decomposition, and W⁻ sums the work of the original path actually saved. Work common to both sides cancels. ΔW(A, Ω) < 0 means that the whole decomposition saves steps cumulatively within Ω. A₀ can be executed directly. When a given rule determines A uniquely from B, this may be abbreviated ΔW(B, Ω). If the same plan is prepared only once and each execution has the same net difference δ, the cumulative difference over R activations is W_prep + R·δ.

Under the word-length convention of §6, M(t) is the sum of the word lengths of resident objects and of in-flight messages at time t. The peak over a finite observation interval J is max{M(t) ∣ t ∈ J}. γ ∈ [0, 1] adjusts the space preference among candidate decompositions with a net step benefit. The concrete trade-off function and the completeness criteria on target task families remain to be determined.

## References

[1] GALLIER J, QUAINTANCE J. Introduction to the Theory of Computation[EB/OL]. University of Pennsylvania lecture notes, version of 2025-04-09: §4.6, Definition 4.14, Theorem 4.8, p. 145 [2026-11-28]. https://www.cis.upenn.edu/~cis5110/notes/tcbook-comp.pdf

[2] LLVM Project. LLVM Language Reference Manual: ‘phi’ Instruction[EB/OL]. [2026-11-28]. https://llvm.org/docs/LangRef.html#phi-instruction

[3] NEVILL-MANNING C G, WITTEN I H. Identifying hierarchical structure in sequences: a linear-time algorithm[J]. Journal of Artificial Intelligence Research, 1997, 7: 67-82. DOI: 10.1613/jair.374

[4] FRASER C W, HANSON D R, PROEBSTING T A. Engineering a simple, efficient code-generator generator[J]. ACM Letters on Programming Languages and Systems, 1992, 1(3): 213-226

[5] MAZIARZ K, ELLIS T, LAWRENCE A, et al. Hashing modulo alpha-equivalence[C]//Proceedings of the 42nd ACM SIGPLAN International Conference on Programming Language Design and Implementation (PLDI ’21). New York: ACM, 2021: 960-973. DOI: 10.1145/3453483.3454088

[6] LLVM Project. LLVM’s Analysis and Transform Passes: licm — Loop Invariant Code Motion[EB/OL]. [2026-11-28]. https://llvm.org/docs/Passes.html#licm-loop-invariant-code-motion

[7] KNOOP J, RÜTHING O, STEFFEN B. Lazy code motion[C]//Proceedings of the ACM SIGPLAN 1992 Conference on Programming Language Design and Implementation (PLDI ’92). New York: ACM, 1992: 224-234. DOI: 10.1145/143095.143136

[8] CULLER D E. Resource management for the tagged token dataflow architecture[R]. Cambridge, MA: MIT Laboratory for Computer Science, 1985. MIT/LCS/TR-332

[9] BÉLÁDY L A. A study of replacement algorithms for a virtual-storage computer[J]. IBM Systems Journal, 1966, 5(2): 78-101. DOI: 10.1147/sj.52.0078

[10] BLUMOFE R D, LEISERSON C E. Scheduling multithreaded computations by work stealing[J]. Journal of the ACM, 1999, 46(5): 720-748

[11] CULLER D E, KARP R M, PATTERSON D A, et al. LogP: a practical model of parallel computation[J]. Communications of the ACM, 1996, 39(11): 78-85

[12] BALLARD G, DEMMEL J, HOLTZ O, et al. Minimizing communication in numerical linear algebra[R]. Berkeley: EECS Department, University of California, Berkeley, 2011. UCB/EECS-2011-15

[13] STOICA I, MORRIS R, KARGER D, et al. Chord: a scalable peer-to-peer lookup service for internet applications[C]//Proceedings of ACM SIGCOMM 2001. New York: ACM, 2001: 149-160

[14] SLEATOR D D, TARJAN R E. Amortized efficiency of list update and paging rules[J]. Communications of the ACM, 1985, 28(2): 202-208

[15] Linux Kernel Documentation. Completions[EB/OL]. [2026-12-01]. https://docs.kernel.org/scheduler/completion.html

[16] Linux Kernel Documentation. EEVDF Scheduler[EB/OL]. [2026-12-01]. https://docs.kernel.org/scheduler/sched-eevdf.html

[17] Linux Kernel Documentation. NAPI[EB/OL]. [2026-12-01]. https://docs.kernel.org/networking/napi.html

## Appendix A　Experiments and Reproduction Materials

The main text cites the following project experiments as [E1]–[E6]. The experiment materials are published with the ACLt repository, and the paths below are relative to its study/element-memoization/experiments directory. The scripts use only the Python standard library and can be run directly from the repository root; the directory is described in study/element-memoization/README.md. Each experiment is a prototype check within a finite scope, and its figures depend on the reference cost model and settings used by its script.

**[E1]** Project experiment “Zero-probe discovery prototype v0.2”, 24 November 2026. Report: E1/zero-probe-discovery-v0.2-20261124.md. The same directory holds the zero-probe-convex-discovery script and replay log of the same date.

**[E2]** Project experiment “Full-ledger break-even of zero-probe discovery in bounded loops and conditional branches under a single task launch”, revised 24 November 2026. Report: E2/e2-loop-branch-discovery-20261124.md; the script and log of the same name are in the same directory. Metering draft: E2/word-hop-baseline-spec-v0.19-20261124.md.

**[E3]** Project experiment “Element-merging ledger with delivery batching removed, quotient-graph acyclicity check, forbidden nodes in convex hulls and partial-function safety comparison”, 25 November 2026. Report: E3/e3-element-merge-and-schedulability-20261125.md; the script and log of the same name are in the same directory; the delivery-waiting counterexample and its review: E3/v0.20-decisions-review-r2-20261125.md.

**[E4]** The finite interleaving experiment with a single redirection: E4/redirect-reclaim-check-20261126.py, with its log in the .log file of the same name. The fixed-order replay across two inputs: E4/plan-reuse-delivery-20261127.py, with its run log in E4/plan-reuse-delivery-rerun-20261128.log; the arithmetic representation and pricing follow [E2].

**[E5]** Schedule-gated copying and two-round timeline accounting: E5/e5-schedule-gated-delivery-timeline-20261127.md; the script and log of the same name are in the same directory. The in-flight timing comparison: E5/e5-payload-inflight-check-20261127.log (with hold_c1_req set to true); its script is the .py file of the same name.

**[E6]** Asynchronous interleavings of push and pull delivery and branch-coordination accounting: E6/e6-push-pull-race-interleaving-20261127.md; the script and log of the same name are in the same directory.

## Appendix B　Revision History

Summaries of the revisions of each draft version. “This version” refers to the draft version of the time, and R numbers are the reference numbers used in the drafts.

- **v0.3** Established element states, transition relations, memoized evaluation and local communication as the basis of the version.
- **v0.4** Revised the discovery of B, the execution semantics of nodes and the economic criterion.
- **v0.5** Incorporated the local state table assumption, planning-time state compression and their effects on granularity discovery and step accounting.
- **v0.6** Made explicit that leaf problems and element problems are both defined on the first-order formula construction tree.
- **v0.7** Added the pseudo-DAG organization of a single problem.
- **v0.8** Made explicit that state compression means representing dependencies by predetermined locations at planning time, and distinguished it from request merging at execution time.
- **v0.9** Made explicit that planning preserves existing sharing relations.
- **v0.10** Completed the conditions for using the local state table, and made explicit the goal and output of the discovery algorithm and the responsibility for network-wide accounting.
- **v0.11** Added the glossary of project terms and unified the step-counting convention for state-key construction.
- **v0.12** Made explicit the atomicity of leaf problems at the level of formula decomposition.
- **v0.13** Added mathematical notation and definitions.
- **v0.14** Added decision and solving interfaces for elements.
- **v0.15** Updated reference R1 on encoding execution records.
- **v0.16** Unified the terminology of step accounting, and recorded the cost of representation-level rewriting and the pending identification and metering rules.
- **v0.17** Made explicit the conditions for direct execution and the redirection purpose of keeping t.
- **v0.18** Added the retention of existing references, the reduction of finite candidates and the convex-subset experiment, and distinguished the discovery costs of direct execution, abandoned rewriting and repeated reuse of a plan.
- **v0.19** Incorporated the reference cost model for word length and hops, the accounting convention for complete arrangements, and the applicability condition and boundary replay of the bounded loop after the revision of E2.
- **v0.20** Confirmed offline discovery, optional output batching, finite candidate expansion and symmetric charging at both ends of a message, and made explicit the evaluation scope of decomposition benefit and the end condition of a discovery round.
- **v0.21** Made explicit the existential-completeness goal within a finite candidate range, and added the conditions and replay records for cross-input plan reuse, in-flight delivery and release of old copies.
- **v0.22** Made explicit that discovery may end once the first qualifying decomposition is found, and explained how candidates sharing a slot write are accounted as a whole.
- **v0.23** Clarified the search step convention of E1, and added the two-round full accounting of E5 and the finite asynchronous delivery comparison of E6.
- **v0.24** Distinguished the structural opportunities covered by a discovery method from that method's full-ledger break-even range.
- **v0.25** Added the coverage of structural value numbering, the count of consuming slots after sharing, and the evaluation-placement conditions in branches and loops.
- **v0.26** Made explicit the passing of production references by actual activation in loops, and the conditions for reusing physical slots under late requests.
- **v0.27** Made explicit the conditions for correct delivery of cross-input plans in every run, and the convention of accounting overall benefit over a demand scope declared in advance.
- **v0.28** Made explicit the joining and delivery of in-progress records, the step counting of duplicate solving, the retention of completed records and the identification of immutable inputs.
- **v0.29** Distinguished remaining route-selection cost from full-ledger benefit, and revised the space-replay convention, structural classing, termination conditions and dependency notation.
- **v0.30** Completed the ownership maps between productions and activations, and made explicit that after search the execution costs are compared by the remaining demands in Ω.
- **v1.0 (sealed)** Finalized from v0.30 in academic paper format: added the abstract, keywords, introduction and main-results table; numbered sections and tables; numbered references in order of first citation with complete bibliographic data; added the affiliation, copyright notice, author contributions and data availability statements; issued this English edition. The conclusions of the main text are identical to v0.30.
- **v1.0.1** Appendix A and the Data and Code Availability statement now give paths in the ACLt repository, where the experiment materials are published; the copyright holder is now 北京凌矩阵科技有限责任公司. The main text is identical to v1.0.
- **v1.0.2** Illustrated the construction tree, pseudo-DAG and local pseudo-fully-connected graph; aligned the granularity definitions and specified E1’s discovery method and break-even conditions in the abstract.

- **v1.0.3** Defined the task pseudo-DAG as a subgraph, revised Figures 1 and 2, corrected evaluation accounting in C3 and the release condition in C13, and clarified the scope of C9 and cross-task accounting. Added delivery-driven readiness and a first scheduling policy in §3.3.

## Author Contributions

- **Inpac**: conceived the research and its core concepts; set all definitions, constraints and methodological principles; ruled on the choices in each version and confirmed the derived results in the main text; finalized the paper.
- **Codex**: took part in the theoretical discussion; wrote and revised the manuscript version by version; wrote the cross-input delivery replay script.
- **Gemini**: proposed experimental designs; produced the scripts, logs and reports of experiments E1–E3, E5 and E6.
- **Claude**: reviewed each version of the manuscript; constructed counterexamples and verification experiments (including E4 and several re-check scripts); checked the cited literature; translated the English edition.

Codex, Claude and Gemini are artificial intelligence systems that took part in this research. All definitions, derived results and choices in this paper were confirmed by Inpac.

## Data and Code Availability

The experiment scripts, run logs and experiment reports are published with the ACLt repository under study/element-memoization/experiments; the location of each experiment is listed in Appendix A. The repository is at https://github.com/ZeroMatrixTech/ACLt, and these materials are licensed under the Apache License 2.0. The original texts of the cited works consulted during checking are third-party copyrighted material and are not distributed with the repository; their sources are given in the References.
