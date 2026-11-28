"""ACLt Experiment [E2]: Single-Task Bounded-Loop & Branch Discovery (2026-11-24).

Directly tests whether a SINGLE top-level task launch (`task_launches = 1`) with
a single static discovery pass can achieve ALL-IN ΔW < 0 (including 100% unfolded
recursive structural-key construction, free-variable invariance check, dominance
reduction, rewrite cost, and planning cost) when repeated computation occurs inside
a bounded loop with a conditional branch.

Accounting discipline (aligned with word-hop-baseline-spec v0.19):
  - Mutually exclusive upfront costs: W_prep = W_search + W_rw + W_plan (no double-counting).
  - 100% unfolded `W_search`: every AST node visit, bottom-up structural-key encoding
    (`local_op(key_words)` per node), free-variable propagation, parent-pointer build,
    and dominance ancestor check is explicitly billed.
  - Explicit counters reported on every run:
      task_launches (1), loop_iterations (N), branch_taken_count, g_execs_base, g_execs_var.
  - Zero runtime probes: static analysis decides legality (`i not in FV(g)`) and
    candidate set without instrumenting the solver hot path.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
from typing import Callable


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


@dataclass(frozen=True)
class Expr:
    occ: int
    op: str                    # 'var', 'const', 'add', 'mul', 'sub', 'ref_t'
    val: int | str | None = None
    args: tuple["Expr", ...] = ()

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

    def ref_t(self, name: str) -> Expr:
        return self._new("ref_t", val=name)


# ---------------------------------------------------------------------------
# 100% Unfolded Static Discovery (Bottom-Up Interned Structural IDs + FV + Dominance)
# ---------------------------------------------------------------------------

def static_discover_unfolded(
    branch_body: Expr,
    loop_var: str,
    u: UnitModel,
) -> dict:
    """Pure static discovery with 100% unfolded step metering (W_search).

    Uses bottom-up structural interning (hash-consing to integer IDs):
      - Leaf node key = (op, val) -> 2 words -> billed `u.local_op(2)` + 1 visit step.
      - Internal node key = (op, left_id, right_id) -> 3 words -> billed `u.local_op(3)` + 1 visit step.
      - Free-variable set FV(e) propagated bottom-up -> billed `1 + |FV|` per node.
      - Parent map + dominance reduction billed per step traversed.
    Zero hidden recursive tuple-hashing!
    """
    w_search = 0
    intern_table: dict[tuple, int] = {}
    next_sid = 0

    nodes: dict[int, Expr] = {}
    occ_sid: dict[int, int] = {}
    occ_fv: dict[int, frozenset[str]] = {}
    occ_ops: dict[int, int] = {}
    parent: dict[int, int] = {}
    sid_occs: dict[int, list[int]] = defaultdict(list)

    def walk(e: Expr) -> tuple[int, frozenset[str], int]:
        nonlocal w_search, next_sid
        w_search += 1  # visit AST node
        nodes[e.occ] = e

        if e.op in ("var", "const", "ref_t"):
            key = (e.op, e.val)
            w_search += u.local_op(2)  # encode + intern lookup of 2-word leaf key
            fv = frozenset([str(e.val)]) if e.op == "var" else frozenset()
            ops = 0
            w_search += 1  # record FV & ops
        else:
            child_sids = []
            fv_acc: set[str] = set()
            ops_acc = 1
            for a in e.args:
                parent[a.occ] = e.occ
                w_search += 1  # record parent edge
                csid, cfv, cops = walk(a)
                child_sids.append(csid)
                fv_acc |= cfv
                ops_acc += cops
            key = (e.op, tuple(child_sids))
            # Encode & intern lookup of 3-word internal structural key (op, sid_L, sid_R)
            w_search += u.local_op(1 + len(child_sids))
            fv = frozenset(fv_acc)
            ops = ops_acc
            w_search += 1 + len(fv) + 1  # FV union + bottom-up ops accumulation

        sid = intern_table.get(key)
        if sid is None:
            sid = next_sid
            next_sid += 1
            intern_table[key] = sid
            w_search += u.local_op(1 + len(key))  # insert into intern table

        occ_sid[e.occ] = sid
        occ_fv[e.occ] = fv
        occ_ops[e.occ] = ops
        if e.op not in ("var", "const", "ref_t"):
            sid_occs[sid].append(e.occ)
        return sid, fv, ops

    walk(branch_body)

    # Candidate classes: structural classes occurring >= 2 times in branch_body
    # OR single syntactic occurrences inside a loop whose free variables exclude `loop_var`.
    cand_sids = [
        sid for sid, occs in sid_occs.items()
        if len(occs) >= 2 or (loop_var not in occ_fv[occs[0]])
    ]
    w_search += len(sid_occs)  # filter scan over structural classes
    cand_meta = {
        sid: (len(sid_occs[sid]), loop_var not in occ_fv[sid_occs[sid][0]])
        for sid in cand_sids
    }

    nondom_sids = []
    for sid in cand_sids:
        occs = sid_occs[sid]
        m_a, inv_a = cand_meta[sid]
        anc_sets = []
        for occ in occs:
            ancs = set()
            cur = parent.get(occ)
            while cur is not None:
                w_search += 1  # ancestor walk step
                psid = occ_sid[cur]
                if psid in cand_meta:
                    m_b, inv_b = cand_meta[psid]
                    if m_b == m_a and (not inv_a or inv_b):
                        ancs.add(psid)
                cur = parent.get(cur)
            anc_sets.append(ancs)
        if not (anc_sets and set.intersection(*anc_sets)):
            nondom_sids.append(sid)

    # Select best non-dominated candidate in one linear pass using cached `occ_ops` (no recursive op_count!)
    best_sid = None
    best_score = None
    for sid in nondom_sids:
        w_search += 2  # compute score from cached occ_ops + compare with current best
        score = (1 if cand_meta[sid][1] else 0, cand_meta[sid][0] * occ_ops[sid_occs[sid][0]])
        if best_score is None or score > best_score:
            best_score = score
            best_sid = sid

    rep = nodes[sid_occs[best_sid][0]] if best_sid is not None else None
    hoist_legal = bool(best_sid is not None and cand_meta[best_sid][1])

    return {
        "W_search": w_search,
        "total_ast_nodes": branch_body.node_count(),
        "total_cand_classes": len(cand_sids),
        "nondom_classes": len(nondom_sids),
        "selected_sid": best_sid,
        "selected_expr": rep,
        "selected_mult_in_branch": len(sid_occs[best_sid]) if best_sid is not None else 0,
        "selected_ops": occ_ops[rep.occ] if rep is not None else 0,
        "selected_fv": sorted(occ_fv[rep.occ]) if rep is not None else [],
        "hoist_legal": hoist_legal,
        "occ_sid": occ_sid,
    }


def rewrite_replace_sid(
    root: Expr,
    target_sid: int,
    occ_sid: dict[int, int],
    t_name: str,
    u: UnitModel,
) -> tuple[Expr, int]:
    """Replace occurrences matching `target_sid` with `ref_t(t_name)`, returning `(new_expr, W_rw)`."""
    w_rw = u.local_op(1)  # create binding record for `t_name`

    def walk(e: Expr) -> Expr:
        nonlocal w_rw
        w_rw += 1  # rewrite traversal step
        if occ_sid.get(e.occ) == target_sid:
            w_rw += u.local_op(1)  # replace subtree pointer with `ref_t(t_name)`
            return Expr(occ=e.occ, op="ref_t", val=t_name)
        if not e.args:
            return e
        return Expr(occ=e.occ, op=e.op, val=e.val, args=tuple(walk(a) for a in e.args))

    return walk(root), w_rw


# ---------------------------------------------------------------------------
# Exact Loop + Branch Evaluator (Word-Hop Ledger, Single Task Launch = 1)
# ---------------------------------------------------------------------------

def eval_expr(
    e: Expr,
    env: dict[str, int],
    t_slots: dict[str, int],
    u: UnitModel,
    track_sid: int | None = None,
    occ_sid: dict[int, int] | None = None,
) -> tuple[int, int, int]:
    if e.op == "var":
        return env[str(e.val)], 0, 0
    if e.op == "const":
        return int(e.val), 0, 0
    if e.op == "ref_t":
        return t_slots[str(e.val)], u.local_op(1), 0
    lv, ls, lt = eval_expr(e.args[0], env, t_slots, u, track_sid, occ_sid)
    rv, rs, rt = eval_expr(e.args[1], env, t_slots, u, track_sid, occ_sid)
    if e.op == "add":
        v = lv + rv
    elif e.op == "mul":
        v = lv * rv
    elif e.op == "sub":
        v = lv - rv
    else:
        raise ValueError(e.op)
    hit = 1 if (track_sid is not None and occ_sid is not None and occ_sid.get(e.occ) == track_sid) else 0
    return v, ls + rs + 1, lt + rt + hit


def run_loop_task(
    branch_body: Expr,
    x_val: int,
    N: int,
    cond_fn: Callable[[int], bool],
    strategy: str,
    u: UnitModel,
    disc: dict,
) -> dict:
    """Execute 1 top-level task launch (`for i in range(N): if cond(i): ... else: ...`).

    Strategies:
      - "baseline":            original expression, zero discovery, zero rewrite.
      - "lift_in_branch":      re-computes `t1 = g(...)` once per taken iteration (valid even if loop-variant).
      - "hoist_unconditional": computes `t1 = g(x)` once BEFORE the loop (requires hoist_legal == True).
      - "lazy_on_demand":      allocates `(ready=False, t1)` before loop; computes `t1 = g(x)` on FIRST
                               taken branch only, reuses `t1` on subsequent taken branches.
    """
    target_sid = disc["selected_sid"]
    target_expr = disc["selected_expr"]
    occ_sid = disc["occ_sid"]

    w_search = 0
    w_rw = 0
    w_plan = 0
    exec_body = branch_body

    if strategy != "baseline":
        if strategy in ("hoist_unconditional", "lazy_on_demand") and not disc["hoist_legal"]:
            return {
                "strategy": strategy,
                "legal": False,
                "reason": f"loop variable 'i' is in FV({disc['selected_fv']}); hoisting forbidden",
            }
        w_search = disc["W_search"]
        exec_body, w_rw = rewrite_replace_sid(branch_body, target_sid, occ_sid, "t1", u)
        # Planning step: wire slot `t1` (plus `ready` flag for lazy_on_demand)
        w_plan = u.local_op(1) if strategy != "lazy_on_demand" else 2 * u.local_op(1)

    # Space tracker (words): acc(1) + i(1) + x(1) = 3 base task words + strategy slots
    base_words = 3
    peak_words = base_words
    run_steps = 0
    branch_taken = 0
    g_execs = 0
    acc = 0
    t_slots: dict[str, int] = {}
    ready = False

    # Pre-loop actions
    if strategy == "hoist_unconditional":
        val_g, s_g, _ = eval_expr(target_expr, {"x": x_val}, {}, u)
        g_execs += 1
        t_slots["t1"] = val_g
        run_steps += s_g + u.local_op(1)  # compute g + write 1-word t1
        peak_words = max(peak_words, base_words + 1)
    elif strategy == "lazy_on_demand":
        run_steps += u.local_op(1)  # initialize 1-word ready flag = 0
        peak_words = max(peak_words, base_words + 1)

    # Loop execution (exact same loop control steps across all strategies)
    for i in range(N):
        run_steps += 2  # loop bound check + branch condition check
        env = {"x": x_val, "i": i}
        if cond_fn(i):
            branch_taken += 1
            if strategy == "lift_in_branch":
                val_g, s_g, _ = eval_expr(target_expr, env, {}, u)
                g_execs += 1
                t_slots["t1"] = val_g
                run_steps += s_g + u.local_op(1)
                peak_words = max(peak_words, base_words + 1)
                val_b, s_b, _ = eval_expr(exec_body, env, t_slots, u)
                run_steps += s_b + 1  # +1 for acc = acc + val_b
                t_slots.clear()
            elif strategy == "hoist_unconditional":
                val_b, s_b, _ = eval_expr(exec_body, env, t_slots, u)
                run_steps += s_b + 1
            elif strategy == "lazy_on_demand":
                run_steps += u.local_op(1)  # check 1-word `ready` flag
                if not ready:
                    val_g, s_g, _ = eval_expr(target_expr, env, {}, u)
                    g_execs += 1
                    t_slots["t1"] = val_g
                    ready = True
                    run_steps += s_g + 2 * u.local_op(1)  # write t1 + set ready=1
                    peak_words = max(peak_words, base_words + 2)  # ready + t1
                val_b, s_b, _ = eval_expr(exec_body, env, t_slots, u)
                run_steps += s_b + 1
            else:  # baseline
                val_b, s_b, tr_g = eval_expr(branch_body, env, {}, u, target_sid, occ_sid)
                g_execs += tr_g
                run_steps += s_b + 1
            acc += val_b
        else:
            # else branch: acc = acc + (i + 1) -> 2 basic ops
            acc += i + 1
            run_steps += 2

    w_prep = w_search + w_rw + w_plan
    return {
        "strategy": strategy,
        "legal": True,
        "acc": acc,
        "task_launches": 1,
        "loop_iterations": N,
        "branch_taken_count": branch_taken,
        "g_execs": g_execs,
        "W_search": w_search,
        "W_rw": w_rw,
        "W_plan": w_plan,
        "W_prep": w_prep,
        "W_run": run_steps,
        "W_total": w_prep + run_steps,
        "peak_words": peak_words,
    }


# ---------------------------------------------------------------------------
# AST Builders for the 6 Test Scenarios
# ---------------------------------------------------------------------------

def build_g_15op(b: ASTBuilder, use_loop_var: bool = False) -> Expr:
    """Genuine 15-op arithmetic expression (loop-invariant if use_loop_var=False, else uses `i`)."""
    v_last = b.var("i") if use_loop_var else b.var("x")
    p1 = b.mul(b.add(b.var("x"), b.const(1)), b.add(b.var("x"), b.const(2)))
    p2 = b.mul(b.add(b.var("x"), b.const(3)), b.add(b.var("x"), b.const(4)))
    p3 = b.mul(b.add(b.var("x"), b.const(5)), b.add(b.var("x"), b.const(6)))
    p4 = b.mul(b.add(b.var("x"), b.const(7)), b.add(v_last, b.const(8)))
    return b.add(b.add(p1, p2), b.add(p3, p4))


def build_g_15op_all_variant(b: ASTBuilder) -> Expr:
    """Genuine 15-op expression where EVERY arithmetic sub-expression depends on `i` (no loop-invariant part)."""
    p1 = b.mul(b.add(b.var("i"), b.const(1)), b.add(b.var("i"), b.const(2)))
    p2 = b.mul(b.add(b.var("i"), b.const(3)), b.add(b.var("i"), b.const(4)))
    p3 = b.mul(b.add(b.var("i"), b.const(5)), b.add(b.var("i"), b.const(6)))
    p4 = b.mul(b.add(b.var("i"), b.const(7)), b.add(b.var("i"), b.const(8)))
    return b.add(b.add(p1, p2), b.add(p3, p4))


def build_g_1op(b: ASTBuilder) -> Expr:
    return b.add(b.var("x"), b.const(1))


def build_g_3op(b: ASTBuilder) -> Expr:
    return b.mul(b.add(b.var("x"), b.const(1)), b.add(b.var("x"), b.const(2)))


def build_branch_body(g_factory: Callable[[ASTBuilder], Expr]) -> Expr:
    """(2 * g + (g + 5)) + i"""
    b = ASTBuilder()
    g1 = g_factory(b)
    g2 = g_factory(b)
    return b.add(b.add(b.mul(b.const(2), g1), b.add(g2, b.const(5))), b.var("i"))


def build_true_1op_invariant_body() -> Expr:
    """(x + 1) + i: maximal loop-invariant sub-expression is strictly 1 op (< 2-step slot read)."""
    b = ASTBuilder()
    return b.add(b.add(b.var("x"), b.const(1)), b.var("i"))


def main():
    u = UnitModel()
    x_val = 3

    scenarios = [
        ("S1_heavy15_always_taken_N50",      lambda: build_branch_body(lambda b: build_g_15op(b, False)), 50,  lambda i: True),
        ("S2_heavy15_sparse_1of10_N50",      lambda: build_branch_body(lambda b: build_g_15op(b, False)), 50,  lambda i: i % 10 == 0),
        ("S3_heavy15_dead_branch_N50",       lambda: build_branch_body(lambda b: build_g_15op(b, False)), 50,  lambda i: False),
        ("S4a_partial_variant_hoist_N100",   lambda: build_branch_body(lambda b: build_g_15op(b, True)),  100, lambda i: True),
        ("S4b_all_variant_no_hoist_N100",    lambda: build_branch_body(build_g_15op_all_variant),         100, lambda i: True),
        ("S5_true_1op_invariant_N500",       build_true_1op_invariant_body,                               500, lambda i: True),
        ("S6_medium3op_always_N500",         lambda: build_branch_body(build_g_3op),                      500, lambda i: True),
    ]

    for name, body_fn, N, cond_fn in scenarios:
        body = body_fn()
        disc = static_discover_unfolded(body, loop_var="i", u=u)
        base = run_loop_task(body, x_val, N, cond_fn, "baseline", u, disc)

        print(f"\n=== {name} ===")
        print(json.dumps({
            "static_discovery": {
                "total_ast_nodes": disc["total_ast_nodes"],
                "total_cand_classes": disc["total_cand_classes"],
                "nondom_classes": disc["nondom_classes"],
                "selected_ops": disc["selected_ops"],
                "selected_mult_in_branch": disc["selected_mult_in_branch"],
                "selected_fv": disc["selected_fv"],
                "hoist_legal": disc["hoist_legal"],
                "W_search_unfolded": disc["W_search"],
            },
            "baseline": {
                "acc": base["acc"],
                "task_launches": base["task_launches"],
                "loop_iterations": base["loop_iterations"],
                "branch_taken_count": base["branch_taken_count"],
                "g_execs": base["g_execs"],
                "W_run": base["W_run"],
                "peak_words": base["peak_words"],
            },
        }, ensure_ascii=False))

        for strat in ("lift_in_branch", "hoist_unconditional", "lazy_on_demand"):
            res = run_loop_task(body, x_val, N, cond_fn, strat, u, disc)
            if not res["legal"]:
                print(json.dumps(res, ensure_ascii=False))
                continue
            assert res["acc"] == base["acc"], f"semantic mismatch in {name}/{strat}"
            exec_delta = res["W_run"] - base["W_run"]
            all_in_dw = res["W_total"] - base["W_total"]
            print(json.dumps({
                "strategy": strat,
                "task_launches": res["task_launches"],
                "loop_iterations": res["loop_iterations"],
                "branch_taken_count": res["branch_taken_count"],
                "g_execs_base_vs_var": [base["g_execs"], res["g_execs"]],
                "W_prep_breakdown": {
                    "W_search": res["W_search"],
                    "W_rw": res["W_rw"],
                    "W_plan": res["W_plan"],
                    "W_prep": res["W_prep"],
                },
                "exec_delta": exec_delta,
                "all_in_delta_W": all_in_dw,
                "all_in_admitted": all_in_dw < 0,
                "peak_words_base_vs_var": [base["peak_words"], res["peak_words"]],
            }, ensure_ascii=False))

    # Exact symbolic applicability-scope breakeven verification (Codex's boundary check!)
    print("\n=== S1_boundary_check: Exact symbolic k_min vs replay (N=50, hoist_unconditional) ===")
    body_s1 = build_branch_body(lambda b: build_g_15op(b, False))
    disc_s1 = static_discover_unfolded(body_s1, loop_var="i", u=u)
    _, w_rw_s1 = rewrite_replace_sid(body_s1, disc_s1["selected_sid"], disc_s1["occ_sid"], "t1", u)
    w_prep_s1 = disc_s1["W_search"] + w_rw_s1 + u.local_op(1)
    ops_s1 = disc_s1["selected_ops"]
    fixed_s1 = w_prep_s1 + ops_s1 + u.local_op(1)           # W_prep + 1 pre-loop eval + 1 write
    save_per_hit_s1 = ops_s1 - u.local_op(1)                # 33 - 2 = 31 steps saved per taken branch
    k_min_s1 = (fixed_s1 // save_per_hit_s1) + 1
    for k in (k_min_s1 - 1, k_min_s1, k_min_s1 + 1):
        b_k = run_loop_task(body_s1, x_val, 50, lambda i, lim=k: i < lim, "baseline", u, disc_s1)
        v_k = run_loop_task(body_s1, x_val, 50, lambda i, lim=k: i < lim, "hoist_unconditional", u, disc_s1)
        assert b_k["acc"] == v_k["acc"]
        dw_k = v_k["W_total"] - b_k["W_total"]
        assert (dw_k < 0) == (k >= k_min_s1)
        print(json.dumps({
            "k": k, "k_min_certified": k_min_s1,
            "W_prep": v_k["W_prep"], "fixed_cost": fixed_s1, "save_per_hit": save_per_hit_s1,
            "all_in_delta_W": dw_k, "all_in_admitted": dw_k < 0,
        }, ensure_ascii=False))


if __name__ == "__main__":
    main()
