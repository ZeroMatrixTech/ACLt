# SPDX-License-Identifier: Apache-2.0
"""Only for batch.quote's input-free, single-position, whole-root Size stub."""

from collections import Counter

from batch import Size, bill_literal, score_literal, singleton_prefix
from discovery import U, WORD
from preflight import Receipt

ORIGINAL = ("describe", "score", "test", "bill")


class Pricer:
    def account(self, c):
        # Pass the pricer into decide and after_scan, select the callback.
        # Charge this even on the small-batch path, except for skipped work.
        c["q_init"] += self.opening
        self.opening = 0
        c["q_pass"] += WORD + (WORD + 1 if c["record"] else 0)


class Scratch(Pricer):
    """Reuse just the private Size object and singleton group dictionary."""

    def __init__(self):
        self.item = Size(0)
        self.groups = {0: self.item}
        self.opening = U.local_op(3) + U.local_op(2) + 2 * WORD

    def __call__(self, ops, summary, c):
        self.item.sigma = ops
        n = 2 * ops + 1
        c["q_stub"] += 3 * WORD + 2 + 2 * U.local_op(3)
        result = score_literal(self.groups, n, summary, Receipt({}), c)
        return bill_literal(n, result, c)

    def close(self):
        self.groups = self.item = None
        return Counter(q_close=U.local_op(3) + U.local_op(2) + 3 * WORD)


class Capture(Receipt):
    """Observe the original search bill *at* the first selection, even on failure."""

    def __init__(self):
        super().__init__({})
        self.entry = None
        self.extra = WORD

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self.extra += 2  # which counter and branch
        if key == "select":
            self.extra += WORD + 1
            if self.entry is None:
                self.entry = self.total()
                self.extra += (WORD + 2) * len(self) + 1 + WORD


def current(ops, summary, fields, c):
    """Original _score order, with only the invariant fields supplied.

    A single literal position has one read per hit, no i, and one root
    activation. Never use these operands for the actual program search.
    """
    fill, per_read, rewrite, planning, fixed = fields
    hits = summary[1]
    c["q_read"] += 2 * U.local_op(4) + U.local_op(5) + WORD
    saved = hits * per_read
    delta = fill - saved
    adopt = delta + rewrite + planning
    c["q_entry"] += 4 + 2  # arithmetic, compare, branch
    if adopt < 0:
        c["q_return"] += 1 + WORD + 1
        return fixed + adopt

    return remaining(ops, hits, saved, rewrite, fixed, c)


def remaining(ops, hits, saved, rewrite, fixed, c):
    c["q_fallback"] += 2 * U.local_op(6) + 2
    # An entry failure still visits first use, then tests multiplicity
    # for loop. Do not select entry on a tie, or skip a failed quote.
    used = int(hits > 0)
    delta = (1 + hits) * WORD + used * (ops + 2 * WORD) - saved
    adopt = delta + rewrite + 2 * WORD
    c["q_first"] += 2 + 8 + 3 + 2
    if adopt < 0:
        # Original _score adds first-use dispatch, score and selection.
        c["q_return"] += 4 + WORD + 1
        return fixed + 1 + 8 + 3 + adopt
    c["q_loop"] += 2  # one position, so loop is ineligible
    c["q_return"] += WORD + 1
    return None


class Common(Pricer):
    """One immutable receipt fragment across sizes, independent of the record."""

    def __init__(self):
        self.parts = None
        self.opening = WORD

    def cold(self, ops, summary, c):
        # Execute exactly the first requested quote. No warm-up example.
        n = 2 * ops + 1
        c["describe"] += 2 * U.local_op(3) + 2 + U.local_op(3) + U.local_op(2)
        meter = Capture()
        result = score_literal({0: Size(ops)}, n, summary, meter, c)
        price = bill_literal(n, result, c)
        entry = result.plans[0]
        assert entry.region == "root" and entry.timing == "entry" and meter.entry is not None
        # The whole root stops the rewrite at one visit irrespective of
        # the size. No read count, choice, price, tree or summary survives.
        per_node = WORD + 1 + WORD + 1 + WORD
        fixed = WORD + WORD + 1 + WORD + singleton_prefix() + meter.entry
        self.parts = entry.rewrite, entry.planning, per_node, fixed
        c["q_capture"] += meter.extra + 2 * U.local_op(3) + 2 + 6 * WORD
        c["q_constants"] += 4 + 5 + 8 + 3 + 2  # guard, totals, prefix, local ops, call/return
        c["q_save"] += U.local_op(4) + WORD
        return price

    def fields(self, ops, c):
        rewrite, planning, per_node, fixed = self.parts
        c["q_expand"] += 2 * U.local_op(2) + WORD + U.local_op(4) + 6 + U.local_op(5)
        return (ops + WORD, ops - WORD, rewrite, planning,
                fixed + (2 * ops + 1) * per_node)

    def __call__(self, ops, summary, c):
        c["q_probe"] += WORD + 1
        if self.parts is None:
            return self.cold(ops, summary, c)
        return current(ops, summary, self.fields(ops, c), c)

    def close(self):
        c = Counter(q_close=2 * WORD + 1)
        if self.parts is not None:
            self.parts = None
            c["q_close"] += U.local_op(4) + WORD
        return c


class Columns(Common):
    """Also retain expanded operands by size. Grow only on a real quote."""

    def __init__(self):
        super().__init__()
        self.slots = []
        self.opening += 2 * WORD

    def cold(self, ops, summary, c):
        # The first request is the full tree. Prepare its row too, so that
        # walking the smaller candidates does not grow the array repeatedly.
        c["q_index"] += 2 * U.local_op(3) + 2
        price = super().cold(ops, summary, c)
        self.fields(ops, c)
        return price

    def fields(self, ops, c):
        slots = self.slots
        c["q_index"] += 2 * WORD + 2
        if ops >= len(slots):
            # Replace explicitly, charging read/write of retained references
            # and disposal of the old array. No assumed free list growth.
            size = ops + 1
            old = len(slots)
            new = [None] * size
            c["q_allocate"] += 1 + WORD + size * WORD + WORD
            for i, item in enumerate(slots):
                new[i] = item
                c["q_copy"] += 2 * WORD + 3
            self.slots = slots = new
            c["q_copy"] += 1 + U.local_op(old) + 2 * WORD
        row = slots[ops]
        c["q_index"] += WORD + 2
        if row is None:
            c["q_index"] += 2 * U.local_op(2)
            row = super().fields(ops, c)
            slots[ops] = row
            c["q_store"] += WORD + 1
        return row

    def close(self):
        c = super().close()
        c["q_close"] += 3 * WORD + 1
        for row in self.slots:
            c["q_close"] += WORD + 2
            if row is not None:
                c["q_close"] += U.local_op(5)
        self.slots = []
        return c


class Scalar(Common):
    """Use the same constants in place, without a temporary five-word row."""

    def __call__(self, ops, summary, c):
        c["q_probe"] += WORD + 1
        if self.parts is None:
            return self.cold(ops, summary, c)
        rewrite, planning, per_node, fixed = self.parts
        hits = summary[1]
        c["q_read"] += 2 * U.local_op(3) + WORD + U.local_op(4) + WORD
        saved = hits * (ops - WORD)
        delta = ops + WORD - saved
        adopt = delta + rewrite + planning
        c["q_entry"] += 6 + 2
        if adopt < 0:
            c["q_return"] += 5 + WORD + 1
            return fixed + (2 * ops + 1) * per_node + adopt
        c["q_expand"] += 4
        return remaining(ops, hits, saved, rewrite, fixed + (2 * ops + 1) * per_node, c)


PRICERS = {"stub": Scratch, "common": Common, "columns": Columns, "scalar": Scalar}
