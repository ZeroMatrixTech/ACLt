"""ACLt Experiment [E5]: Schedule-Gated Copy/Redirect & Unified Timeline Accounting (2026-11-27).

Directly tests Codex's proposed two-input (`x = 3`, `x = 4`) timeline experiment:
  Question: When `A` finishes the hoisted loop answer, does the schedule ALREADY know
  whether `C2` (co-located on `B`, `d` hops from `A`) will participate?
    - `P0_all_from_A`:          Both `C1` and enabled `C2` pull from `A` (delivery baseline).
    - `P1_eager_copy_B`:        `A` unconditionally copies to `B` & redirects `t -> B` on
                                BOTH `x = 3` and `x = 4` (wastes copy on `x = 4`!).
    - `P2a_sched_gated_0step`:  Schedule already determines `C2` participation; `A` copies
                                to `B` on `x = 3` and skips copy on `x = 4` (0 extra check step).
    - `P2b_sched_gated_flag`:   Same as `P2a`, but explicitly bills `local_op(1) = 2` steps
                                per task for `A` to read a 1-word schedule-demand flag.
    - `P3_late_demand_pull_B`:  `A` does NOT know ahead of time; when `C2` activates on `B`
                                at `x = 3`, `C2` sends `fetch_req: B -> A`, proving that
                                late activation cannot eliminate the already-sent request!

Unified Timeline M(t) (words, ref_v0.1 symmetric Word-Hop model):
  - Explicitly records allocation & release of:
      * Discovery scratch workspace (`disc_index_words`, freed after discovery);
      * Retained compiled plan (`plan_words`, persisted across `x = 3` and `x = 4`);
      * Per-run loop state (`acc, i, x, t1`), answer copies on `A` and `B`,
        location bindings (`loc_C1`, `loc_C2`, `t_map`), and in-flight wire messages
        (`header_words + payload_words`).
  - Reports exact peak event and exact snapshot of all simultaneously live objects!
  - Preserves v0.21 §4 safe reclamation: old copy on `A` is released ONLY after all
    in-flight requests to `A` finish and final task output is produced.
"""

from __future__ import annotations

from dataclasses import dataclass
import json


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


class TimelineLedger:
    """Unified step counter + live-object space timeline M(t) with exact peak snapshots."""

    def __init__(self, u: UnitModel):
        self.u = u
        self.steps = 0
        self.live: dict[str, int] = {}
        self.peak_all_words = 0
        self.peak_all_event = ""
        self.peak_all_snapshot: dict[str, int] = {}

        # Track per-phase peaks separately (discovery vs run1 vs run2)
        self.phase = "init"
        self.phase_peaks: dict[str, dict] = {}

    def set_phase(self, phase: str):
        self.phase = phase
        if phase not in self.phase_peaks:
            self.phase_peaks[phase] = {
                "peak_words": self.cur_words(),
                "peak_event": f"enter:{phase}",
                "snapshot": dict(self.live),
            }

    def cur_words(self) -> int:
        return sum(self.live.values())

    def _record_peak(self, event: str):
        w = self.cur_words()
        if w > self.peak_all_words:
            self.peak_all_words = w
            self.peak_all_event = f"{self.phase}:{event}"
            self.peak_all_snapshot = dict(self.live)
        pp = self.phase_peaks[self.phase]
        if w > pp["peak_words"]:
            pp["peak_words"] = w
            pp["peak_event"] = event
            pp["snapshot"] = dict(self.live)

    def alloc(self, obj_name: str, words: int, event: str):
        assert words > 0
        assert obj_name not in self.live, f"double alloc: {obj_name}"
        self.live[obj_name] = words
        self._record_peak(event)

    def free(self, obj_name: str):
        assert obj_name in self.live, f"free non-live: {obj_name}"
        del self.live[obj_name]

    def compute(self, ops: int):
        self.steps += ops

    def local_op(self, words: int):
        self.steps += self.u.local_op(words)

    def send(self, label: str, payload_words: int, hops: int = 1):
        if hops <= 0:
            return
        wire = self.u.header_words + payload_words
        self.alloc(f"inflight:{label}", wire, event=f"send:{label}")
        self.steps += self.u.send(payload_words, hops)
        self.free(f"inflight:{label}")


# ---------------------------------------------------------------------------
# Exact E2 S1 Arithmetic Kernel (`x=3 -> 38075`, `x=4 -> 47675`)
# ---------------------------------------------------------------------------

def heavy_g(x: int) -> int:
    return (
        ((x + 1) * (x + 2) + (x + 3) * (x + 4))
        + ((x + 5) * (x + 6) + (x + 7) * (x + 8))
    )


def eval_loop_arithmetic(led: TimelineLedger, x: int, N: int, use_hoisted_plan: bool) -> int:
    """Execute the 50-iteration loop on node A, matching E2 S1 exact step counts:
    - Baseline (no hoisted plan): `1850` steps (50 * (2 ctrl + 33 body + 1 i + 1 acc)).
    - Hoisted plan (t1 = 33-op block before loop): `335` steps (33 + 2 write + 50 * (2 ctrl + 2 read + 1 i + 1 acc)).
    """
    led.alloc("A:var_x", 1, "loop_init_x")
    led.alloc("A:var_acc", 1, "loop_init_acc")
    led.alloc("A:var_i", 1, "loop_init_i")

    acc = 0
    if use_hoisted_plan:
        # Compute 33-op loop-invariant block once before loop & write 1-word slot t1
        g = heavy_g(x)
        block_val = (2 * g) + (g + 5)
        led.compute(33)
        led.local_op(1)  # write t1
        led.alloc("A:slot_t1", 1, "hoist_write_t1")
        for i in range(N):
            led.compute(2)   # loop bound + branch cond
            led.local_op(1)  # read t1 (2 steps)
            led.compute(2)   # + i and acc += ...
            acc += block_val + i
        led.free("A:slot_t1")
    else:
        for i in range(N):
            led.compute(2)   # loop bound + branch cond
            g1 = heavy_g(x)
            g2 = heavy_g(x)
            led.compute(33)  # 15 + 15 + 3 ops
            led.compute(2)   # + i and acc += ...
            acc += (2 * g1 + (g2 + 5)) + i

    led.free("A:var_i")
    led.free("A:var_acc")
    led.free("A:var_x")
    return acc


# ---------------------------------------------------------------------------
# End-to-End Two-Input Simulation (`x = 3` then `x = 4`)
# ---------------------------------------------------------------------------

def run_two_input_timeline(
    u: UnitModel,
    *,
    use_hoisted_plan: bool,
    delivery_policy: str,
    hops_AB: int = 3,
    hops_C1_A: int = 1,
    c2_on_B: bool = True,
    b_has_initial_copy: bool = False,
) -> dict:
    """Run full timeline: Discovery (once) -> Run 1 (x=3, C2 enabled) -> Run 2 (x=4, C2 skipped).

    Delivery policies:
      - "P0_all_from_A":         Both C1 and (if enabled) C2 pull from A.
      - "P1_eager_copy_B":       A always copies answer to B & updates t->B on every run
                                 (even x=4 when C2 is skipped!).
      - "P2a_sched_gated_0step": A uses already-known schedule decision (0 extra check step);
                                 copies to B on x=3, stays on A on x=4.
      - "P2b_sched_gated_flag":  Same as P2a, plus explicitly bills `local_op(1) = 2` steps
                                 on A to read a 1-word schedule-demand flag per run.
      - "P3_late_demand_pull_B": A does NOT know C2 ahead of time; when C2 activates on B
                                 at x=3, C2 sends `fetch_req: B -> A` (3 hops) and pulls
                                 reply `A -> B` (3 hops) — request cannot disappear!
    """
    led = TimelineLedger(u)
    hops_C2_A = hops_AB if c2_on_B else 1
    hops_C2_B = 0 if c2_on_B else 1

    # --- PHASE 0: Offline Discovery & Plan Retention (once for both inputs) ---
    led.set_phase("phase0_discovery")
    w_prep = 0
    if use_hoisted_plan:
        # Discovery scratch index (from E2 S1: 69 AST nodes + 18 interned classes + parent/FV)
        # Modeled transparently as 69 node records + 18 class records = 87 scratch words
        # allocated during discovery and freed once compact plan is emitted!
        led.alloc("disc:ast_and_intern_index", 87, "discovery_index_alloc")
        led.compute(818 + 7 + 2)  # exact E2 S1 W_search(818) + W_rw(7) + W_plan(2) = 827
        w_prep = 827
        # Compact retained plan persisted across x=3 and x=4:
        #   plan header + hoisted t1 binding + body template ref (4 words)
        led.alloc("plan:retained_hoist_plan", 4, "plan_retained")
        led.free("disc:ast_and_intern_index")

    run_summaries = []
    tasks = [
        ("run1_x3", 3, True,  114225),
        ("run2_x4", 4, False, 47675),
    ]

    for phase_name, x_val, enable_c2, expected_out in tasks:
        led.set_phase(phase_name)
        steps_before_run = led.steps

        # 1. Arithmetic loop on A
        acc_val = eval_loop_arithmetic(led, x_val, 50, use_hoisted_plan)
        steps_after_arith = led.steps

        # 2. A saves loop answer into resident delivery slot `A:ans_copy`
        led.local_op(1)  # write A:ans_copy
        led.alloc("A:ans_copy", 1, "A_store_answer")
        pending_on_A = 0

        # Pre-existing bindings: C1 already holds A's address; t_map initially points to A
        led.alloc("C1:bind_A", 1, "C1_has_addr_A")
        led.alloc("meta:t_loc", 1, "t_init_A")
        if b_has_initial_copy:
            led.alloc("B:ans_copy", 1, "B_preexisting_copy")

        # C1 sends in-flight fetch request to A BEFORE any redirect (v0.21 §4 race order!)
        pending_on_A += 1
        led.local_op(1)  # C1 reads bind_A
        led.send("C1_fetch_to_A", 1, hops=hops_C1_A)

        # 3. Decide whether A copies to B & redirects `t -> B`
        did_copy_to_B = False
        redirected_to_B = False

        if delivery_policy == "P1_eager_copy_B":
            if not b_has_initial_copy:
                led.local_op(1)                         # A reads A:ans_copy (2)
                led.send("A_copy_to_B", 1, hops=hops_AB)  # A -> B (6*d)
                led.local_op(1)                         # B writes B:ans_copy (2)
                led.alloc("B:ans_copy", 1, "B_store_copy")
                did_copy_to_B = True
            led.local_op(1)                             # update t_loc := B (2)
            redirected_to_B = True

        elif delivery_policy in ("P2a_sched_gated_0step", "P2b_sched_gated_flag"):
            if delivery_policy == "P2b_sched_gated_flag":
                led.alloc("sched:c2_flag", 1, "read_c2_flag_alloc")
                led.local_op(1)  # A reads 1-word schedule demand flag (2)
            if enable_c2:
                if not b_has_initial_copy:
                    led.local_op(1)
                    led.send("A_copy_to_B", 1, hops=hops_AB)
                    led.local_op(1)
                    led.alloc("B:ans_copy", 1, "B_store_copy")
                    did_copy_to_B = True
                led.local_op(1)  # update t_loc := B (2)
                redirected_to_B = True
            if delivery_policy == "P2b_sched_gated_flag":
                led.free("sched:c2_flag")

        elif delivery_policy in ("P0_all_from_A", "P3_late_demand_pull_B"):
            pass  # no proactive copy from A to B

        else:
            raise ValueError(delivery_policy)

        # 4. C2 executes (only when enable_c2 == True, i.e. x = 3)
        c2_val = 0
        if enable_c2:
            led.alloc("C2:bind_t", 1, "C2_activate")
            led.local_op(1)  # C2 reads its location slot
            if redirected_to_B:
                # C2 reads from B (local if c2_on_B, else remote)
                if hops_C2_B > 0:
                    led.send("C2_fetch_to_B", 1, hops=hops_C2_B)
                led.local_op(1)  # B reads B:ans_copy
                if hops_C2_B > 0:
                    led.send("B_reply_to_C2", 1, hops=hops_C2_B)
            else:
                # Both P0_all_from_A and P3_late_demand_pull_B MUST send fetch_req to A!
                pending_on_A += 1
                led.send("C2_fetch_to_A", 1, hops=hops_C2_A)
                led.local_op(1)  # A reads A:ans_copy
                led.send("A_reply_to_C2", 1, hops=hops_C2_A)
                pending_on_A -= 1
                if delivery_policy == "P3_late_demand_pull_B" and not b_has_initial_copy:
                    # Late caching of pulled value onto B does NOT undo the fetch_req already sent!
                    led.local_op(1)  # B writes B:ans_copy
                    led.alloc("B:ans_copy", 1, "B_late_store_copy")
                    did_copy_to_B = True

            led.compute(1)  # C2 computes 2 * acc_val
            c2_val = 2 * acc_val
            led.free("C2:bind_t")

        # 5. A finishes C1's in-flight request (old copy on A STILL alive per v0.21 §4!)
        assert "A:ans_copy" in led.live
        led.local_op(1)  # A reads A:ans_copy for C1
        led.send("A_reply_to_C1", 1, hops=hops_C1_A)
        pending_on_A -= 1
        assert pending_on_A == 0

        # 6. Final aggregation & safe reclamation (v0.21 §4: pending_on_A == 0!)
        if enable_c2:
            led.compute(1)  # C1 + C2
            final_out = acc_val + c2_val
        else:
            final_out = acc_val
        assert final_out == expected_out, f"{final_out} != {expected_out}"

        # Release per-run state & old copy on A (and B copy if allocated)
        led.free("A:ans_copy")
        if "B:ans_copy" in led.live:
            led.free("B:ans_copy")
        led.free("meta:t_loc")
        led.free("C1:bind_A")

        steps_end_run = led.steps
        run_summaries.append({
            "run": phase_name,
            "x": x_val,
            "c2_enabled": enable_c2,
            "output": final_out,
            "did_copy_to_B": did_copy_to_B,
            "arith_steps": steps_after_arith - steps_before_run,
            "delivery_steps": steps_end_run - steps_after_arith,
            "run_total_steps": steps_end_run - steps_before_run,
            "phase_peak_words": led.phase_peaks[phase_name]["peak_words"],
            "phase_peak_event": led.phase_peaks[phase_name]["peak_event"],
            "phase_peak_snapshot": led.phase_peaks[phase_name]["snapshot"],
        })

    # End of two-input batch: release retained plan if present
    if use_hoisted_plan:
        led.free("plan:retained_hoist_plan")
    assert led.cur_words() == 0

    exec_phase_peaks = [
        (r["phase_peak_words"], f"{r['run']}:{r['phase_peak_event']}", r["phase_peak_snapshot"])
        for r in run_summaries
    ]
    max_exec_peak = max(exec_phase_peaks, key=lambda item: item[0])

    return {
        "use_hoisted_plan": use_hoisted_plan,
        "delivery_policy": delivery_policy,
        "hops_AB": hops_AB,
        "c2_on_B": c2_on_B,
        "b_has_initial_copy": b_has_initial_copy,
        "W_prep": w_prep,
        "W_total_2runs": led.steps,
        "delivery_total_2runs": sum(r["delivery_steps"] for r in run_summaries),
        "discovery_peak_words": led.phase_peaks["phase0_discovery"]["peak_words"],
        "exec_peak_words": max_exec_peak[0],
        "exec_peak_event": max_exec_peak[1],
        "exec_peak_snapshot": max_exec_peak[2],
        "runs": run_summaries,
    }


def main():
    u = UnitModel()

    # Baseline A0: no hoisted plan, both runs fetch from A (3-hop C2@B topology)
    a0 = run_two_input_timeline(
        u, use_hoisted_plan=False, delivery_policy="P0_all_from_A",
        hops_AB=3, c2_on_B=True, b_has_initial_copy=False,
    )
    # Hoisted plan + P0_all_from_A (isolates delivery delta cleanly!)
    p0 = run_two_input_timeline(
        u, use_hoisted_plan=True, delivery_policy="P0_all_from_A",
        hops_AB=3, c2_on_B=True, b_has_initial_copy=False,
    )

    print("=== MAIN COMPARISON: 3-hop topology (C2@B, B initially empty), x=3 then x=4 ===")
    print(json.dumps({
        "label": "A0_no_plan_all_from_A",
        "W_total_2runs": a0["W_total_2runs"],
        "delivery_total_2runs": a0["delivery_total_2runs"],
        "exec_peak_words": a0["exec_peak_words"],
        "exec_peak_event": a0["exec_peak_event"],
        "exec_peak_snapshot": a0["exec_peak_snapshot"],
        "runs": a0["runs"],
    }, ensure_ascii=False))

    policies = [
        "P0_all_from_A",
        "P1_eager_copy_B",
        "P2a_sched_gated_0step",
        "P2b_sched_gated_flag",
        "P3_late_demand_pull_B",
    ]
    for pol in policies:
        res = run_two_input_timeline(
            u, use_hoisted_plan=True, delivery_policy=pol,
            hops_AB=3, c2_on_B=True, b_has_initial_copy=False,
        )
        print(json.dumps({
            "policy": pol,
            "W_prep": res["W_prep"],
            "W_total_2runs": res["W_total_2runs"],
            "delta_W_vs_A0": res["W_total_2runs"] - a0["W_total_2runs"],
            "delivery_delta_vs_P0": res["delivery_total_2runs"] - p0["delivery_total_2runs"],
            "run1_x3_delivery_delta": res["runs"][0]["delivery_steps"] - p0["runs"][0]["delivery_steps"],
            "run2_x4_delivery_delta": res["runs"][1]["delivery_steps"] - p0["runs"][1]["delivery_steps"],
            "discovery_peak_words": res["discovery_peak_words"],
            "exec_peak_words": res["exec_peak_words"],
            "exec_peak_event": res["exec_peak_event"],
            "exec_peak_snapshot": res["exec_peak_snapshot"],
            "run2_x4_peak_words": res["runs"][1]["phase_peak_words"],
            "run2_x4_peak_event": res["runs"][1]["phase_peak_event"],
            "run2_x4_peak_snapshot": res["runs"][1]["phase_peak_snapshot"],
        }, ensure_ascii=False))

    print("\n=== SANITY CHECKS: 1-hop tie (d=1) & 3-hop pre-cached B ===")
    for label, hops_ab, b_init in (("1hop_C2_on_B_empty", 1, False), ("3hop_C2_on_B_precached", 3, True)):
        b_p0 = run_two_input_timeline(
            u, use_hoisted_plan=True, delivery_policy="P0_all_from_A",
            hops_AB=hops_ab, c2_on_B=True, b_has_initial_copy=b_init,
        )
        b_p1 = run_two_input_timeline(
            u, use_hoisted_plan=True, delivery_policy="P1_eager_copy_B",
            hops_AB=hops_ab, c2_on_B=True, b_has_initial_copy=b_init,
        )
        b_p2 = run_two_input_timeline(
            u, use_hoisted_plan=True, delivery_policy="P2a_sched_gated_0step",
            hops_AB=hops_ab, c2_on_B=True, b_has_initial_copy=b_init,
        )
        print(json.dumps({
            "case": label,
            "run1_x3_P1_vs_P0": b_p1["runs"][0]["delivery_steps"] - b_p0["runs"][0]["delivery_steps"],
            "run2_x4_P1_vs_P0": b_p1["runs"][1]["delivery_steps"] - b_p0["runs"][1]["delivery_steps"],
            "total_P1_vs_P0": b_p1["delivery_total_2runs"] - b_p0["delivery_total_2runs"],
            "total_P2a_vs_P0": b_p2["delivery_total_2runs"] - b_p0["delivery_total_2runs"],
        }, ensure_ascii=False))


if __name__ == "__main__":
    main()
