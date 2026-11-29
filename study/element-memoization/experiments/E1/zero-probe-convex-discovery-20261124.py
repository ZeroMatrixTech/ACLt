"""ACLt Zero-Probe General Discovery Prototype (v0.2, 2026-11-24).

Fixes and upgrades from v0.1 audit (Codex's 252 counterexample + accounting notes):
  1. Capture-avoiding fresh `t` allocation & inherited `init_t_slots`:
       - Never collides with pre-existing logical locations (`t1` preserved as `244`,
         new bindings start at `t2`, asserting zero shadowing).
       - Adds Codex's exact mixed `252` case (`t1 + ((x+1)+(x+1))`) AND a mixed
         heavy case (`t1 + (heavy_g(x)+heavy_g(x))` -> `732` with `t2`).
  2. Explicit accounting of discovery search overhead (`W_disc_steps`):
       - Separates `exec_delta_per_run`, `rewrite_cost`, `plan_delta_W` (excluding
         search), and `all_in_delta_W` (including search), plus computes exact
         amortization breakeven `R_min` so `W_disc + rw + R * exec_delta < 0`.
  3. Automatic discovery of non-connected convex subsets on a DAG (no longer
     hand-specifying `R = {f, h}`): enumerates all valid convex subsets of size >= 2,
     derives boundaries automatically, and discovers `R = ['f', 'h']` on its own.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from itertools import combinations
import json
import math


@dataclass(frozen=True)
class UnitModel:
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


@dataclass(frozen=True)
class Expr:
    occ: int
    op: str                    # 'var', 'const', 'add', 'mul', 'sub', 'ref_t'
    val: int | str | None = None
    args: tuple["Expr", ...] = ()

    def struct_key(self) -> tuple:
        if self.op in ("var", "const", "ref_t"):
            return (self.op, self.val)
        return (self.op, tuple(a.struct_key() for a in self.args))

    def op_count(self) -> int:
        if self.op in ("var", "const", "ref_t"):
            return 0
        return 1 + sum(a.op_count() for a in self.args)

    def node_count(self) -> int:
        return 1 + sum(a.node_count() for a in self.args)

    def pretty(self) -> str:
        if self.op in ("var", "const", "ref_t"):
            return str(self.val)
        sym = {"add": "+", "mul": "*", "sub": "-"}[self.op]
        return f"({self.args[0].pretty()} {sym} {self.args[1].pretty()})"


class ASTBuilder:
    def __init__(self):
        self._next_occ = 0

    def _new(self, op: str, val=None, args=()) -> Expr:
        occ = self._next_occ
        self._next_occ += 1
        return Expr(occ=occ, op=op, val=val, args=tuple(args))

    def var(self, name: str) -> Expr:
        return self._new("var", val=name)

    def const(self, n: int) -> Expr:
        return self._new("const", val=n)

    def add(self, a: Expr, b: Expr) -> Expr:
        return self._new("add", args=(a, b))

    def mul(self, a: Expr, b: Expr) -> Expr:
        return self._new("mul", args=(a, b))

    def sub(self, a: Expr, b: Expr) -> Expr:
        return self._new("sub", args=(a, b))

    def ref_t(self, name: str) -> Expr:
        return self._new("ref_t", val=name)


def collect_ref_t_names(root: Expr) -> set[str]:
    """Collect all pre-existing `ref_t` identifiers so fresh bindings never collide."""
    names: set[str] = set()

    def walk(e: Expr):
        if e.op == "ref_t":
            names.add(str(e.val))
        for a in e.args:
            walk(a)

    walk(root)
    return names


def index_occurrences(root: Expr) -> tuple[dict[int, Expr], dict[tuple, list[int]], int]:
    """Build `(T_φ, cls)` and return `(nodes, cls, scan_steps)`."""
    nodes: dict[int, Expr] = {}
    cls: dict[tuple, list[int]] = defaultdict(list)
    scan_steps = 0

    def walk(e: Expr):
        nonlocal scan_steps
        scan_steps += 1
        nodes[e.occ] = e
        if e.op not in ("var", "const", "ref_t"):
            cls[e.struct_key()].append(e.occ)
        for a in e.args:
            walk(a)

    walk(root)
    return nodes, dict(cls), scan_steps


def eval_ast(
    e: Expr,
    env: dict[str, int],
    t_slots: dict[str, int],
    u: UnitModel,
    track_struct_key: tuple | None = None,
) -> tuple[int, int, int]:
    if e.op == "var":
        return env[str(e.val)], 0, 0
    if e.op == "const":
        return int(e.val), 0, 0
    if e.op == "ref_t":
        return t_slots[str(e.val)], u.local_op(1), 0

    lv, ls, lt = eval_ast(e.args[0], env, t_slots, u, track_struct_key)
    rv, rs, rt = eval_ast(e.args[1], env, t_slots, u, track_struct_key)
    if e.op == "add":
        v = lv + rv
    elif e.op == "mul":
        v = lv * rv
    elif e.op == "sub":
        v = lv - rv
    else:
        raise ValueError(e.op)
    hit = 1 if (track_struct_key is not None and e.struct_key() == track_struct_key) else 0
    return v, ls + rs + 1, lt + rt + hit


def rewrite_lift_t(
    root: Expr,
    chosen_keys: set[tuple],
    reserved_names: set[str] | None = None,
) -> tuple[list[tuple[str, Expr]], Expr, dict[tuple, str]]:
    """Capture-avoiding rewrite: allocates fresh `t` names outside `reserved_names`."""
    used = set(reserved_names or set()) | collect_ref_t_names(root)
    key_to_t: dict[tuple, str] = {}
    bindings: list[tuple[str, Expr]] = []
    counter = 0

    def fresh_t() -> str:
        nonlocal counter
        while True:
            counter += 1
            cand = f"t{counter}"
            if cand not in used:
                used.add(cand)
                return cand

    def transform(e: Expr) -> Expr:
        sk = e.struct_key()
        if sk in chosen_keys:
            if sk not in key_to_t:
                new_args = tuple(transform(a) for a in e.args)
                body = Expr(occ=e.occ, op=e.op, val=e.val, args=new_args)
                t_name = fresh_t()
                key_to_t[sk] = t_name
                bindings.append((t_name, body))
            return Expr(occ=e.occ, op="ref_t", val=key_to_t[sk])
        new_args = tuple(transform(a) for a in e.args)
        return Expr(occ=e.occ, op=e.op, val=e.val, args=new_args)

    new_root = transform(root)
    return bindings, new_root, key_to_t


def eval_rewritten(
    bindings: list[tuple[str, Expr]],
    body: Expr,
    env: dict[str, int],
    u: UnitModel,
    track_struct_key: tuple | None = None,
    init_t_slots: dict[str, int] | None = None,
) -> tuple[int, int, int, int]:
    """Evaluate rewritten expression while preserving all pre-existing `init_t_slots`."""
    t_slots: dict[str, int] = dict(init_t_slots or {})
    steps = 0
    tracked = 0
    for t_name, expr in bindings:
        assert t_name not in t_slots, f"VARIABLE CAPTURE BUG: {t_name} already exists!"
        val, s, tr = eval_ast(expr, env, t_slots, u, track_struct_key)
        t_slots[t_name] = val
        steps += s + u.local_op(1)  # compute + write 1-word slot
        tracked += tr
    val, s, tr = eval_ast(body, env, t_slots, u, track_struct_key)
    steps += s
    tracked += tr
    return val, steps, tracked, len(t_slots)


def discover_bnb_vs_bruteforce(
    root: Expr,
    env: dict[str, int],
    u: UnitModel,
    activations: int = 1,
    include_rewrite_cost: bool = True,
    track_key: tuple | None = None,
    init_t_slots: dict[str, int] | None = None,
) -> dict:
    """Zero-probe static discovery with explicit discovery-cost tracking `W_disc_steps`."""
    t0 = dict(init_t_slots or {})
    reserved = set(t0.keys()) | collect_ref_t_names(root)

    nodes, cls, index_steps = index_occurrences(root)
    base_val, base_step_once, base_tracked = eval_ast(root, env, t0, u, track_key)
    base_steps = activations * base_step_once

    cands = []
    for sk, occs in cls.items():
        if len(occs) >= 2:
            rep = nodes[occs[0]]
            ops = rep.op_count()
            m = len(occs)
            sv_score = ((m - 1) * ops) / float(m + 1)
            cands.append({
                "key": sk,
                "pretty": rep.pretty(),
                "mult": m,
                "ops": ops,
                "sv_score": sv_score,
            })
    cands.sort(key=lambda c: (-c["sv_score"], -c["ops"], c["pretty"]))

    def eval_subset(chosen_indices: tuple[int, ...]) -> dict:
        if not chosen_indices:
            return {
                "W_exec_once": base_step_once,
                "exec_delta_once": 0,
                "rw_cost": 0,
                "W_plan_total": base_steps,
                "plan_delta_W": 0,
                "tracked_execs": base_tracked,
                "peak_t_words": len(t0),
                "bindings": [],
                "rewritten_body": root.pretty(),
            }
        chosen_keys = {cands[i]["key"] for i in chosen_indices}
        bindings, body, _ = rewrite_lift_t(root, chosen_keys, reserved_names=reserved)
        val, step_once, tracked, peak_t = eval_rewritten(
            bindings, body, env, u, track_key, init_t_slots=t0
        )
        assert val == base_val, f"semantic mismatch: {val} != {base_val}"
        rw_cost = len(bindings) * u.local_op(1) if (include_rewrite_cost and bindings) else 0
        total_var = activations * step_once + rw_cost
        return {
            "W_exec_once": step_once,
            "exec_delta_once": step_once - base_step_once,
            "rw_cost": rw_cost,
            "W_plan_total": total_var,
            "plan_delta_W": total_var - base_steps,
            "tracked_execs": tracked,
            "peak_t_words": peak_t,
            "bindings": [f"{t} = {e.pretty()}" for t, e in bindings],
            "rewritten_body": body.pretty(),
        }

    # --- 1. Brute-force reference (ground truth) ---
    bf_feasible = []
    bf_best_dw = 0
    bf_work_calls = 0
    for r in range(1, len(cands) + 1):
        for comb in combinations(range(len(cands)), r):
            bf_work_calls += 1
            info = eval_subset(comb)
            if info["plan_delta_W"] < 0:
                bf_feasible.append((info["plan_delta_W"], comb))
                if info["plan_delta_W"] < bf_best_dw:
                    bf_best_dw = info["plan_delta_W"]

    # --- 2. Branch-and-Bound with explicit search-step accounting ---
    bnb_leaf_evals = 0
    bnb_bound_checks = 0
    bnb_pruned = 0
    bnb_search_steps = index_steps  # start by billing initial (T_φ, cls) scan!
    bnb_best_dw = 0
    bnb_best_info = None

    def residual_eval_steps(e: Expr) -> int:
        if e.op in ("var", "const"):
            return 0
        if e.op == "ref_t":
            return u.local_op(1)
        return 1 + sum(residual_eval_steps(a) for a in e.args)

    def count_residual_dups(exprs: list[Expr]) -> tuple[int, int]:
        rem_cls: dict[tuple, list[Expr]] = defaultdict(list)
        visited = 0

        def walk(e: Expr):
            nonlocal visited
            visited += 1
            if e.op not in ("var", "const", "ref_t"):
                rem_cls[e.struct_key()].append(e)
            for a in e.args:
                walk(a)

        for ex in exprs:
            walk(ex)
        dups = sum(
            (len(occs) - 1) * residual_eval_steps(occs[0])
            for occs in rem_cls.values()
            if len(occs) >= 2
        )
        return dups, visited

    def optimistic_min_dw(chosen: tuple[int, ...], idx: int) -> int:
        nonlocal bnb_bound_checks, bnb_search_steps
        bnb_bound_checks += 1
        has_rem = idx < len(cands)
        if not chosen:
            if not has_rem:
                bnb_search_steps += 1
                return 0
            bnb_search_steps += len(cands) - idx
            rem_ops_ub = min(
                base_step_once,
                sum((cands[i]["mult"] - 1) * cands[i]["ops"] for i in range(idx, len(cands))),
            )
            if rem_ops_ub == 0:
                return 0
            min_rw_once = 3 * u.local_op(1)
            min_rewrite = u.local_op(1) if include_rewrite_cost else 0
            return activations * (min_rw_once - rem_ops_ub) + min_rewrite

        chosen_keys = {cands[i]["key"] for i in chosen}
        bindings, body, _ = rewrite_lift_t(root, chosen_keys, reserved_names=reserved)
        _, cur_step_once, _, _ = eval_rewritten(
            bindings, body, env, u, track_key, init_t_slots=t0
        )
        # Bill intermediate rewrite + static step count work into discovery search steps
        bnb_search_steps += root.node_count() + sum(e.node_count() for _, e in bindings) + body.node_count()
        cur_rw = len(bindings) * u.local_op(1) if include_rewrite_cost else 0
        cur_dw = activations * cur_step_once + cur_rw - base_steps
        if not has_rem:
            return cur_dw
        residual_exprs = [e for _, e in bindings] + [body]
        max_extra_save_once, dup_scan = count_residual_dups(residual_exprs)
        bnb_search_steps += dup_scan
        return cur_dw - activations * max_extra_save_once

    def dfs(idx: int, chosen: tuple[int, ...]):
        nonlocal bnb_leaf_evals, bnb_pruned, bnb_search_steps, bnb_best_dw, bnb_best_info
        lb = optimistic_min_dw(chosen, idx)
        if lb >= bnb_best_dw:
            bnb_pruned += 1
            return

        if idx == len(cands):
            if chosen:
                bnb_leaf_evals += 1
                bnb_search_steps += root.node_count()
                info = eval_subset(chosen)
                if info["plan_delta_W"] < bnb_best_dw:
                    bnb_best_dw = info["plan_delta_W"]
                    bnb_best_info = info
            return

        dfs(idx + 1, chosen + (idx,))
        dfs(idx + 1, chosen)

    dfs(0, ())

    assert (bnb_best_info is not None) == (len(bf_feasible) > 0), "COMPLETENESS VIOLATION!"
    assert bnb_best_dw == bf_best_dw, f"OPTIMALITY MISMATCH: {bnb_best_dw} != {bf_best_dw}"

    # --- 3. O(|T_φ|) Maximal-Class Dominance Reduction (provably lossless for 1-word slots) ---
    # A class `A` is strictly dominated if every occurrence of `A` has an ancestor belonging
    # to some other candidate class `B` with the EXACT SAME multiplicity (`m_A == m_B`).
    # (If `A` occurs outside `B` or multiple times inside `B`, `m_A > m_B`, so `A` is KEPT!)
    parent_map: dict[int, int] = {}

    def build_parents(e: Expr):
        for a in e.args:
            parent_map[a.occ] = e.occ
            build_parents(a)

    build_parents(root)
    dom_steps = index_steps + root.node_count()
    cand_key_mult = {c["key"]: c["mult"] for c in cands}
    nondom_cands = []
    for c in cands:
        occs = cls[c["key"]]
        dominated = False
        # Check if ALL occurrences of `c` share a common-multiplicity ancestor class
        anc_classes_per_occ = []
        for occ in occs:
            anc_keys = set()
            cur = parent_map.get(occ)
            while cur is not None:
                dom_steps += 1
                sk = nodes[cur].struct_key()
                if sk in cand_key_mult and cand_key_mult[sk] == c["mult"]:
                    anc_keys.add(sk)
                cur = parent_map.get(cur)
            anc_classes_per_occ.append(anc_keys)
        if anc_classes_per_occ and set.intersection(*anc_classes_per_occ):
            dominated = True
        if not dominated:
            nondom_cands.append(c)

    # Search only over non-dominated classes (exact & complete!)
    dom_best_dw = 0
    dom_best_info = None
    dom_evals = 0
    for r in range(1, len(nondom_cands) + 1):
        for comb in combinations(range(len(nondom_cands)), r):
            dom_evals += 1
            chosen_keys = {nondom_cands[i]["key"] for i in comb}
            bindings, body, _ = rewrite_lift_t(root, chosen_keys, reserved_names=reserved)
            val, step_once, tracked, peak_t = eval_rewritten(
                bindings, body, env, u, track_key, init_t_slots=t0
            )
            assert val == base_val
            dom_steps += root.node_count() + sum(e.node_count() for _, e in bindings) + body.node_count()
            rw_cost = len(bindings) * u.local_op(1) if (include_rewrite_cost and bindings) else 0
            total_var = activations * step_once + rw_cost
            dw = total_var - base_steps
            if dw < dom_best_dw:
                dom_best_dw = dw
                dom_best_info = {
                    "W_exec_once": step_once,
                    "exec_delta_once": step_once - base_step_once,
                    "rw_cost": rw_cost,
                    "W_plan_total": total_var,
                    "plan_delta_W": dw,
                    "tracked_execs": tracked,
                    "peak_t_words": peak_t,
                    "bindings": [f"{t} = {e.pretty()}" for t, e in bindings],
                    "rewritten_body": body.pretty(),
                }

    assert (dom_best_info is not None) == (len(bf_feasible) > 0), "DOMINANCE COMPLETENESS VIOLATION!"
    assert dom_best_dw == bf_best_dw, f"DOMINANCE OPTIMALITY MISMATCH: {dom_best_dw} != {bf_best_dw}"

    # Compute honest all-in accounting for BOTH raw BnB and Dominance-Reduced search
    all_in_summary = None
    if bnb_best_info is not None:
        exec_d = bnb_best_info["exec_delta_once"]
        rw = bnb_best_info["rw_cost"]
        all_in_bnb = bnb_best_info["plan_delta_W"] + bnb_search_steps
        all_in_dom = dom_best_info["plan_delta_W"] + dom_steps
        r_min_bnb = math.floor((bnb_search_steps + rw) / (-exec_d)) + 1 if exec_d < 0 else None
        r_min_dom = math.floor((dom_steps + rw) / (-exec_d)) + 1 if exec_d < 0 else None
        all_in_summary = {
            "plan_delta_W_excl_search": bnb_best_info["plan_delta_W"],
            "raw_bnb": {
                "discovery_search_steps": bnb_search_steps,
                "all_in_delta_W_at_R": all_in_bnb,
                "all_in_admitted_at_R": all_in_bnb < 0,
                "amortization_breakeven_R_min": r_min_bnb,
            },
            "dominance_reduced": {
                "nondominated_candidates": len(nondom_cands),
                "subset_evals": dom_evals,
                "discovery_search_steps": dom_steps,
                "all_in_delta_W_at_R": all_in_dom,
                "all_in_admitted_at_R": all_in_dom < 0,
                "amortization_breakeven_R_min": r_min_dom,
            },
        }

    return {
        "y_value": base_val,
        "activations": activations,
        "W_base": base_steps,
        "base_tracked_execs": base_tracked,
        "num_candidates": len(cands),
        "num_nondominated_candidates": len(nondom_cands),
        "plan_admitted_excl_search": bnb_best_info is not None,
        "best_arrangement": bnb_best_info,
        "all_in_accounting": all_in_summary,
        "search_stats": {
            "total_nonempty_subsets": (1 << len(cands)) - 1,
            "bf_subset_evals": bf_work_calls,
            "bnb_leaf_evals": bnb_leaf_evals,
            "bnb_bound_checks": bnb_bound_checks,
            "bnb_pruned_branches": bnb_pruned,
            "bnb_search_steps": bnb_search_steps,
            "dom_subset_evals": dom_evals,
            "dom_search_steps": dom_steps,
            "bf_feasible_count": len(bf_feasible),
        },
    }


# ---------------------------------------------------------------------------
# Part 2: AUTOMATIC Discovery of Non-Connected Convex Subsets on a DAG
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
                else:
                    if nxt not in visited_out:
                        visited_out.add(nxt)
                        q.append((nxt, True))
    return True


def is_weakly_connected(edges: list[tuple[str, str]], subset: set[str]) -> bool:
    if len(subset) <= 1:
        return True
    undir: dict[str, set[str]] = defaultdict(set)
    for u, v in edges:
        if u in subset and v in subset:
            undir[u].add(v)
            undir[v].add(u)
    start = next(iter(subset))
    seen = {start}
    q = deque([start])
    while q:
        cur = q.popleft()
        for nxt in undir[cur]:
            if nxt not in seen:
                seen.add(nxt)
                q.append(nxt)
    return len(seen) == len(subset)


def subset_boundary(edges: list[tuple[str, str]], subset: set[str]) -> tuple[list[str], list[str]]:
    in_b = sorted({u for u, v in edges if u not in subset and v in subset})
    out_b = sorted({u for u, v in edges if u in subset and v not in subset})
    return in_b, out_b


def auto_discover_convex_bundles(
    u: UnitModel,
    t_words: int = 8,
    hops: int = 1,
) -> dict:
    """Automatically enumerate & evaluate ALL convex subsets of remote worker nodes.

    Graph: `t` (on A) -> `f` (remote on B), `t` -> `h` (remote on B), `f, h` -> `add_y` (on A).
    Notice we do NOT hand-specify `R = {f, h}`: the discoverer searches over all
    subsets of eligible worker nodes `{f, h, ...}` (or even `{f, h, k}` in a 3-sibling DAG!),
    filters by `is_convex_subset`, derives `I(R)` and `O(R)` automatically, and ranks by ΔW.
    """
    # Use a 4-worker DAG so the search is genuinely non-trivial:
    #   t@A -> f@B, h@B -> add_fh@A -> z@B -> sink@A
    # Notice:
    #   - {f, h} is convex (and NOT internally connected!) -> valid horizontal fusion!
    #   - {f, z} is NOT convex (path f -> add_fh -> z leaves and re-enters!) -> rejected!
    #   - {f, h, z} is NOT convex (add_fh sits between {f,h} and z!) -> rejected!
    all_edges = [
        ("t", "f"), ("t", "h"),
        ("f", "add_fh"), ("h", "add_fh"),
        ("add_fh", "z"), ("z", "sink"),
    ]
    worker_nodes = ["f", "h", "z"]
    word_sizes = {"t": t_words, "f": 1, "h": 1, "add_fh": 1, "z": 1}

    # Baseline: every remote worker node invoked independently from A -> B -> A
    def unfused_cost_for_subset(sub: set[str]) -> int:
        total = 0
        for n in sub:
            in_edges = [src for src, dst in all_edges if dst == n]
            for src in in_edges:
                w = word_sizes[src]
                total += u.local_op(w) + u.send(w, hops) + u.local_op(w)
            total += 1  # compute node on B
            out_w = word_sizes[n]
            total += u.send(out_w, hops)
        return total

    def fused_cost_for_subset(sub: set[str]) -> int:
        in_b, out_b = subset_boundary(all_edges, sub)
        total = 0
        for src in in_b:
            w = word_sizes[src]
            total += u.local_op(w) + u.send(w, hops) + u.local_op(w)
        total += len(sub)  # compute each node once on B
        out_payload = sum(word_sizes[n] for n in out_b)
        total += u.send(out_payload, hops)
        return total

    evaluated = []
    rejected_nonconvex = []
    for r in range(2, len(worker_nodes) + 1):
        for comb in combinations(worker_nodes, r):
            sub = set(comb)
            if not is_convex_subset(all_edges, sub):
                rejected_nonconvex.append(sorted(sub))
                continue
            in_b, out_b = subset_boundary(all_edges, sub)
            w_base = unfused_cost_for_subset(sub)
            w_fused = fused_cost_for_subset(sub)
            dw = w_fused - w_base
            evaluated.append({
                "subset": sorted(sub),
                "is_connected": is_weakly_connected(all_edges, sub),
                "is_convex": True,
                "I": in_b,
                "O": out_b,
                "W_base": w_base,
                "W_fused": w_fused,
                "delta_W": dw,
                "admitted": dw < 0,
            })

    evaluated.sort(key=lambda item: item["delta_W"])
    return {
        "worker_nodes": worker_nodes,
        "t_words": t_words,
        "hops": hops,
        "rejected_nonconvex_subsets": rejected_nonconvex,
        "discovered_convex_bundles": evaluated,
        "auto_selected_best": evaluated[0] if evaluated and evaluated[0]["admitted"] else None,
    }


# ---------------------------------------------------------------------------
# Builders & Main
# ---------------------------------------------------------------------------

def build_light_case() -> tuple[Expr, tuple]:
    b = ASTBuilder()
    g1 = b.add(b.var("x"), b.const(1))
    g2 = b.add(b.var("x"), b.const(1))
    return b.add(b.mul(b.const(2), g1), b.add(g2, b.const(5))), g1.struct_key()


def build_heavy_g(b: ASTBuilder) -> Expr:
    p1 = b.mul(b.add(b.var("x"), b.const(1)), b.add(b.var("x"), b.const(2)))
    p2 = b.mul(b.add(b.var("x"), b.const(3)), b.add(b.var("x"), b.const(4)))
    p3 = b.mul(b.add(b.var("x"), b.const(5)), b.add(b.var("x"), b.const(6)))
    p4 = b.mul(b.add(b.var("x"), b.const(7)), b.add(b.var("x"), b.const(8)))
    return b.add(b.add(p1, p2), b.add(p3, p4))


def build_heavy_case() -> tuple[Expr, tuple]:
    b = ASTBuilder()
    g1 = build_heavy_g(b)
    g2 = build_heavy_g(b)
    assert g1.op_count() == 15 and g2.op_count() == 15
    return b.add(b.mul(b.const(2), g1), b.add(g2, b.const(5))), g1.struct_key()


def main():
    u = UnitModel()
    env = {"x": 3}

    print("=== TEST 1: Light g(x) = x + 1 (sees sharing, rejects ΔW >= 0) ===")
    y_light, gk_light = build_light_case()
    r1 = discover_bnb_vs_bruteforce(y_light, env, u, activations=1, track_key=gk_light)
    assert r1["y_value"] == 17 and r1["W_base"] == 5 and r1["plan_admitted_excl_search"] is False
    print(json.dumps(r1, ensure_ascii=False))

    print("\n=== TEST 2: Genuine 15-op heavy g(x) (plan headroom -7 + honest W_disc & R_min) ===")
    y_heavy, gk_heavy = build_heavy_case()
    r2 = discover_bnb_vs_bruteforce(y_heavy, env, u, activations=1, track_key=gk_heavy)
    assert r2["y_value"] == 737 and r2["best_arrangement"]["plan_delta_W"] == -7
    print(json.dumps(r2, ensure_ascii=False))

    print("\n=== TEST 3a: Codex's `252` mixed case (`t1=244`, `t1 + ((x+1)+(x+1))`) ===")
    b = ASTBuilder()
    g1 = b.add(b.var("x"), b.const(1))
    g2 = b.add(b.var("x"), b.const(1))
    expr_252 = b.add(b.ref_t("t1"), b.add(g1, g2))
    # Explicitly verify forced rewrite allocates fresh `t2` and still evaluates to 252 (NEVER 12!)
    forced_bindings, forced_body, _ = rewrite_lift_t(
        expr_252, {g1.struct_key()}, reserved_names={"t1"}
    )
    forced_val, forced_steps, _, _ = eval_rewritten(
        forced_bindings, forced_body, env, u, init_t_slots={"t1": 244}
    )
    assert forced_bindings[0][0] == "t2" and forced_val == 252
    r3a = discover_bnb_vs_bruteforce(
        expr_252, env, u, activations=1, track_key=g1.struct_key(), init_t_slots={"t1": 244}
    )
    assert r3a["y_value"] == 252 and r3a["plan_admitted_excl_search"] is False
    print(json.dumps({
        "case": "codex_252_mixed_light",
        "forced_rewrite_bindings": [f"{t} = {e.pretty()}" for t, e in forced_bindings],
        "forced_rewrite_body": forced_body.pretty(),
        "forced_rewrite_value": forced_val,
        "forced_rewrite_exec_steps": forced_steps,
        "discovery_result": r3a,
    }, ensure_ascii=False))

    print("\n=== TEST 3b: Mixed heavy case (`t1=244`, `t1 + (heavy_g(x) + heavy_g(x))` -> 732, allocates `t2`) ===")
    b2 = ASTBuilder()
    hg1 = build_heavy_g(b2)
    hg2 = build_heavy_g(b2)
    expr_732 = b2.add(b2.ref_t("t1"), b2.add(hg1, hg2))
    r3b = discover_bnb_vs_bruteforce(
        expr_732, env, u, activations=1, track_key=hg1.struct_key(), init_t_slots={"t1": 244}
    )
    assert r3b["y_value"] == 732 and r3b["plan_admitted_excl_search"] is True
    assert r3b["best_arrangement"]["bindings"][0].startswith("t2 = ")
    assert r3b["best_arrangement"]["rewritten_body"] == "(t1 + (t2 + t2))"
    assert r3b["best_arrangement"]["plan_delta_W"] == -7
    print(json.dumps(r3b, ensure_ascii=False))

    print("\n=== TEST 4: AUTOMATIC discovery of non-connected convex bundle `{f, h}` in a 3-worker DAG ===")
    for tw in (1, 8):
        r4 = auto_discover_convex_bundles(u, t_words=tw, hops=1)
        assert r4["auto_selected_best"]["subset"] == ["f", "h"]
        assert r4["auto_selected_best"]["is_connected"] is False
        assert sorted(r4["rejected_nonconvex_subsets"]) == [["f", "h", "z"], ["f", "z"], ["h", "z"]]
        print(json.dumps(r4, ensure_ascii=False))


if __name__ == "__main__":
    main()
