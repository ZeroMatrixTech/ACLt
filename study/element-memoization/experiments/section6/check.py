# SPDX-License-Identifier: Apache-2.0
"""§6 finite two-node placement, dependency checks and joint delivery costs."""

from dataclasses import dataclass, replace
from graphlib import CycleError, TopologicalSorter
from itertools import product
from pathlib import Path
import runpy


E3 = runpy.run_path(str(Path(__file__).resolve().parents[1] / "E3" /
                       "e3-element-merge-and-schedulability-20261125.py"))
U = E3["UnitModel"]()

# Insertion order fixes the serial order on each node. The first and last
# positions are the input and sink. The middle positions each cost one op.
TRIP = dict(t=(), f=("t",), sink=("f",))
FORK = dict(t=(), f=("t",), h=("t",), add_fh=("f", "h"), z=("add_fh",), sink=("z",))
CHAIN = dict(t=(), f=("t",), g=("f",), h=("g",), sink=("h",))
SERIAL = dict(t=(), f=("h",), h=("t",), sink=("f",))
OPS = dict(f=lambda x: x + 1, h=lambda x: x * 2, add_fh=lambda x, y: x + y,
           g=lambda x: x + 3, z=lambda x: x * 3, sink=lambda x: x)


@dataclass(frozen=True)
class Plan:
    name: str
    nodes: str
    batch: bool = False
    guard: str = ""  # optional source for a positive-value test on A
    rewrite: int = 0
    planning: int = 0


@dataclass(frozen=True)
class Task:
    inputs: dict
    allowed: tuple
    base: Plan
    hops: int = 1
    storage: bool = False
    routes: tuple = ("AB", "BA")
    input_words: int = 1

    def transfer(self, words):
        return U.send(words, self.hops) + (2 * U.local_op(words) if self.storage else 0)


@dataclass
class Schedule:
    order: tuple
    host: dict
    packets: dict
    work: int
    test: int
    notice: int


def prepare(task, plan):
    """Return schedule (or rejection reason) and the abstract search cost."""
    host = dict(zip(task.inputs, plan.nodes, strict=True))
    deps = {key: set() for key in task.inputs}
    last, packets = {}, {}
    search = 1  # inspect plan
    for dst, allowed in zip(task.inputs, task.allowed, strict=True):
        node = host[dst]
        search += 1
        if node not in allowed:
            return "pinned", search
        if node in last:
            deps[dst].add(last[node])
        last[node] = dst
        for src in task.inputs[dst]:
            search += 1
            if host[src] == node:
                deps[dst].add(src)
                continue
            route = host[src] + node
            if route not in task.routes:
                return "no_route", search
            batch = plan.batch and route == "BA" and src in ("f", "h")
            packet = route + ":" + ("fh" if batch else src)
            packets.setdefault(packet, set()).add(src)
            deps[dst].add(packet)
    # A packet waits for all its producers. Guard events are dependencies only.
    for packet, sources in packets.items():
        deps[packet] = sources.copy()
    if plan.guard:
        if plan.guard not in task.inputs:
            return "no_guard_input", search
        if "AB" not in task.routes:
            return "no_notice_route", search
        deps["test"] = {plan.guard}
        deps["notify"] = {"test"}
        for key in task.inputs:
            if key != "t":
                deps[key].add("test" if host[key] == "A" else "notify")
        for packet in packets:
            deps[packet].add("test" if packet.startswith("A") else "notify")
    search += len(deps) + sum(map(len, deps.values()))
    try:
        order = tuple(TopologicalSorter(deps).static_order())
    except CycleError:
        return "cycle", search

    # Score the actual packet set. No trial arithmetic contributes to search.
    work = len(task.inputs) - 2
    for sources in packets.values():
        work += task.transfer(sum(task.input_words if s == "t" else 1 for s in sources))
    test = int(bool(plan.guard))
    notice = task.transfer(1) if plan.guard else 0
    search += len(packets) + 1  # price packets and compare totals
    return Schedule(order, host, packets, work, test, notice), search


def replay(task, schedule, x):
    """Execute deliveries, using only local values. Recount each event independently."""
    local = {"A": {}, "B": {}}
    sent = []
    work = 0
    for event in schedule.order:
        if event in schedule.packets:
            src, dst = event[:2]
            names = sorted(schedule.packets[event])
            for name in names:
                local[dst][name] = local[src][name]
            words = task.input_words if names == ["t"] else len(names)
            work += task.hops * (5 + words)
            if task.storage:
                work += 2 * (1 + words)
            sent.append(event)
        elif event == "test":
            assert x > 0  # only the taken path reaches guarded replay
        elif event == "notify":
            assert schedule.notice == task.hops * 6 + 4 * int(task.storage)
        else:
            values = local[schedule.host[event]]
            if event == "t":
                values[event] = x
            else:
                values[event] = OPS[event](*(values[src] for src in task.inputs[event]))
                work += int(event != "sink")
    assert work == schedule.work
    return local["A"]["sink"], sorted(sent)


def choose(task, candidates, x):
    base, base_search = prepare(task, task.base)
    search = base_search if candidates else 0
    selected, schedule = task.base, base
    test = notice = 0
    visits = []
    for plan in candidates:
        candidate, cost = prepare(task, plan)
        search += cost
        if isinstance(candidate, str):
            visits.append(candidate)
            continue
        delta = (candidate.work + candidate.test + candidate.notice
                 + plan.rewrite + plan.planning - base.work)
        visits.append(str(delta))
        if delta < 0:
            test, notice = candidate.test, candidate.notice
            assert not plan.guard or plan.guard == "t"
            if plan.guard and x <= 0:
                visits.append("false")
                break  # notify B to retain the original plan
            selected, schedule = plan, candidate
            break
    value, messages = replay(task, schedule, x)
    answer, _ = replay(task, base, x)  # independent control after selection
    assert value == answer
    delta = schedule.work + test + notice + selected.rewrite + selected.planning - base.work
    print(selected.name, ",".join(visits) or "-", value, ",".join(messages) or "-",
          base.work, schedule.work, test, notice, selected.rewrite, selected.planning,
          delta, search, delta + search)
    return selected, visits, delta, delta + search


def check_joint(task):
    print("hops storage plan answer data_packets compute_plus_delivery")
    for hops, storage in product((1, 3), (False, True)):
        case = replace(task, hops=hops, storage=storage)
        costs = []
        for moved, batch in product((False, True), repeat=2):
            plan = Plan(("base", "batch", "move", "both")[2 * moved + batch],
                        "ABBBBA" if moved else "ABBABA", batch)
            schedule, _ = prepare(case, plan)
            edges = [(src, dst) for dst, inputs in case.inputs.items() for src in inputs]
            sizes = {key: 8 if key == "t" else 1 for key in case.inputs}
            reference = E3["symmetric_whole_graph_steps"](
                U, schedule.host, edges, sizes, shared_input_per_dst_node=True,
                batch_same_pair_outputs=batch, hops=hops, bill_endpoint_storage=storage)
            assert schedule.work == reference
            for x in (-4, 0, 3):
                answer, messages = replay(case, schedule, x)
                assert answer == 3 * (3 * x + 1)
            if moved:
                assert messages == ["AB:t", "BA:z"]
            costs.append(schedule.work)
            print(hops, int(storage), plan.name, answer, ",".join(messages), schedule.work)
        base, batched, moved, both = costs
        separate = (base - batched) + (base - moved)
        joint = base - both
        assert moved == both and separate - joint == 5 * hops + 2 * int(storage)
        print("separate joint overcount", separate, joint, separate - joint)


def main():
    fork = Task(FORK, ("A", "B", "B", "AB", "B", "A"), Plan("original", "ABBABA"),
                input_words=8)
    check_joint(fork)
    trip = Task(TRIP, ("A", "AB", "A"), Plan("original", "ABA"), hops=3)
    local = Plan("local", "AAA")
    print("case chosen visits answer data_packets baseline work test notice rw plan delta search full")
    for fee in (35, 36, 37):
        print("roundtrip" + str(fee), end=" ")
        plan = replace(local, rewrite=fee - 2, planning=2)
        decision, visits, delta, full = choose(trip, [plan], 3)
        assert visits == [str(fee - 36)]
        assert decision == (plan if fee == 35 else trip.base)
        assert delta == min(0, fee - 36) and full > 0

    batched = replace(fork.base, name="batch", batch=True)
    moved = Plan("moved", "ABBBBA")
    combined = replace(moved, name="both", batch=True, planning=2, rewrite=18)
    pinned = replace(fork, allowed=("A", "B", "B", "A", "B", "A"))
    plain = replace(trip, base=local, routes=("AB",))
    chain = Task(CHAIN, ("A", "B", "A", "B", "A"), Plan("chain", "ABABA"))
    blocked = replace(chain.base, name="blocked", batch=True)
    serial = Task(SERIAL, ("A", "AB", "A", "A"), Plan("serial", "ABAA"))
    late = replace(local, guard="f")
    guarded = replace(local, guard="t")
    guarded_move = replace(moved, guard="t")
    for name, task, candidates, x, expected, visits, delta in [
        ("double_count", fork, [combined], 3, fork.base, ["2"], 0),
        ("first", fork, [batched, moved], 3, batched, ["-5"], -5),
        ("reverse", fork, [moved, batched], 3, moved, ["-18"], -18),
        ("pinned", pinned, [moved, batched], 3, batched, ["pinned", "-5"], -5),
        ("route", plain, [trip.base], 3, local, ["no_route"], 0),
        ("batch_wait", chain, [blocked], 3, chain.base, ["cycle"], 0),
        ("serial_wait", serial, [Plan("all_a", "AAAA")], 3, serial.base, ["cycle"], 0),
        ("late_test", trip, [late, local], 3, local, ["cycle", "-36"], -36),
        ("true", trip, [guarded], 3, guarded, ["-17"], -17),
        ("false", trip, [guarded], -3, trip.base, ["-17", "false"], 19),
        ("move_true", fork, [guarded_move], 3, guarded_move, ["-11"], -11),
        ("move_false", fork, [guarded_move], -3, fork.base, ["-11", "false"], 7),
        ("empty", trip, [], 3, trip.base, [], 0),
        ("full_gain", trip, [local], 3, local, ["-36"], -36),
    ]:
        print(name, end=" ")
        result = choose(task, candidates, x)
        assert result[:3] == (expected, visits, delta)
        if name == "full_gain":
            assert result[3] == -5


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    main()
