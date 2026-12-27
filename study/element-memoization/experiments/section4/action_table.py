# SPDX-License-Identifier: Apache-2.0
"""Cache structural actions only. The current record always goes through decide."""

from collections import Counter

from batch import Route, decide
from discovery import U, WORD
from targets import BIND, Minimum, by_minimum

# The same adapter, binder and three action slots as targets.by_minimum.
INSTALL = (2 * U.local_op(2) + 1 + BIND + WORD
           + 3 * (2 * WORD + WORD) + 2 * U.local_op(3))
MODES = ("row", "bank", "direct", "span")


def actions(floor, sub, tail, c, capture):
    """Evaluate just the entries read by by_minimum, in its original order."""
    # For single T the final top is also the full size quoted by after_scan.
    top = 1 + 2 * sub
    assert 0 < floor <= top
    low, high = 0, top
    c["compute"] += 2 * U.local_op(3) + 4 + 2  # arguments, maxima, initial bounds

    def test(maximum):
        nonlocal low, high
        # Scalar argument and result, call/return, comparison, branch, mode.
        c["compute"] += 2 * WORD + 2 + 2 + 1
        passed = maximum >= floor
        if capture:
            c["bounds"] += 3  # choose side, compare and branch
            if passed:
                if maximum < high:
                    c["bounds"] += 1
                    high = maximum
            elif maximum > low:
                c["bounds"] += 1
                low = maximum
        return passed

    def first(size):
        c["compute"] += 2 * WORD + 2
        if test(size):
            return 0
        c["compute"] += 2
        twice = 2 * size
        if test(twice + 1):
            return 1
        c["compute"] += 2
        return 2 if test(twice + 2 + tail) else 3

    possible = test(2 + tail)
    values = (possible, first(1), first(1 + sub), first(top))
    c["compute"] += 2 * U.local_op(4) + 2 * U.local_op(3)
    return values, low, high


class Actions:
    """One single-tree stream, fixed grammar and price policy.

    Only (sub, tail) and a quoted floor select an entry. No prior summary,
    record, generator, value, position or decision to dispatch is saved.
    """

    def __init__(self, mode):
        if mode not in MODES:
            raise ValueError(mode)
        self.mode = mode
        self.shape = self.slot = None
        self.opening = 3 * WORD if mode != "direct" else WORD

    def _discard(self, c, field):
        c[field] += WORD + 1
        if self.slot is None:
            return
        c[field] += WORD + 1
        if self.mode == "bank":
            for entry in self.slot:
                c[field] += WORD + 2
                if entry is not None:
                    c[field] += U.local_op(4)
            c[field] += WORD
        else:
            c[field] += U.local_op(3) + U.local_op(4)
        self.slot = None
        c[field] += WORD

    def close(self):
        c = Counter(init=self.opening, close=WORD)
        self.opening = 0
        if self.mode != "direct":
            self._discard(c, "close")
            self.shape = None
            c["close"] += WORD
        return c

    def _lookup(self, floor, sub, tail, c):
        c["key"] += U.local_op(2) + WORD + 1
        shape = sub, tail
        if self.shape is not None:
            c["equal"] += 2 * U.local_op(2) + 2 + 1
            if self.shape != shape:
                self._discard(c, "invalidate")
                c["invalidate"] += WORD
                self.shape = None
        c["lookup"] += 1
        if self.shape is None:
            self.shape = shape
            c["save"] += WORD
        c["lookup"] += 2 * WORD + 2  # mode, slot and two tests
        if self.mode == "bank":
            if self.slot is None:
                # The full binary T has 1+2*sub operations. Include slot zero.
                size = 2 + 2 * sub
                self.slot = [None] * size
                c["allocate"] += 2 + size * WORD + WORD
            c["lookup"] += WORD + 3  # bounds, address, load and presence
            return self.slot[floor]
        if self.slot is None:
            return None
        low, high, values = self.slot
        c["lookup"] += U.local_op(3)
        c["equal"] += 2
        if low < floor:
            c["equal"] += 2
            if floor <= high:
                return values
        self._discard(c, "invalidate")
        return None

    def __call__(self, floor, sub, tail, summary, c):
        # Called by the original decision only after it has paid for this
        # record's scan, quote, admission and search for the first floor.
        c["lookup"] += WORD + 1
        mode = self.mode
        values = None if mode == "direct" else self._lookup(floor, sub, tail, c)
        c["lookup"] += 1
        if values is not None:
            c["restore"] += U.local_op(4)
        else:
            c["lookup"] += 1
            if mode in ("row", "bank"):
                # Control with the original full 12-entry builder on misses.
                result = by_minimum(floor, sub, tail, summary, Counter())
                c["rebuild"] += result.costs.total()
                g = result.gate
                values = (g.possible, g.zero, g.one, g.two)
                c["save"] += 4 * WORD + U.local_op(4) + 1
                if mode == "row":
                    self.slot = (floor - 1, floor, values)
                    c["save"] += 1 + U.local_op(3) + WORD
                else:
                    self.slot[floor] = values
                    c["save"] += WORD + 2
                result.costs = c
                return result
            c["lookup"] += 2
            values, low, high = actions(floor, sub, tail, c, mode == "span")
            if mode == "span":
                self.slot = low, high, values
                c["save"] += U.local_op(3) + WORD

        # No cached quote. In particular two batches taking the same action
        # can enter on different rounds, and even have different hit counts.
        c["deliver"] += INSTALL
        g = Minimum(summary, values[0])
        g.zero, g.one, g.two = values[1], values[2], values[3]
        return Route("dispatch", c, g)

    def prepare(self, count, bits, shape, *, pricer=None):
        if not shape[2]:
            raise ValueError("the single-tree builder is required")
        p = decide(count, bits, shape, base_only=False, builder=self, pricer=pricer)
        p.costs["init"] += self.opening
        p.costs["form"] += WORD + 1
        self.opening = 0
        return p
