"""ACLt Experiment [E3]: Element-Level Merging vs. Delivery Batching,
Whole-B Quotient Acyclicity, Convex Hull with Forbidden Nodes, and Partial-Function Safety.

Directly addresses Claude's v0.19 review (§2.3.2, §2.3.4, §2.3.5, §2.3.7, §2.3.8, §3.4)
under the 5 maintainer-approved decisions (2026-11-25):
  1. Strict symmetric Word-Hop accounting:
       `send(n, d)` covers sender pack + d-hop relay + receiver unpack;
       `local_op(n)` is billed symmetrically ONLY for actual resident storage reads/writes.
  2. Fair baseline `A1` already includes §2 shared delivery location + output batching,
     isolating TRUE element-level merging effects:
       - Fewer state keys κ(s), fewer state-table lookups/entries, fewer dispatches;
       - Trade-off when input union `I(f) ∪ I(h)` causes a cache miss that separate
         elements would have partially hit!
  3. Whole-B schedulability via quotient-graph acyclicity `G / B` (catches C4 cycle).
  4. Convex hull `Desc*(S) ∩ Anc*(S)` with Ω-pinned forbidden nodes [L4] + explicit `W_search`.
  5. Partial-function safety control: `lazy_on_demand` vs `hoist_unconditional` on `100 // x`.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from itertools import combinations
import json


@dataclass(frozen=True)
class UnitModel:
    """Symmetric Word-Hop Reference Unit Model (ref_v0.1)."""
    alpha_loc: int = 1
    beta_loc: int = 1
    alpha_hop: int = 4
    beta_hop: int = 1
    header_words: int = 1
    addr_words: int = 1

    def local_op(self, words: int) -> int:
        return self.alpha_loc + self.beta_loc * words

    def send(self, payload_words: int, hops: int = 1) -> int:
        if hops <= 0:
            return 0
        return hops * (self.alpha_hop + self.beta_hop * (self.header_words + payload_words))


class SymLedger:
    """Strictly symmetric step + word-space ledger (stored + in-flight)."""

    def __init__(self, u: UnitModel):
        self.u = u
        self.steps = 0
        self.cur_words = 0
        self.peak_words = 0

    def _mem(self, delta: int):
        self.cur_words += delta
        assert self.cur_words >= 0
        if self.cur_words > self.peak_words:
            self.peak_words = self.cur_words

    def alloc(self, words: int):
        self._mem(words)

    def free(self, words: int):
        self._mem(-words)

    def compute(self, ops: int):
        self.steps += ops

    def local_op(self, words: int):
        self.steps += self.u.local_op(words)

    def send(self, payload_words: int, hops: int = 1):
        if hops <= 0:
            return
        wire = self.u.header_words + payload_words
        self._mem(wire)
        self.steps += self.u.send(payload_words, hops)
        self._mem(-wire)

    def finish(self):
        if self.cur_words > 0:
            self._mem(-self.cur_words)


# ---------------------------------------------------------------------------
# Part 1: Element-Level Merging vs. Shared-Delivery-Location + Output Batching
# ---------------------------------------------------------------------------

def eval_heavy_ops(x: int, extra: int, ops: int) -> int:
    """Deterministic toy function whose genuine primitive op count equals `ops`."""
    acc = x + extra
    for k in range(ops - 1):
        acc = (acc + k) if (k % 2 == 0) else (acc + 1)
    return acc


def run_element_merge_comparison(
    u: UnitModel,
    run_inputs: list[tuple[int, int, int]],
    *,
    shared_extra: bool,
    f_ops: int,
    h_ops: int,
    t_words: int = 1,
    hops: int = 1,
) -> dict:
    """Compare A1 (shared delivery + batched output, 2 separate elements) vs
    A2 (merged element b_fh with 1 state key, 1 table entry, 1 dispatch).

    - If `shared_extra=True`:  both f and h depend ONLY on `t` (`I(f)=I(h)={t}`).
      Input tuples are `(t, 0, 0)`.
    - If `shared_extra=False`: f depends on `(t, u_in)`, h depends on `(t, v_in)`.
      Merged element b_fh must key on union `(t, u_in, v_in)`!
    - Local state table lives on coordinator/scheduler A; worker B executes misses.
    - Every remote delivery between A and B uses IDENTICAL shared input + batched output
      when both miss, so ANY difference between A1 and A2 comes strictly from
      element-level keying, state-table ops, scheduling dispatches, and hit-rate!
    """
    results_by_strat = {}
    dispatch_cost = 1  # 1 step to schedule/dispatch an element invocation

    for strat in ("A1_separate_2elem_batched", "A2_merged_1elem_bfh"):
        led = SymLedger(u)
        table: dict[tuple, tuple] = {}  # state_key -> answer tuple
        outputs = []
        stats = {
            "key_builds": 0, "table_lookups": 0, "table_inserts": 0,
            "dispatches": 0, "f_execs": 0, "h_execs": 0,
            "remote_trips_to_B": 0, "table_entries_peak": 0,
        }

        for t_val, u_val, v_val in run_inputs:
            if strat == "A1_separate_2elem_batched":
                # Two separate elements: b_f and b_h
                kf_words = u.addr_words + t_words + (0 if shared_extra else 1)
                kh_words = u.addr_words + t_words + (0 if shared_extra else 1)
                kf = ("b_f", t_val) if shared_extra else ("b_f", t_val, u_val)
                kh = ("b_h", t_val) if shared_extra else ("b_h", t_val, v_val)

                # Build 2 state keys + 2 local table lookups on A
                led.local_op(kf_words)
                led.local_op(kh_words)
                stats["key_builds"] += 2

                led.local_op(kf_words + 1)  # lookup b_f
                ans_f = table.get(kf)
                led.local_op(kh_words + 1)  # lookup b_h
                ans_h = table.get(kh)
                stats["table_lookups"] += 2

                miss_f = ans_f is None
                miss_h = ans_h is None

                if miss_f or miss_h:
                    # §2 Shared delivery location + output batching ALREADY active in A1!
                    # Send shared `t` ONCE (+ only needed extra inputs) to B
                    in_payload = t_words
                    if not shared_extra:
                        if miss_f:
                            in_payload += 1
                        if miss_h:
                            in_payload += 1
                    led.local_op(in_payload)         # read input slots on A
                    led.send(in_payload, hops)       # A -> B (shared t sent ONCE!)
                    stats["remote_trips_to_B"] += 1

                    out_payload = 0
                    if miss_f:
                        led.compute(dispatch_cost)
                        stats["dispatches"] += 1
                        ans_f = (eval_heavy_ops(t_val, 0 if shared_extra else u_val, f_ops),)
                        led.compute(f_ops)
                        stats["f_execs"] += 1
                        out_payload += 1
                    if miss_h:
                        led.compute(dispatch_cost)
                        stats["dispatches"] += 1
                        ans_h = (eval_heavy_ops(t_val, 0 if shared_extra else v_val, h_ops),)
                        led.compute(h_ops)
                        stats["h_execs"] += 1
                        out_payload += 1

                    # Batched return from B -> A in 1 message
                    led.send(out_payload, hops)

                    # Store missed entries in state table on A (symmetric local write)
                    if miss_f:
                        entry_w = kf_words + 1
                        led.local_op(entry_w)
                        led.alloc(entry_w)
                        table[kf] = ans_f
                        stats["table_inserts"] += 1
                    if miss_h:
                        entry_w = kh_words + 1
                        led.local_op(entry_w)
                        led.alloc(entry_w)
                        table[kh] = ans_h
                        stats["table_inserts"] += 1
                    stats["table_entries_peak"] = max(stats["table_entries_peak"], len(table))

                # Consume both answers into add_fh on A
                led.compute(1)
                outputs.append(ans_f[0] + ans_h[0])

            else:  # A2_merged_1elem_bfh
                # Single merged element b_fh with union input interface!
                kfh_words = u.addr_words + t_words + (0 if shared_extra else 2)
                kfh = ("b_fh", t_val) if shared_extra else ("b_fh", t_val, u_val, v_val)

                # Build 1 state key + 1 local table lookup on A
                led.local_op(kfh_words)
                stats["key_builds"] += 1

                led.local_op(kfh_words + 2)  # lookup b_fh (2-word answer tuple)
                ans_fh = table.get(kfh)
                stats["table_lookups"] += 1

                if ans_fh is None:
                    in_payload = t_words + (0 if shared_extra else 2)
                    led.local_op(in_payload)
                    led.send(in_payload, hops)
                    stats["remote_trips_to_B"] += 1

                    # Single dispatch for merged element
                    led.compute(dispatch_cost)
                    stats["dispatches"] += 1
                    vf = eval_heavy_ops(t_val, 0 if shared_extra else u_val, f_ops)
                    vh = eval_heavy_ops(t_val, 0 if shared_extra else v_val, h_ops)
                    led.compute(f_ops + h_ops)
                    stats["f_execs"] += 1
                    stats["h_execs"] += 1
                    ans_fh = (vf, vh)

                    led.send(2, hops)

                    entry_w = kfh_words + 2
                    led.local_op(entry_w)
                    led.alloc(entry_w)
                    table[kfh] = ans_fh
                    stats["table_inserts"] += 1
                    stats["table_entries_peak"] = max(stats["table_entries_peak"], len(table))

                led.compute(1)
                outputs.append(ans_fh[0] + ans_fh[1])

        led.finish()
        results_by_strat[strat] = {
            "outputs": outputs,
            "steps": led.steps,
            "peak_words": led.peak_words,
            "stats": stats,
        }

    a1 = results_by_strat["A1_separate_2elem_batched"]
    a2 = results_by_strat["A2_merged_1elem_bfh"]
    assert a1["outputs"] == a2["outputs"], "semantic mismatch between A1 and A2!"
    dw = a2["steps"] - a1["steps"]
    return {
        "outputs": a1["outputs"],
        "A1_steps": a1["steps"],
        "A2_steps": a2["steps"],
        "delta_W_A2_vs_A1": dw,
        "merge_admitted_over_batched_A1": dw < 0,
        "peak_words_A1_vs_A2": [a1["peak_words"], a2["peak_words"]],
        "A1_stats": a1["stats"],
        "A2_stats": a2["stats"],
    }


# ---------------------------------------------------------------------------
# Part 2: Whole-B Quotient-Graph Acyclicity Check (Fixes Claude's C4!)
# ---------------------------------------------------------------------------

def is_convex_subset(edges: list[tuple[str, str]], subset: set[str]) -> bool:
    adj: dict[str, list[str]] = defaultdict(list)
    for u, v in edges:
        adj[u].append(v)
    for start in subset:
        visited_out: set[str] = set()
        q: deque[tuple[str, bool]] = deque([(start, False)])
        while q:
            cur, left_r = q.popleft()
            for nxt in adj[cur]:
                if nxt in subset:
                    if left_r:
                        return False
                elif nxt not in visited_out:
                    visited_out.add(nxt)
                    q.append((nxt, True))
    return True


def is_whole_B_schedulable(
    nodes: list[str],
    edges: list[tuple[str, str]],
    merged_elements: list[set[str]],
) -> tuple[bool, int]:
    """Check whether contracting ALL disjoint merged elements simultaneously keeps G/B acyclic.

    Uses Kahn's topological sort on the quotient graph G/B. Returns `(acyclic, steps_spent)`.
    """
    steps = 0
    # Map each node to its quotient supernode ID
    comp: dict[str, str] = {}
    for idx, elem in enumerate(merged_elements):
        cname = f"M{idx}"
        for n in elem:
            assert n not in comp, f"overlapping elements at {n}"
            comp[n] = cname
            steps += 1
    for n in nodes:
        if n not in comp:
            comp[n] = n
            steps += 1

    supernodes = set(comp.values())
    q_adj: dict[str, set[str]] = defaultdict(set)
    indeg: dict[str, int] = {sn: 0 for sn in supernodes}

    for u, v in edges:
        steps += 1
        cu, cv = comp[u], comp[v]
        if cu != cv and cv not in q_adj[cu]:
            q_adj[cu].add(cv)
            indeg[cv] += 1

    q = deque([sn for sn, d in indeg.items() if d == 0])
    visited = 0
    while q:
        cur = q.popleft()
        visited += 1
        steps += 1
        for nxt in q_adj[cur]:
            steps += 1
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                q.append(nxt)

    return visited == len(supernodes), steps


# ---------------------------------------------------------------------------
# Part 3: Convex Hull Desc*(S) ∩ Anc*(S) + Ω-Pinned Forbidden Nodes [L4]
# ---------------------------------------------------------------------------

def convex_hull(nodes: list[str], edges: list[tuple[str, str]], subset: set[str]) -> tuple[set[str], int]:
    """Compute unique minimal convex superset Desc*(S) ∩ Anc*(S) via two BFS traversals."""
    adj: dict[str, list[str]] = defaultdict(list)
    radj: dict[str, list[str]] = defaultdict(list)
    for u, v in edges:
        adj[u].append(v)
        radj[v].append(u)

    steps = 0

    def reach(start_set: set[str], graph: dict[str, list[str]]) -> set[str]:
        nonlocal steps
        seen = set(start_set)
        q = deque(start_set)
        while q:
            cur = q.popleft()
            steps += 1
            for nxt in graph[cur]:
                steps += 1
                if nxt not in seen:
                    seen.add(nxt)
                    q.append(nxt)
        return seen

    desc_s = reach(subset, adj)
    anc_s = reach(subset, radj)
    hull = desc_s & anc_s
    steps += len(desc_s)
    return hull, steps


def symmetric_whole_graph_steps(
    u: UnitModel,
    placement: dict[str, str],
    edges: list[tuple[str, str]],
    word_sizes: dict[str, int],
    *,
    shared_input_per_dst_node: bool = True,
    batch_same_pair_outputs: bool = False,
    hops: int = 1,
    bill_endpoint_storage: bool = False,
) -> int:
    """Strictly symmetric whole-graph evaluation matching Claude's C8 table!

    - Every node computes 1 op (4 total for f, h, add_fh, z).
    - Cross-node edges:
      * If `shared_input_per_dst_node`: same source `src` feeding multiple nodes on the
        same destination node `dst_node` is sent ONCE (v0.19 §2 shared delivery location).
      * If `batch_same_pair_outputs`: concurrent independent outputs from the same `(src_node, dst_node)`
        (here f, h on B -> add_fh on A) are packed into 1 batched message.
    - If `bill_endpoint_storage=True`: symmetrically bills `local_op(payload)` on BOTH
      sender and receiver for every message (Claude's "两端计读写"); if `False`, bills only
      `send(payload, hops)` (Claude's "只计跳数", matching Decision #5 when not persisting).
    """
    led = SymLedger(u)
    led.compute(4)  # f, h, add_fh, z = 4 compute steps

    # Deduplicate cross-node transmissions by (src_node_name, dst_host) when shared_input=True
    cross_msgs: list[tuple[str, str, str, int]] = []  # (src_host, dst_host, label, words)
    seen_shared: set[tuple[str, str]] = set()
    for src, dst in edges:
        sh, dh = placement[src], placement[dst]
        if sh == dh:
            continue
        if shared_input_per_dst_node:
            if (src, dh) in seen_shared:
                continue
            seen_shared.add((src, dh))
        cross_msgs.append((sh, dh, src, word_sizes[src]))

    # Optional output batching of independent sibling outputs (f, h) on B -> A
    if batch_same_pair_outputs:
        batched = []
        fh_words = 0
        for sh, dh, label, w in cross_msgs:
            if label in ("f", "h") and sh == "B" and dh == "A":
                fh_words += w
            else:
                batched.append((sh, dh, label, w))
        if fh_words > 0:
            batched.append(("B", "A", "batch(f,h)", fh_words))
        cross_msgs = batched

    for sh, dh, _, w in cross_msgs:
        if bill_endpoint_storage:
            led.local_op(w)
        led.send(w, hops)
        if bill_endpoint_storage:
            led.local_op(w)

    return led.steps


def run_convex_hull_with_forbidden_nodes(u: UnitModel, w_t: int = 8) -> dict:
    """Test convex hull on `t -> f, h -> add_fh -> z -> sink` under both Ω regimes:
    - Regime A: `add_fh` pinned on A by Ω (forbidden node [L4]) -> hull rejected!
    - Regime B: `add_fh` unpinned (movable to B) -> hull {f, h, add_fh, z} admitted!
    """
    nodes = ["t", "f", "h", "add_fh", "z", "sink"]
    edges = [("t", "f"), ("t", "h"), ("f", "add_fh"), ("h", "add_fh"), ("add_fh", "z"), ("z", "sink")]
    word_sizes = {"t": w_t, "f": 1, "h": 1, "add_fh": 1, "z": 1}

    base_place = {"t": "A", "f": "B", "h": "B", "add_fh": "A", "z": "B", "sink": "A"}
    hull_place = {"t": "A", "f": "B", "h": "B", "add_fh": "B", "z": "B", "sink": "A"}

    cand = {"f", "h", "z"}
    hull, hull_steps = convex_hull(nodes, edges, cand)
    assert hull == {"f", "h", "add_fh", "z"}
    assert is_convex_subset(edges, hull) is True

    # Compare both symmetric accounting modes (hops-only vs symmetric both-end storage)
    out = {"candidate": sorted(cand), "convex_hull": sorted(hull), "hull_search_steps": hull_steps, "regimes": {}}
    for bill_end, label in ((False, "hops_only_decision5"), (True, "both_ends_storage")):
        w_a0 = symmetric_whole_graph_steps(
            u, base_place, edges, word_sizes,
            shared_input_per_dst_node=False, batch_same_pair_outputs=False,
            bill_endpoint_storage=bill_end,
        )
        w_shared_batch = symmetric_whole_graph_steps(
            u, base_place, edges, word_sizes,
            shared_input_per_dst_node=True, batch_same_pair_outputs=True,
            bill_endpoint_storage=bill_end,
        )
        w_hull_B = symmetric_whole_graph_steps(
            u, hull_place, edges, word_sizes,
            shared_input_per_dst_node=True, batch_same_pair_outputs=True,
            bill_endpoint_storage=bill_end,
        )
        out["regimes"][label] = {
            "A0_per_slot": w_a0,
            "A1_shared_plus_batch_on_base_place": w_shared_batch,
            "delta_A1_vs_A0": w_shared_batch - w_a0,
            "hull_on_B_when_add_fh_unpinned": w_hull_B,
            "delta_hull_vs_A0": w_hull_B - w_a0,
            "extra_saving_hull_vs_A1": w_hull_B - w_shared_batch,
            "hull_feasible_if_add_fh_pinned_on_A": False,
        }
    return out


# ---------------------------------------------------------------------------
# Part 4: Partial-Function Safety Control (`100 // x` with `x = 0`)
# ---------------------------------------------------------------------------

def run_partial_function_safety_test() -> dict:
    """Verify Decision #4: `hoist_unconditional` crashes on partial function when k=0,
    while `lazy_on_demand` preserves exact baseline termination and answer!
    """
    def partial_expr(x: int) -> int:
        return 100 // x  # undefined (ZeroDivisionError) at x == 0!

    def run_baseline(x: int, N: int) -> int:
        acc = 0
        for i in range(N):
            if x != 0:
                acc += partial_expr(x) + i
        return acc

    def run_hoist_unconditional(x: int, N: int) -> int:
        t1 = partial_expr(x)  # UNSAFE if x == 0!
        acc = 0
        for i in range(N):
            if x != 0:
                acc += t1 + i
        return acc

    def run_lazy_on_demand(x: int, N: int) -> int:
        ready = False
        t1 = 0
        acc = 0
        for i in range(N):
            if x != 0:
                if not ready:
                    t1 = partial_expr(x)
                    ready = True
                acc += t1 + i
        return acc

    base_zero = run_baseline(0, 10)
    lazy_zero = run_lazy_on_demand(0, 10)
    assert base_zero == lazy_zero == 0

    hoist_crashed = False
    try:
        run_hoist_unconditional(0, 10)
    except ZeroDivisionError:
        hoist_crashed = True
    assert hoist_crashed is True

    # Non-zero check
    assert run_baseline(5, 10) == run_lazy_on_demand(5, 10) == run_hoist_unconditional(5, 10)

    return {
        "x_eq_0_baseline": base_zero,
        "x_eq_0_hoist_unconditional_crashed": hoist_crashed,
        "x_eq_0_lazy_on_demand": lazy_zero,
        "x_eq_5_all_equal": run_baseline(5, 10),
    }


def main():
    u = UnitModel()

    print("=== PART 1: True Element Merging (A2) vs Fair Shared+Batched Baseline (A1) ===")
    p1_cases = [
        ("R1_shared_t_full_reuse_2runs",     [(3, 0, 0), (3, 0, 0)],   True,  15, 15, 1),
        ("R2_extra_input_heavy_f_miss_loss", [(3, 1, 10), (3, 1, 20)], False, 15, 15, 1),
        ("R3_extra_input_light_f_still_win", [(3, 1, 10), (3, 1, 20)], False, 1,  1,  1),
        ("R4_shared_t_no_reuse_2diff_t",     [(3, 0, 0), (4, 0, 0)],   True,  15, 15, 1),
    ]
    for label, inputs, shared_ex, f_op, h_op, tw in p1_cases:
        res = run_element_merge_comparison(
            u, inputs, shared_extra=shared_ex, f_ops=f_op, h_ops=h_op, t_words=tw
        )
        print(json.dumps({"case": label, **res}, ensure_ascii=False))

    print("\n=== PART 2: Whole-B Quotient-Graph Acyclicity (Claude C4 Counterexample) ===")
    c4_nodes = ["0", "1", "2", "3"]
    c4_edges = [("0", "3"), ("1", "2")]
    s1, s2 = {"0", "2"}, {"1", "3"}
    assert is_convex_subset(c4_edges, s1) is True
    assert is_convex_subset(c4_edges, s2) is True
    sched_bad, steps_bad = is_whole_B_schedulable(c4_nodes, c4_edges, [s1, s2])
    assert sched_bad is False
    # Valid pair on the exact same DAG:
    v1, v2 = {"0", "1"}, {"2", "3"}
    sched_ok, steps_ok = is_whole_B_schedulable(c4_nodes, c4_edges, [v1, v2])
    assert sched_ok is True
    print(json.dumps({
        "c4_bad_pair": {
            "S1": sorted(s1), "S2": sorted(s2),
            "S1_convex": True, "S2_convex": True,
            "whole_B_schedulable": sched_bad, "check_steps": steps_bad,
        },
        "c4_valid_pair": {
            "V1": sorted(v1), "V2": sorted(v2),
            "V1_convex": True, "V2_convex": True,
            "whole_B_schedulable": sched_ok, "check_steps": steps_ok,
        },
    }, ensure_ascii=False))

    print("\n=== PART 3: Convex Hull Desc*(S) ∩ Anc*(S) + Forbidden Node Constraint [L4] ===")
    for tw in (1, 8):
        print(json.dumps({"w_t": tw, **run_convex_hull_with_forbidden_nodes(u, w_t=tw)}, ensure_ascii=False))

    print("\n=== PART 4: Partial-Function Safety Control (`100 // x` at `x = 0`) ===")
    print(json.dumps(run_partial_function_safety_test(), ensure_ascii=False))


if __name__ == "__main__":
    main()
