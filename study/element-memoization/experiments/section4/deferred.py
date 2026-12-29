# SPDX-License-Identifier: Apache-2.0
"""Keep the ordinary producer untouched until the previous decision boundary."""

import sys
from collections import Counter

from before import price
from cutoff import Both, EDGE, Edge, FRESH, Seen, Single, specialize
from discovery import U, WORD
from propagate import batches, count_ops, growth, limits
from admission import plain
from consumption import signature


class Deferred:
    def remaining(self, t, need):
        # Pass two arguments and return a word, test type, only load children
        # and call again while there are still operations to find.
        c = self.costs
        c["visit"] += 2 * U.local_op(2) + 2 * WORD + 1
        if not isinstance(t, tuple):
            return need
        c["subtract"] += 2
        if need == 1:
            return 0
        c["left"] += WORD + 1
        need = self.remaining(t[1], need - 1)
        if not need:
            return 0
        c["right"] += WORD
        return self.remaining(t[2], need)

    def start_here(self, source):
        t, form, tail = source
        c = self.costs
        c["read"] += U.local_op(3) + WORD + 2
        if not form:
            short = self.remaining(t, self.floor)
        elif form == 1:
            c["pair"] += 2
            short = self.remaining(t, self.floor // 2)
        else:
            c["suffix"] += 4
            target = (self.floor - 1) // 2
            short = self.remaining(t, target)
            if short:
                c["rest"] += 4
                short = self.remaining(tail, self.floor - 2 - 2 * (target - short))
        return self.skip(source) if short else super().start_here(source)


class CheckEdge(Deferred, Edge):
    pass


class CheckSingle(Deferred, Single):
    pass


class CheckBoth(Deferred, Both):
    pass


CHECK = {Edge: CheckEdge, Single: CheckSingle, Both: CheckBoth}


class OneMore(Single):
    """Where the old tiny check is mandatory, rule out one extra operation."""

    def tiny(self, child):
        self.costs["read_child"] += WORD
        self.costs["grandchildren"] += U.local_op(2) + 3
        a, b = child[1], child[2]
        if isinstance(a, tuple):
            if isinstance(b, tuple):
                return False
            return super().tiny(a)
        if not isinstance(b, tuple):
            return True
        return super().tiny(b)


class SmallTail(Edge):
    """Only a leaf T followed by a one-operation U has three ops here."""

    def tail(self, t, form, u):
        self.costs["child"] += 1
        if type(u) is Seen:
            return self.skip((t, form, u))
        self.costs["kind_t"] += 1
        if not isinstance(t, tuple) and self.tiny(u):
            return self.skip((t, form, u))
        return self.start_here((t, form, u))


def local(kind, gate):
    # A separate, constant-size check for the specific three-op case.
    c = Counter(select=WORD + 1)
    if kind is Both:
        return None, c.total()
    if kind is Edge:
        c["leaf_possible"] += WORD + 1
        if not gate.possible:
            return None, c.total()
    fixed, rate = price(3, 0, c)
    c["hits"] += WORD + 2
    if gate.summary[1] * rate > fixed:
        return None, c.total()
    c["bind"] += 2 * WORD
    return (SmallTail if kind is Edge else OneMore)(gate), c.total()


def cohort(first, shape, bits, count):
    from batch import decide
    from targets import by_minimum

    base = decide(count, bits, shape, base_only=False, builder=by_minimum)
    if base.path != "dispatch":
        print("unchanged", first, count, sum(bits), base.path)
        return
    route, old, lower, scan = limits(count, shape, bits)
    kind, extra = specialize(shape, route.gate)
    current = kind(route.gate)
    delay = CHECK[kind](route.gate)
    delay.floor = lower
    small, bind = local(kind, route.gate)
    setup = route.costs.total() + EDGE + extra
    # Charge old floor retention, the scan, binding, publishing the new limit.
    rows = dict(split=Counter(setup=setup), defer=Counter(setup=setup + scan + 5 * WORD),
                local=Counter(setup=setup + bind))
    total = avoid = 0
    for i in range(first, first + count):
        ref = current.run(i, bits, shape)
        source, x, _ = current.receipt
        original = plain(source, x, bits)
        total += original[2]
        accepted = not isinstance(ref[1], dict)
        delta = growth(ref[1], ref[2], original) if accepted else 0
        avoid += max(0, delta)
        t, form, tail = source
        n = count_ops(t) * (1 if not form else 2) + form + count_ops(tail)
        for label, g in (("split", current), ("defer", delay), ("local", small or current)):
            trial = ref if g is current else g.run(i, bits, shape)
            assert g.receipt == current.receipt
            r = rows[label]
            r["fee"] += g.costs.total()
            start = not isinstance(trial[1], dict)
            if label == "defer":
                assert start == (accepted and n >= lower)
            if start:
                assert accepted and trial[2] == ref[2]
                assert signature(trial[0]) == signature(original[0]) and not trial[1].pending
                assert sum(trial[2][0]) == original[1]["acc"]
                assert growth(trial[1], trial[2], original) == delta
                r["after"] += delta
            else:
                assert trial == original
                if accepted:
                    assert delta >= 0 and (label != "local" or n == 3)
                    r["pruned"] += 1
                    r["avoided"] += delta
    print("first", first, "count", count, "hits", sum(bits), "plain", total, "old", old,
          "floor", lower, "potential", avoid, "local", type(small).__name__)
    for label, r in rows.items():
        print(label, *(f"{k}={r[k]}" for k in ("setup", "fee", "after", "pruned", "avoided")),
              "net", r["setup"] + r["fee"] + r["after"])
    sys.stdout.flush()


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    for label in sys.argv[1:] or FRESH:
        print("batch", label)
        for args in batches(label):
            cohort(*args)
