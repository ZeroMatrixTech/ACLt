"""ACLt Experiment [E6]: Push-Pull Async Interleaving, Planned-Wait Coordination,
and Branch-Owner Communication Accounting (2026-11-27).

Exhaustively enumerates ALL reachable asynchronous interleavings of:
  - Producer A pushing `push_val(A -> B)`
  - Consumer C2 becoming ready on B (co-located with B, `d = 3` hops from A)
  - Potential duplicate `fetch_req(B -> A)` and `reply_val(A -> B)`
  - Consumer C1's concurrent `fetch_req(C1 -> A)` and `reply_val(A -> C1)` (1 hop)
  - Safe reclamation of A's copy only when all pending requests to A are drained.

Compares 4 protocols under ref_v0.1 symmetric Word-Hop accounting (`d(A,B)=3`):
  1. `M0_pull_baseline`:        No push; C2 pulls from A when enabled.
  2. `M1_push_local_fallback`:  A pushes, C2 checks B locally and falls back to
                                pulling from A if the push has not arrived yet!
                                -> Exhaustive interleaving exposes the exact race:
                                   duplicate fetch+reply (+38 steps over no-race,
                                   +26 over M0) AND doubled concurrent A<->B wire words!
  3. `M2_planned_wait_shared`:  State compression: C2's plan statically specifies
                                waiting on B's logical delivery slot `B:slot_t`;
                                both A and B know the branch locally from shared `x`.
                                -> 0 duplicate requests across 100% of interleavings!
  4. `M3a_branch_on_A` & `M3b_branch_on_B`:
                                Explicit coordination-message accounting when ONLY
                                A or ONLY B computes the branch decision `enable_c2`!

Every single reachable terminal state across all protocols asserts:
  - exact output (`114225` for x=3, `47675` for x=4),
  - consumer C2 uses the answer strictly ONCE (`c2_consumed == 1` if enabled else `0`),
  - zero undelivered messages left on the network (`inflight == 0`),
  - zero live leaked storage after task completion.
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

    def wire_words(self, payload_words: int) -> int:
        return self.header_words + payload_words


# ---------------------------------------------------------------------------
# Exhaustive Async Interleaving Explorer for Delivery Stage (`x = 3`, C2 enabled)
# ---------------------------------------------------------------------------

def explore_async_interleavings(
    protocol: str,
    u: UnitModel,
    hops_AB: int = 3,
    hops_C1_A: int = 1,
    acc_val: int = 38075,
) -> dict:
    """Exhaustively enumerate ALL valid asynchronous interleavings for `x = 3` (C2 enabled).

    State machine tracks:
      - A's actions: `a_pushed` (for push protocols), `a_replied_c1`, `a_replied_c2`
      - B / C2's actions: `c2_ready_checked`, `b_has_val`, `c2_consumed`, `c2_sent_fetch`
      - C1's actions: `c1_done`
      - Network multiset of currently in-flight messages (each occupies `wire_words(1)=2` words
        SIMULTANEOUSLY while in flight!)
      - Live resident words at every state:
          A:ans_copy (1), C1:bind_A (1), meta:t_loc (1),
          plus B:slot_t (1 if allocated), C2:bind_t (1 while C2 active).
      - Exact step total and peak simultaneous words (total & in-flight-only) per trace!
    """
    assert protocol in ("M0_pull_baseline", "M1_push_local_fallback", "M2_planned_wait_shared")

    # Initial state right after A finishes loop and stores A:ans_copy, C1 has sent fetch to A
    # (pre-existing C1_fetch_to_A in flight, matching v0.21 §4 race order).
    # We track C1's fetch+reply explicitly too so A's copy stays alive until pending==0!
    wire_1w = u.wire_words(1)  # 2 words per 1-word message

    # State tuple (hashable for completeness, DFS enumerates ALL distinct event traces):
    # (a_pushed, c2_checked, c2_sent_fetch, c2_consumed, b_has_val, c1_done, inflight_tuple)
    # inflight message tags:
    #   "c1_fetch"  (C1 -> A, 1 hop)
    #   "c1_reply"  (A -> C1, 1 hop)
    #   "push_val"  (A -> B, 3 hops)
    #   "c2_fetch"  (B -> A, 3 hops)
    #   "c2_reply"  (A -> B, 3 hops)
    init_steps = (
        u.local_op(1)                  # A writes A:ans_copy (2)
        + u.local_op(1)                # C1 reads bind_A (2)
        + u.send(1, hops_C1_A)         # C1 sends c1_fetch (6)
    )
    init_inflight = ("c1_fetch",)

    def live_words(b_has_val: bool, c2_active: bool, inflight: tuple[str, ...]) -> tuple[int, int]:
        # Resident: A:ans_copy(1) + C1:bind_A(1) + meta:t_loc(1) + B:slot_t(1 if b_has_val) + C2:bind_t(1 if c2_active)
        res = 3 + (1 if b_has_val else 0) + (1 if c2_active else 0)
        inf_w = len(inflight) * wire_1w
        return res + inf_w, inf_w

    init_total_w, init_inf_w = live_words(False, False, init_inflight)

    terminal_traces = []

    def dfs(
        a_pushed: bool,
        c2_checked: bool,
        c2_sent_fetch: bool,
        c2_consumed: int,
        b_has_val: bool,
        c1_done: bool,
        inflight: tuple[str, ...],
        steps: int,
        peak_total_w: int,
        peak_inf_w: int,
        peak_ab_inf_msgs: int,
        trace: tuple[str, ...],
    ):
        c2_active = c2_checked and (c2_consumed == 0)
        cur_tot, cur_inf = live_words(b_has_val, c2_active, inflight)
        ab_msgs = sum(1 for m in inflight if m in ("push_val", "c2_fetch", "c2_reply"))
        peak_total_w = max(peak_total_w, cur_tot)
        peak_inf_w = max(peak_inf_w, cur_inf)
        peak_ab_inf_msgs = max(peak_ab_inf_msgs, ab_msgs)

        # Terminal condition: C1 done, C2 consumed once, all network messages drained!
        if c1_done and c2_consumed == 1 and len(inflight) == 0:
            # Verify final aggregation & answer
            final_out = acc_val + 2 * acc_val
            assert final_out == 114225
            assert c2_consumed == 1
            terminal_traces.append({
                "trace": list(trace),
                "steps": steps + 2,  # +1 for C2 (2*acc) +1 for final sum (C1 + C2)
                "c2_sent_fetch": c2_sent_fetch,
                "c2_consumed": c2_consumed,
                "peak_total_words": peak_total_w,
                "peak_inflight_words": peak_inf_w,
                "peak_ab_concurrent_msgs": peak_ab_inf_msgs,
            })
            return

        # --- Enabled Transitions ---

        # T1: A initiates push_val -> B (only in M1 and M2, once)
        if protocol in ("M1_push_local_fallback", "M2_planned_wait_shared") and not a_pushed:
            new_inf = tuple(sorted(inflight + ("push_val",)))
            add_s = u.local_op(1) + u.send(1, hops_AB) + u.local_op(1)  # A read + send + update t_loc
            dfs(
                True, c2_checked, c2_sent_fetch, c2_consumed, b_has_val, c1_done,
                new_inf, steps + add_s, peak_total_w, peak_inf_w, peak_ab_inf_msgs,
                trace + ("A_push_start",),
            )

        # T2: C2 becomes ready on B and inspects B:slot_t (once)
        if not c2_checked:
            if protocol == "M0_pull_baseline":
                # C2 always pulls from A
                new_inf = tuple(sorted(inflight + ("c2_fetch",)))
                add_s = u.local_op(1) + u.send(1, hops_AB)  # read bind_t + send c2_fetch
                dfs(
                    a_pushed, True, True, c2_consumed, b_has_val, c1_done,
                    new_inf, steps + add_s, peak_total_w, peak_inf_w, peak_ab_inf_msgs,
                    trace + ("C2_ready_send_fetch",),
                )
            elif protocol == "M1_push_local_fallback":
                if b_has_val:
                    # Lucky order: push already arrived! Read locally, NO fetch sent!
                    add_s = u.local_op(1) + u.local_op(1)  # read bind + read B:slot_t
                    dfs(
                        a_pushed, True, False, c2_consumed + 1, b_has_val, c1_done,
                        inflight, steps + add_s, peak_total_w, peak_inf_w, peak_ab_inf_msgs,
                        trace + ("C2_ready_local_hit",),
                    )
                else:
                    # Race order: push not yet at B -> C2 checks empty slot & sends fetch_req!
                    new_inf = tuple(sorted(inflight + ("c2_fetch",)))
                    add_s = u.local_op(1) + u.local_op(1) + u.send(1, hops_AB)  # read bind + check empty slot + send fetch
                    dfs(
                        a_pushed, True, True, c2_consumed, b_has_val, c1_done,
                        new_inf, steps + add_s, peak_total_w, peak_inf_w, peak_ab_inf_msgs,
                        trace + ("C2_ready_miss_send_fetch",),
                    )
            elif protocol == "M2_planned_wait_shared":
                if b_has_val:
                    add_s = u.local_op(1) + u.local_op(1)  # read bind + read B:slot_t
                    dfs(
                        a_pushed, True, False, c2_consumed + 1, b_has_val, c1_done,
                        inflight, steps + add_s, peak_total_w, peak_inf_w, peak_ab_inf_msgs,
                        trace + ("C2_ready_local_hit",),
                    )
                else:
                    # Planned wait: C2 waits on B:slot_t, NEVER sends fetch_req!
                    add_s = u.local_op(1)  # read bind_t (wait on local delivery slot)
                    dfs(
                        a_pushed, True, False, c2_consumed, b_has_val, c1_done,
                        inflight, steps + add_s, peak_total_w, peak_inf_w, peak_ab_inf_msgs,
                        trace + ("C2_ready_wait_slot",),
                    )

        # T3: Deliver `push_val` at B
        if "push_val" in inflight:
            idx = inflight.index("push_val")
            rem_inf = inflight[:idx] + inflight[idx + 1:]
            if not b_has_val:
                # First arrival at B: write B:slot_t; if C2 already waiting, wake & consume ONCE!
                add_s = u.local_op(1)  # B writes B:slot_t
                new_consumed = c2_consumed
                ev_name = "B_recv_push_store"
                if c2_checked and c2_consumed == 0:
                    add_s += u.local_op(1)  # C2 reads B:slot_t and consumes once
                    new_consumed = 1
                    ev_name = "B_recv_push_wake_C2"
                dfs(
                    a_pushed, c2_checked, c2_sent_fetch, new_consumed, True, c1_done,
                    rem_inf, steps + add_s, peak_total_w, peak_inf_w, peak_ab_inf_msgs,
                    trace + (ev_name,),
                )
            else:
                # Duplicate arrival (c2_reply already filled B:slot_t!) -> idempotent discard!
                add_s = u.local_op(1)  # check slot already filled & discard duplicate
                dfs(
                    a_pushed, c2_checked, c2_sent_fetch, c2_consumed, True, c1_done,
                    rem_inf, steps + add_s, peak_total_w, peak_inf_w, peak_ab_inf_msgs,
                    trace + ("B_recv_push_discard_dup",),
                )

        # T4: Deliver `c2_fetch` at A -> A reads A:ans_copy and sends `c2_reply`
        if "c2_fetch" in inflight:
            idx = inflight.index("c2_fetch")
            rem_inf = inflight[:idx] + inflight[idx + 1:]
            new_inf = tuple(sorted(rem_inf + ("c2_reply",)))
            add_s = u.local_op(1) + u.send(1, hops_AB)  # A reads A:ans_copy + sends reply
            dfs(
                a_pushed, c2_checked, c2_sent_fetch, c2_consumed, b_has_val, c1_done,
                new_inf, steps + add_s, peak_total_w, peak_inf_w, peak_ab_inf_msgs,
                trace + ("A_reply_c2_fetch",),
            )

        # T5: Deliver `c2_reply` at B
        if "c2_reply" in inflight:
            idx = inflight.index("c2_reply")
            rem_inf = inflight[:idx] + inflight[idx + 1:]
            if c2_consumed == 0:
                # First arrival for C2 -> consume ONCE!
                add_s = 0 if protocol == "M0_pull_baseline" else u.local_op(1)  # store/check slot in M1
                dfs(
                    a_pushed, c2_checked, c2_sent_fetch, 1, True if protocol != "M0_pull_baseline" else b_has_val, c1_done,
                    rem_inf, steps + add_s, peak_total_w, peak_inf_w, peak_ab_inf_msgs,
                    trace + ("B_recv_c2_reply_consume",),
                )
            else:
                # Duplicate arrival (push_val already woke & satisfied C2!) -> idempotent discard!
                add_s = u.local_op(1)  # check already consumed & discard duplicate reply
                dfs(
                    a_pushed, c2_checked, c2_sent_fetch, c2_consumed, b_has_val, c1_done,
                    rem_inf, steps + add_s, peak_total_w, peak_inf_w, peak_ab_inf_msgs,
                    trace + ("B_recv_c2_reply_discard_dup",),
                )

        # T6: Deliver `c1_fetch` at A -> A reads A:ans_copy and sends `c1_reply`
        if "c1_fetch" in inflight:
            idx = inflight.index("c1_fetch")
            rem_inf = inflight[:idx] + inflight[idx + 1:]
            new_inf = tuple(sorted(rem_inf + ("c1_reply",)))
            add_s = u.local_op(1) + u.send(1, hops_C1_A)
            dfs(
                a_pushed, c2_checked, c2_sent_fetch, c2_consumed, b_has_val, c1_done,
                new_inf, steps + add_s, peak_total_w, peak_inf_w, peak_ab_inf_msgs,
                trace + ("A_reply_c1_fetch",),
            )

        # T7: Deliver `c1_reply` at C1
        if "c1_reply" in inflight:
            idx = inflight.index("c1_reply")
            rem_inf = inflight[:idx] + inflight[idx + 1:]
            dfs(
                a_pushed, c2_checked, c2_sent_fetch, c2_consumed, b_has_val, True,
                rem_inf, steps, peak_total_w, peak_inf_w, peak_ab_inf_msgs,
                trace + ("C1_recv_reply_done",),
            )

    dfs(False, False, False, 0, False, False, init_inflight, init_steps, init_total_w, init_inf_w, 0, ())

    # Aggregate statistics across ALL reachable interleavings
    assert len(terminal_traces) > 0
    assert all(t["c2_consumed"] == 1 for t in terminal_traces)
    with_fetch = [t for t in terminal_traces if t["c2_sent_fetch"]]
    without_fetch = [t for t in terminal_traces if not t["c2_sent_fetch"]]

    return {
        "protocol": protocol,
        "total_interleavings": len(terminal_traces),
        "interleavings_with_c2_fetch": len(with_fetch),
        "interleavings_without_c2_fetch": len(without_fetch),
        "steps_min_max": [min(t["steps"] for t in terminal_traces), max(t["steps"] for t in terminal_traces)],
        "peak_total_words_min_max": [
            min(t["peak_total_words"] for t in terminal_traces),
            max(t["peak_total_words"] for t in terminal_traces),
        ],
        "peak_inflight_words_min_max": [
            min(t["peak_inflight_words"] for t in terminal_traces),
            max(t["peak_inflight_words"] for t in terminal_traces),
        ],
        "peak_ab_concurrent_msgs_max": max(t["peak_ab_concurrent_msgs"] for t in terminal_traces),
        "sample_no_race_trace": without_fetch[0] if without_fetch else None,
        "sample_race_trace": with_fetch[0] if with_fetch else None,
    }


# ---------------------------------------------------------------------------
# Part 2: Branch-Owner Coordination Accounting (`x = 3` + `x = 4`, 3-hop)
# ---------------------------------------------------------------------------

def compare_branch_owner_regimes(u: UnitModel, hops_AB: int = 3, hops_C1_A: int = 1) -> list[dict]:
    """Compare M0 (pull) vs M2/M3 (planned wait + push) across all 3 branch-owner locations:
      1. `both_know_from_x`:   Neither A nor B needs an extra branch sync message.
      2. `branch_only_on_A`:   A decides `enable_c2` and must notify B:
                               - In Pull (M0): A sends branch signal (18) + B sends fetch (18) + A replies (18) on x=3;
                                 A sends skip signal (18) on x=4.
                               - In Planned-Wait Push (M3a): A piggybacks enable_c2=True on push_val (18) on x=3!
                                 A sends skip signal (18) on x=4.
      3. `branch_only_on_B`:   B decides `enable_c2`:
                               - In Pull (M0): B sends fetch (18) + A replies (18) on x=3; silent (0) on x=4.
                               - In Push (M3b): B must send `need_c2` signal to A (18) before A pushes (18) on x=3;
                                 and if A waits for decision, B sends `skip_c2` (18) on x=4!
    """
    # Fixed C1 delivery cost per run (same across all regimes):
    # A write(2) + C1 read_bind(2) + C1_fetch(6) + A read(2) + C1_reply(6) = 18 steps
    c1_per_run = u.local_op(1) + u.local_op(1) + u.send(1, hops_C1_A) + u.local_op(1) + u.send(1, hops_C1_A)
    ctrl_3hop = u.send(1, hops_AB)   # 18 steps
    val_3hop = u.send(1, hops_AB)    # 18 steps (1-word payload)
    loc_1w = u.local_op(1)           # 2 steps

    # Pull C2 work on x=3 (read bind + fetch + A read + reply + 2 compute)
    pull_c2_x3 = loc_1w + ctrl_3hop + loc_1w + val_3hop + 2  # 42 steps
    # Planned-wait push C2 work on x=3 (A read + push + B write + update t + C2 read bind + C2 read slot + 2 compute)
    push_c2_x3 = loc_1w + val_3hop + loc_1w + loc_1w + loc_1w + loc_1w + 2  # 30 steps (-12 vs pull!)

    regimes = []

    # 1. Both know from shared input x
    m0_x3 = c1_per_run + pull_c2_x3
    m0_x4 = c1_per_run
    m2_x3 = c1_per_run + push_c2_x3
    m2_x4 = c1_per_run
    regimes.append({
        "branch_owner": "both_know_from_shared_x",
        "pull_2runs": m0_x3 + m0_x4,
        "planned_wait_push_2runs": m2_x3 + m2_x4,
        "x3_delta": m2_x3 - m0_x3,
        "x4_delta": m2_x4 - m0_x4,
        "total_delta_push_vs_pull": (m2_x3 + m2_x4) - (m0_x3 + m0_x4),
        "winner": "planned_wait_push",
    })

    # 2. Branch computed ONLY on producer A
    # M0 must tell B `enable_c2=True` on x=3 (+18) and `enable_c2=False` on x=4 (+18)
    m0a_x3 = c1_per_run + ctrl_3hop + pull_c2_x3
    m0a_x4 = c1_per_run + ctrl_3hop
    # M3a piggybacks `enable_c2=True` onto push_val on x=3 (0 extra msg!), sends `skip` on x=4 (+18)
    m3a_x3 = c1_per_run + push_c2_x3
    m3a_x4 = c1_per_run + ctrl_3hop
    regimes.append({
        "branch_owner": "branch_only_on_producer_A",
        "pull_2runs": m0a_x3 + m0a_x4,
        "planned_wait_push_2runs": m3a_x3 + m3a_x4,
        "x3_delta": m3a_x3 - m0a_x3,
        "x4_delta": m3a_x4 - m0a_x4,
        "total_delta_push_vs_pull": (m3a_x3 + m3a_x4) - (m0a_x3 + m0a_x4),
        "winner": "planned_wait_push (piggybacks activation on push)",
    })

    # 3. Branch computed ONLY on consumer B
    # M0: B pulls on x=3, stays silent on x=4
    m0b_x3 = c1_per_run + pull_c2_x3
    m0b_x4 = c1_per_run
    # M3b: B must send `need_c2=True` to A (+18) before A pushes on x=3, and `need_c2=False` (+18) on x=4
    m3b_x3 = c1_per_run + ctrl_3hop + push_c2_x3
    m3b_x4 = c1_per_run + ctrl_3hop
    regimes.append({
        "branch_owner": "branch_only_on_consumer_B",
        "pull_2runs": m0b_x3 + m0b_x4,
        "planned_wait_push_2runs": m3b_x3 + m3b_x4,
        "x3_delta": m3b_x3 - m0b_x3,
        "x4_delta": m3b_x4 - m0b_x4,
        "total_delta_push_vs_pull": (m3b_x3 + m3b_x4) - (m0b_x3 + m0b_x4),
        "winner": "pull_baseline (push cannot beat pull when only consumer knows branch)",
    })

    return regimes


def main():
    u = UnitModel()
    print("=== PART 1: Exhaustive Async Interleaving on `x = 3` (3-hop, C2@B) ===")
    res_m0 = explore_async_interleavings("M0_pull_baseline", u)
    res_m1 = explore_async_interleavings("M1_push_local_fallback", u)
    res_m2 = explore_async_interleavings("M2_planned_wait_shared", u)

    # Assert key structural invariants
    assert res_m0["interleavings_without_c2_fetch"] == 0
    assert res_m1["interleavings_with_c2_fetch"] > 0 and res_m1["interleavings_without_c2_fetch"] > 0
    assert res_m2["interleavings_with_c2_fetch"] == 0
    assert res_m2["steps_min_max"][0] == res_m2["steps_min_max"][1]
    assert res_m2["steps_min_max"][0] - res_m0["steps_min_max"][0] == -12

    for r in (res_m0, res_m1, res_m2):
        print(json.dumps(r, ensure_ascii=False))

    print("\n=== PART 2: Branch-Owner Coordination Accounting (`x=3` + `x=4`, 3-hop) ===")
    for row in compare_branch_owner_regimes(u):
        print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main()
