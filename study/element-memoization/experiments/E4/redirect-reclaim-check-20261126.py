"""Codex conjecture 1 (2026-11-26): when may A delete its copy of t after redirect?

Setup (honest, deterministic, asynchronous messages with arbitrary delay):
  H holds the binding of logical location t (initially t -> A).
  A and B both hold the value of t (n words).
  Consumers C1, C2 each: ask H where t is, get an address, fetch from it.
  At some point H redirects t -> B. After that, A wants to free its copy.

Every interleaving of message sends/receives is explored. Policies for A:
  P0 delete_on_notify : H tells A "redirected"; A deletes immediately.
  P1 forward_pointer  : on notify, A replaces the value by a 1-word pointer to B;
                        late fetches are forwarded to B, which replies to the consumer.
  P2 count_from_home  : H piggybacks k = number of resolutions it answered with A;
                        A deletes once it has served k fetches.
  P3 hold_to_end      : A keeps the value until every consumer is done.

Costs use the whitepaper v0.20 §5 reference model (alpha_loc=1, beta_loc=1, alpha_hop=4,
beta_hop=1, h_hdr=1, w_addr=1, one hop everywhere). Local cost only when resident storage is
actually read or written. Space M(t) = resident words + in-flight header+payload.
This is an enumeration of one small scenario, not a model of the network.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field, replace

ALPHA_LOC, BETA_LOC, ALPHA_HOP, BETA_HOP, HDR = 1, 1, 4, 1, 1


def local(n):
    return ALPHA_LOC + BETA_LOC * n


def send(n):
    return ALPHA_HOP + BETA_HOP * (HDR + n)


@dataclass(frozen=True)
class St:
    binding: str = "A"
    rd: bool = False
    a_store: str = "val"          # val | fwd | none
    issued_A: int = 0
    served_A: int = 0
    expected: int | None = None   # P2 only
    msgs: tuple = ()              # sorted tuple of messages
    phase: tuple = ("init", "init")
    failed: bool = False
    forwarded: int = 0
    steps: int = 0
    words: int = 0
    peak: int = 0
    trace: tuple = ()


def with_msgs(st, add=(), remove=None):
    m = list(st.msgs)
    if remove is not None:
        m.remove(remove)
    m.extend(add)
    return tuple(sorted(m))


def mem(st, delta):
    w = st.words + delta
    return replace(st, words=w, peak=max(st.peak, w))


def msg_words(payload):
    return HDR + payload


def initial(policy, n):
    words = 1 + n + n + (1 if policy == "P2" else 0)   # binding + A copy + B copy (+ served counter)
    return St(words=words, peak=words)


def successors(st: St, policy: str, n: int):
    out = []
    # consumers start
    for i in (0, 1):
        if st.phase[i] == "init":
            m = ("res", i)
            s = replace(st, phase=tuple("wait_res" if j == i else p for j, p in enumerate(st.phase)),
                        msgs=with_msgs(st, add=[m]), steps=st.steps + send(1), trace=st.trace + (f"C{i+1}->H resolve",))
            out.append(mem(s, msg_words(1)))
    # H redirects
    if not st.rd:
        s = replace(st, binding="B", rd=True, steps=st.steps + local(1), trace=st.trace + ("H redirect t->B",))
        if policy in ("P0", "P1", "P2"):
            payload = 1
            s = replace(s, msgs=with_msgs(s, add=[("notify", st.issued_A)]), steps=s.steps + send(payload))
            s = mem(s, msg_words(payload))
        out.append(s)
    for m in set(st.msgs):
        kind = m[0]
        if kind == "res":
            i = m[1]
            s = replace(st, msgs=with_msgs(st, remove=m), steps=st.steps + local(1))
            s = mem(s, -msg_words(1))
            addr = st.binding
            s = replace(s, issued_A=st.issued_A + (addr == "A"),
                        msgs=with_msgs(s, add=[("addr", i, addr)]), steps=s.steps + send(1),
                        trace=st.trace + (f"H answers C{i+1}: {addr}",))
            out.append(mem(s, msg_words(1)))
        elif kind == "addr":
            _, i, x = m
            s = replace(st, msgs=with_msgs(st, remove=m), steps=st.steps + send(1),
                        phase=tuple("wait_val" if j == i else p for j, p in enumerate(st.phase)),
                        trace=st.trace + (f"C{i+1}->{x} fetch",))
            s = mem(s, -msg_words(1))
            s = replace(s, msgs=with_msgs(s, add=[("fetch", i, x)]))
            out.append(mem(s, msg_words(1)))
        elif kind == "fetch":
            i, x = m[1], m[2]
            payload_in = 2 if len(m) > 3 else 1
            s = replace(st, msgs=with_msgs(st, remove=m))
            s = mem(s, -msg_words(payload_in))
            if x == "B":
                s = replace(s, steps=s.steps + local(n) + send(n), msgs=with_msgs(s, add=[("val", i)]),
                            trace=st.trace + (f"B serves C{i+1}",))
                out.append(mem(s, msg_words(n)))
            else:
                if st.a_store == "none":
                    out.append(replace(s, failed=True, trace=st.trace + (f"A has nothing for C{i+1}: FAIL",)))
                    continue
                served = st.served_A + 1
                extra = local(1) if policy == "P2" else 0       # bump served counter
                if st.a_store == "val":
                    s = replace(s, served_A=served, steps=s.steps + local(n) + send(n) + extra,
                                msgs=with_msgs(s, add=[("val", i)]), trace=st.trace + (f"A serves C{i+1}",))
                    s = mem(s, msg_words(n))
                else:  # forward pointer
                    s = replace(s, served_A=served, forwarded=st.forwarded + 1,
                                steps=s.steps + local(1) + send(2),
                                msgs=with_msgs(s, add=[("fetch", i, "B", "fwd")]),
                                trace=st.trace + (f"A forwards C{i+1} to B",))
                    s = mem(s, msg_words(2))
                if policy == "P2" and s.expected is not None and s.a_store == "val" and s.served_A >= s.expected:
                    s = mem(replace(s, a_store="none", steps=s.steps + ALPHA_LOC,
                                    trace=s.trace + ("A deletes (count reached)",)), -n)
                out.append(s)
        elif kind == "val":
            i = m[1]
            s = replace(st, msgs=with_msgs(st, remove=m),
                        phase=tuple("done" if j == i else p for j, p in enumerate(st.phase)),
                        trace=st.trace + (f"C{i+1} has value",))
            s = mem(s, -msg_words(n))
            if policy == "P3" and all(p == "done" for p in s.phase) and s.a_store == "val":
                s = mem(replace(s, a_store="none", steps=s.steps + ALPHA_LOC, trace=s.trace + ("A deletes (task end)",)), -n)
            out.append(s)
        elif kind == "notify":
            k = m[1]
            s = replace(st, msgs=with_msgs(st, remove=m))
            s = mem(s, -msg_words(1))
            if policy == "P0":
                s = mem(replace(s, a_store="none", steps=s.steps + ALPHA_LOC, trace=st.trace + ("A deletes on notify",)), -n)
            elif policy == "P1":
                s = mem(replace(s, a_store="fwd", steps=s.steps + local(1), trace=st.trace + ("A keeps pointer only",)), 1 - n)
            elif policy == "P2":
                s = mem(replace(s, expected=k, steps=s.steps + local(1), trace=st.trace + (f"A expects {k}",)), 1)
                if s.served_A >= k:
                    s = mem(replace(s, a_store="none", steps=s.steps + ALPHA_LOC,
                                    trace=s.trace + ("A deletes (count reached)",)), -n)
            out.append(s)
    return out


def explore(policy, n):
    agg = {"traces": 0, "failed": 0, "steps": [10**9, -1], "peak": [10**9, -1],
           "forwarded_max": 0, "A_copy_deleted_in_all_ok_traces": True}
    shortest_fail = None
    stack = [initial(policy, n)]
    while stack:
        st = stack.pop()
        if st.failed:
            agg["traces"] += 1
            agg["failed"] += 1
            if shortest_fail is None or len(st.trace) < len(shortest_fail):
                shortest_fail = st.trace
            continue
        succ = successors(st, policy, n)
        if not succ:
            assert all(p == "done" for p in st.phase) and st.rd and not st.msgs, st
            agg["traces"] += 1
            agg["steps"][0] = min(agg["steps"][0], st.steps)
            agg["steps"][1] = max(agg["steps"][1], st.steps)
            agg["peak"][0] = min(agg["peak"][0], st.peak)
            agg["peak"][1] = max(agg["peak"][1], st.peak)
            agg["forwarded_max"] = max(agg["forwarded_max"], st.forwarded)
            if policy != "P1" and st.a_store != "none":
                agg["A_copy_deleted_in_all_ok_traces"] = False
            continue
        stack.extend(succ)
    agg["shortest_failing_trace"] = list(shortest_fail) if shortest_fail else None
    return agg


if __name__ == "__main__":
    for n in (1, 16):
        for policy in ("P0", "P1", "P2", "P3"):
            r = explore(policy, n)
            print(json.dumps({"n_words": n, "policy": policy, **r}, ensure_ascii=False))
