"""Re-check of Gemini's [E5] (2026-11-27) under two changes to its timeline.

E5 fixes every answer at 1 word, and its ledger frees each message at the instant it is sent,
so C1's request to A (sent before the redirect, answered at the end) occupies no space while it
waits. This script replays E5's event order for the delivery policies with:
  - n: answer size in words (copies, answer messages, answer reads/writes); requests stay 1 word;
  - hold_c1_req: keep C1's 2-word request live from its send until A handles it;
  - free_B_early (extra policy P2a_freeB): B's copy is dropped right after C2, its only reader.
With n=1 and hold_c1_req=False it must reproduce E5's own numbers (checked by assert).
Loop arithmetic, discovery and plan words are E5's own code and values.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
p = Path(__file__).resolve().parent / "e5-schedule-gated-delivery-timeline-20261127.py"
spec = importlib.util.spec_from_file_location("e5", p)
e5 = importlib.util.module_from_spec(spec)
sys.modules["e5"] = e5
spec.loader.exec_module(e5)

HOPS_AB, HOPS_C1_A = 3, 1


def run(policy, n, hold_c1_req, use_plan=True):
    u = e5.UnitModel()
    led = e5.TimelineLedger(u)
    led.set_phase("phase0_discovery")
    if use_plan:
        led.alloc("disc:index", 87, "disc")
        led.compute(827)
        led.alloc("plan", 4, "plan")
        led.free("disc:index")
    runs = []
    for name, x, enable_c2, expected in (("run1_x3", 3, True, 114225), ("run2_x4", 4, False, 47675)):
        led.set_phase(name)
        s0 = led.steps
        acc = e5.eval_loop_arithmetic(led, x, 50, use_plan)
        s1 = led.steps
        led.local_op(n)
        led.alloc("A:ans", n, "A_store")
        led.alloc("C1:bind_A", 1, "c1bind")
        led.alloc("meta:t_loc", 1, "tloc")
        led.local_op(1)
        if hold_c1_req:
            led.alloc("inflight:C1_req", u.header_words + 1, "send:C1_fetch_to_A")
            led.steps += u.send(1, HOPS_C1_A)
        else:
            led.send("C1_fetch_to_A", 1, HOPS_C1_A)
        to_B = policy == "P1_eager" or (policy.startswith("P2a") and enable_c2)
        if to_B:
            led.local_op(n)
            led.send("A_copy_to_B", n, HOPS_AB)
            led.local_op(n)
            led.alloc("B:ans", n, "B_store")
            led.local_op(1)
        c2 = 0
        if enable_c2:
            led.alloc("C2:bind_t", 1, "c2act")
            led.local_op(1)
            if to_B:
                led.local_op(n)
                if policy == "P2a_freeB":
                    led.free("B:ans")
            else:
                led.send("C2_fetch_to_A", 1, HOPS_AB)
                led.local_op(n)
                led.send("A_reply_to_C2", n, HOPS_AB)
            led.compute(1)
            c2 = 2 * acc
            led.free("C2:bind_t")
        if hold_c1_req:
            led.free("inflight:C1_req")
        led.local_op(n)
        led.send("A_reply_to_C1", n, HOPS_C1_A)
        out = acc + c2
        if enable_c2:
            led.compute(1)
        assert out == expected
        for o in ("A:ans", "B:ans", "meta:t_loc", "C1:bind_A"):
            if o in led.live:
                led.free(o)
        runs.append({"delivery": led.steps - s1, "peak": led.phase_peaks[name]["peak_words"],
                     "peak_at": led.phase_peaks[name]["peak_event"]})
    if use_plan:
        led.free("plan")
    return {"W_total": led.steps, "runs": runs}


def gemini_numbers():
    out = {}
    for pol, mine in (("P0_all_from_A", "P0"), ("P1_eager_copy_B", "P1_eager"), ("P2a_sched_gated_0step", "P2a")):
        r = e5.run_two_input_timeline(e5.UnitModel(), use_hoisted_plan=True, delivery_policy=pol,
                                      hops_AB=3, c2_on_B=True, b_has_initial_copy=False)
        out[mine] = (r["W_total_2runs"], [x["delivery_steps"] for x in r["runs"]],
                     [x["phase_peak_words"] for x in r["runs"]])
    return out


if __name__ == "__main__":
    ref = gemini_numbers()
    for pol, (w, d, pk) in ref.items():
        mine = run(pol, 1, False)
        assert (mine["W_total"], [r["delivery"] for r in mine["runs"]], [r["peak"] for r in mine["runs"]]) == (w, d, pk), pol
    print(json.dumps({"reproduces_E5_at_n1": True}))
    for n in (1, 16):
        for hold in (False, True):
            a0 = run("P0", n, hold, use_plan=False)["W_total"]
            for pol in ("P0", "P1_eager", "P2a", "P2a_freeB"):
                r = run(pol, n, hold)
                print(json.dumps({"n": n, "hold_c1_req": hold, "policy": pol, "W_total": r["W_total"],
                                  "dW_vs_A0": r["W_total"] - a0,
                                  "delivery_x3_x4": [x["delivery"] for x in r["runs"]],
                                  "peak_x3_x4": [x["peak"] for x in r["runs"]],
                                  "peak_at": [x["peak_at"] for x in r["runs"]]}))
    # x=3 delivery, push-to-B-and-store (P2a) minus pull-from-A (P0), vs. 2n + 4 - 6d with d = 3
    sweep = {n: run("P2a", n, False)["runs"][0]["delivery"] - run("P0", n, False)["runs"][0]["delivery"]
             for n in range(1, 11)}
    assert all(v == 2 * n + 4 - 6 * HOPS_AB for n, v in sweep.items())
    print(json.dumps({"x3_push_minus_pull_by_n": sweep, "formula": "2n + 4 - 6d, d = 3"}))
