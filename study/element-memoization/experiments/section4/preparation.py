# SPDX-License-Identifier: Apache-2.0
"""Reuse only the immutable output of batch.after_scan, within one stream."""

from collections import Counter
from typing import NamedTuple

from batch import MIN_WATCH, TABLE_WORK, Route, SharedWhole, after_scan, decide
from discovery import U, WORD
from targets import by_minimum


class Saved(NamedTuple):
    path: str
    summary: tuple
    possible: bool | None
    zero: int | None
    one: int | None
    two: int | None


def fresh(count, bits, shape):
    return decide(count, bits, shape, base_only=False, builder=by_minimum)


def match(a, b, cost, field):
    # Length already checked. Stop before reading a disjoint suffix.
    steps = 1
    for x, y in zip(a, b, strict=True):
        steps += 2 * WORD + 3  # read both, advance, compare, branch
        if x != y:
            cost[field] += steps
            return False
    cost[field] += steps + 1
    return True


def snapshot(n):
    # One independent contiguous copy of n Boolean words and its length.
    return 2 * U.local_op(n) + 2 * WORD


class Preparation:
    """One local stream of Boolean lists/tuples. Never store a live generator.

    exact: one snapshot; last: one count; index: one slot per possible count.
    The code, cost convention and builder are fixed for the stream's lifetime.
    """

    def __init__(self, mode):
        if mode not in ("exact", "last", "index"):
            raise ValueError(mode)
        self.mode = mode
        self.domain = self.saved = self.record = None
        self.opening = 4 * WORD  # mode and three initially empty references

    def _discard(self, c, field):
        # Release the strong references, including the snapshot and any
        # retained two-word summaries. The table owns one ref per slot.
        c[field] += WORD + 1
        if self.saved is not None:
            c[field] += WORD + 1
            if self.mode == "index":
                for slot in self.saved:
                    c[field] += WORD + 2
                    if slot is not None:
                        c[field] += U.local_op(6) + U.local_op(2)
                c[field] += WORD
            else:
                c[field] += U.local_op(6) + U.local_op(2)
            c[field] += WORD + 1
            if self.record is not None:
                c[field] += WORD
            self.saved = self.record = None
            c[field] += 2 * WORD

    def close(self):
        c = Counter(init=self.opening)
        self.opening = 0
        self._discard(c, "close")
        self.domain = None
        c["close"] += 2 * WORD  # domain and stream
        return c

    def _open(self, domain, n, c):
        c["lookup"] += WORD + 1
        if self.domain is not None:
            if match(self.domain, domain, c, "equal"):
                return
            self._discard(c, "invalidate")
            c["invalidate"] += WORD
        self.domain = domain
        c["save"] += WORD
        c["lookup"] += WORD + 1
        if self.mode == "index":
            self.saved = [None] * (n + 1)
            c["allocate"] += 1 + (n + 1) * WORD + WORD

    def _restore(self, slot, c):
        # Re-read the stored fields. All dispatch customers still pay their
        # own full specialization, adapter, selection and installation.
        c["restore"] += U.local_op(6) + U.local_op(2) + 1
        if slot.path == "dispatch":
            gate = slot
        else:
            c["restore"] += 1
            gate = SharedWhole(slot.summary) if slot.path == "whole" else None
        c["restore"] += U.local_op(3) + 1
        return Route(slot.path, c, gate)

    def prepare(self, count, bits, shape):
        # Keep decide's early return, scan price and budget, even on a hit.
        depth, outer, single = shape
        assert depth >= 2 and outer >= 0
        c = Counter(init=self.opening, header=1 + 2 * WORD + 5)
        self.opening = 0
        n = len(bits)
        budget = count * MIN_WATCH
        scan = WORD + n * (WORD + 2) + 1 + 2 * U.local_op(2)
        if budget < scan:
            return Route("plain-small", c, None)

        # after_scan reads budget only in the comparison to scan+TABLE_WORK.
        domain = (depth, outer, single, n, budget >= scan + TABLE_WORK)
        c["key"] += U.local_op(3) + 2 + U.local_op(5)
        self._open(domain, n, c)
        c["lookup"] += 2 * WORD + 1
        slot = self.saved
        if self.mode == "exact":
            c["lookup"] += 1
            if slot is not None:
                c["equal"] += WORD + 2
                if self.record is bits or match(self.record, bits, c, "equal"):
                    return self._restore(slot, c)
                self._discard(c, "invalidate")

        # Every changed snapshot and every count-based lookup scans the
        # current record. Never substitute a previous record in execution.
        hits = sum(bits)
        summary = n, hits
        c["scan"] += scan
        c["lookup"] += 1
        if self.mode == "index":
            slot = self.saved[hits]
            c["lookup"] += WORD + 3  # range, address, load, present
            if slot is not None:
                return self._restore(slot, c)
        else:
            c["lookup"] += 1
            if self.mode == "last":
                c["lookup"] += 1
                if slot is not None:
                    c["equal"] += 2 * WORD + 2
                    if slot.summary[1] == hits:
                        return self._restore(slot, c)
                    self._discard(c, "invalidate")

        # Same quote, rejection and table on every miss, with no second scan.
        built = after_scan(shape, summary, budget, scan, Counter(),
                           base_only=False, builder=by_minimum)
        c["build"] += built.costs.total()
        c["save"] += WORD + 1
        if built.path == "dispatch":
            g = built.gate
            c["save"] += 4 * WORD
            slot = Saved(built.path, summary, g.possible, g.zero, g.one, g.two)
        else:
            slot = Saved(built.path, summary, None, None, None, None)
        c["save"] += U.local_op(6) + WORD + 1
        if self.mode == "index":
            self.saved[hits] = slot
            c["save"] += WORD + 1
        else:
            self.saved = slot
            c["save"] += WORD + 1
            if self.mode == "exact":
                # A tuple of bool can be held by reference. Never alias a list.
                c["save"] += WORD + 2
                if type(bits) is not tuple:
                    c["copy"] += snapshot(n)
                self.record = tuple(bits)
        built.costs = c
        return built
