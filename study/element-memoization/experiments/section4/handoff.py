# SPDX-License-Identifier: Apache-2.0
"""Exclusive single-tree streams. Count, quote and enter before returning bits."""

from collections import Counter
import random

import _tail_source
from action_bound import Inline
from action_table import INSTALL, actions
from batch import MIN_WATCH, Route
from binding import ADAPTER
from check import SEED
from count_inputs import Batch, Runs, pattern
from discovery import U, WORD
from joint_pricing import Walk
from native import Both, One, Single
from native_compare import BIND, BIND_PAIR, CONFIG, EDGE
from root_arms import attach
from root_compare import EXITS
from targets import Minimum


class Direct(Walk):
    """Inline the producer and preflight. Keep Inline as a separate action owner."""

    embedded = False

    def __init__(self):
        Walk.__init__(self)
        self.__base = self.__total = None
        self.opening += 3 * WORD  # stream, private motif and its count
        if self.embedded:
            self.slot = self.summary = None
            self.opening += 2 * WORD
        else:
            self.actions = Inline()
            self.opening += WORD
        self.opening += WORD + 1

    def begin(self, job, *, expose=None):
        # This is a synchronous, non-reentrant internal producer. No entry
        # accepts (arbitrary bits, purported count). Do not defer the search.
        first, count, shape, source = job
        depth, outer, single = shape
        if not single or depth < 2 or outer < 0:
            raise ValueError("expected a single tree, depth >= 2 and outer >= 0")
        embedded = self.embedded
        if embedded and self.summary is not None:
            raise ValueError("finish the active batch first")
        c = Counter(init=self.opening, r_make=U.local_op(2), form=WORD + 1 + 4,
                    mode=WORD + 1 + (WORD + 1 if embedded else 0))
        self.opening = 0

        # Match Producer.make's three emission orders exactly. All writes to
        # the list are local until the optional external edit or final return.
        if source is None:
            if self.__base is None:
                unit, times = pattern()
                self.__base = unit * times
                self.__total = sum(unit) * times
                c["r_source"] += WORD  # save total, no reread-mode switch
                c["r_seed"] += WORD + len(unit) * (WORD + 2) + 1 + WORD + 1
            bits = list(self.__base)
            hits = self.__total
            c["r_copy"] += WORD
        elif isinstance(source, Runs):
            positive = [True]*source.yes
            hits = len(positive)
            bits = positive + [False]*source.no
            random.Random(source.seed).shuffle(bits)
            c["r_runs"] += 3 * WORD
        else:
            rng = random.Random(source.seed)
            bits = []
            hits = 0
            c["r_init"] += WORD
            for _ in range(source.rounds):
                bit = bool(rng.getrandbits(1))
                bits.append(bit)
                hits += bit
            c["r_add"] += len(bits)

        c["r_edit"] += WORD + 1  # optional callback, even when absent
        if expose is not None:
            hits = None
            expose(bits)
            c["r_invalid"] += WORD + U.local_op(2) + 2 + WORD
        b = Batch(first, count, shape, bits)
        c["r_return"] += U.local_op(4) + 1
        c["route"] += 1
        c["lengths"] += 2 * WORD
        c["budget"] += 1 + 3 + 1
        budget = count * MIN_WATCH
        scan = WORD + len(bits) * (WORD + 2) + 1 + 2 * U.local_op(2)
        if budget < scan:
            return b, "plain-small", None, c
        c["r_valid"] += 1
        if hits is None:
            summary = len(bits), sum(bits)
            c["record"] += scan
        else:
            summary = len(bits), hits
            c["record"] += WORD + U.local_op(2)
        # depth and outer already live from the single-tree check. Retain
        # the full original shape bill; no credit for faster scalar access.
        c["shape"] += 2 * WORD + 2 + 2
        leaves = 1 << depth
        ops = leaves - 1
        c["mode"] += 1
        if embedded:
            plan = self.search(ops, leaves, depth, outer, summary, budget, scan, self, c)
        else:
            builder = self.actions
            builder.shape = shape
            c["handover"] += 3 * WORD
            try:
                plan = self.search(ops, leaves, depth, outer, summary, budget, scan, builder, c)
            finally:
                builder.shape = None
            c["init"] += builder.opening
            builder.opening = 0
        c["unpack"] += U.local_op(3)
        return b, plan.path, plan.gate, c

    def finish(self, c):
        c["via"] += WORD + U.local_op(2) + 2
        self.actions.finish(c)

    def close(self):
        embedded = self.embedded
        if embedded and self.summary is not None:
            raise ValueError("finish the active batch first")
        c = Walk.close(self)
        self.__base = self.__total = None
        c["init"] += self.opening
        self.opening = 0
        c["close"] += 3 * WORD + WORD + 1
        c["close"] += 1
        if embedded:
            c["close"] += 2 * WORD + 2
            if self.slot is not None:
                self._drop(c, "close")
            c["close"] += 2 * WORD
        else:
            c["close"] += 2 * WORD + 2
            c.update(self.actions.close())
        return c


class Fused(Direct, One):
    """The record producer, Walk receiver and action target are the same stream."""

    embedded = True

    def _drop(self, c, field):
        # Break the bound-method cycle. Explicit clears, not a bulk discount.
        del self.operation, self._native, self.raw, self.possible
        del self.zero, self.one, self.two
        self.slot = None
        c[field] += U.local_op(2) + 2 + 8 * (2 * WORD) + U.local_op(4)

    def __call__(self, floor, sub, tail, summary, c):
        # Only Walk calls this after its full quote and ordered search.
        c["lookup"] += WORD + 1
        slot = self.slot
        if slot is not None:
            c["lookup"] += U.local_op(4)
            left, right, low, high = slot
            c["equal"] += 2
            if left == sub:
                c["equal"] += 2
                if right == tail:
                    c["equal"] += 2
                    if low < floor:
                        c["equal"] += 2
                        if floor <= high:
                            self.summary = summary
                            c["refresh"] += 2 * WORD
                            c["restore"] += U.local_op(3) + 1
                            return Route("dispatch", c, self)
            self._drop(c, "invalidate")

        values, low, high = actions(floor, sub, tail, c, True)
        Minimum.__init__(self, summary, values[0])
        self.zero, self.one, self.two = values[1], values[2], values[3]
        c["deliver"] += INSTALL
        assert self.zero > 0 and self.two == 0
        kind = Both if self.one else Single
        attach(self, kind, _tail_source)
        # Same native installation, without copying Minimum into a separate
        # One or repeating the form check. Keep all other binding charges.
        c["install"] += (EDGE - ADAPTER + WORD + 1 + 2 * WORD + BIND_PAIR
                         + (0 if kind is Both else 2 * WORD) + BIND + CONFIG + EXITS)
        self.slot = sub, tail, low, high
        c["save"] += U.local_op(4) + WORD + U.local_op(3) + 1
        return Route("dispatch", c, self)

    def form(self):
        return 0  # enforced at begin, so the suffix arm is unreachable

    def run(self, number, bits, shape):
        # Single.run without the two unused fields. No per-program credit.
        self.rng = random.Random(SEED + number)
        self.bits = bits
        self.costs = Counter(dispatch=1)
        if self.rng.randrange(4) == 0:
            return self.skip((self.raw.leaf(self.rng), 0, None))
        return self.operation(shape[0])

    def finish(self, c):
        del self.rng, self.bits, self.costs, self.receipt
        self.summary = None
        c["clear"] += 5 * (2 * WORD)
