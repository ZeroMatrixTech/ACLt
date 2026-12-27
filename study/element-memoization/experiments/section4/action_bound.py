# SPDX-License-Identifier: Apache-2.0
"""Retain the installed generator across a verified range of action thresholds."""

from collections import Counter
from types import MethodType

import _tail_source
from action_table import Actions, INSTALL, Minimum, U, WORD, actions
from batch import Route, decide
from cutoff import specialize
from native import One
from prep_compare import charges
from prep_held import Installed
from root_arms import attach
from static_branches import Stream


class Bound(Installed):
    """Reuse Installed's cleanup only. No record-identity fast path."""

    def __init__(self, bank=None):
        self.core = Actions("span")
        self.bank = bank
        self.owner = self.g = self.alias = None
        self.opening = 5 * WORD

    def begin(self, batch):
        _, count, shape, bits = batch
        plan = self.core.prepare(count, bits, shape)
        c = plan.costs
        c["init"] += self.opening
        self.opening = 0
        c["probe"] += WORD + 1
        if plan.path != "dispatch":
            self._release(c)
            return plan.path, plan.gate, c
        # The slot is an immutable tuple kept alive by owner. Its identity
        # changes on every miss, even if some action values happen to agree.
        c["probe"] += 2 * WORD + 2
        if self.owner is self.core.slot:
            self.g.summary = plan.gate.summary
            c["refresh"] += 3 * WORD
        else:
            self._release(c)
            kind, _ = specialize(shape, plan.gate)
            direct, _, tail = charges(shape, plan)
            if self.bank is None:
                self.g = attach(One(plan.gate), kind, _tail_source)
                c["install"] += tail
            else:
                self.g = Stream(plan.gate)
                self.g.operation = MethodType(self.bank[shape[0], kind][0], self.g)
                c["install"] += direct
            self.owner = self.core.slot
            c["retain"] += 3 * WORD + 1
        c["probe"] += WORD + 1
        return plan.path, self.g, c

    def finish(self, c):
        super().finish(c)
        self.g.summary = None
        c["clear"] += 2 * WORD


class Inline:
    """One range and its generator in a single slot. Only decide calls it."""

    def __init__(self, bank=None):
        self.slot = self.shape = None
        self.bank = bank
        self.opening = 3 * WORD

    def begin(self, batch, *, pricer=None, _record=None):
        _, count, shape, bits = batch
        if not shape[2]:
            raise ValueError("the single-tree builder is required")
        self.shape = shape
        plan = decide(count, bits, shape, base_only=False, builder=self, pricer=pricer,
                      _record=_record)
        self.shape = None
        plan.costs["init"] += self.opening
        self.opening = 0
        plan.costs["form"] += WORD + 1
        plan.costs["handover"] += 2 * WORD  # pass and clear current shape
        return plan.path, plan.gate, plan.costs

    def _release(self, g, c, field):
        del g.operation
        self.slot = None
        c[field] += 4 * WORD + U.local_op(8) + U.local_op(5)

    def __call__(self, floor, sub, tail, summary, c):
        c["lookup"] += WORD + 1
        if self.slot is not None:
            c["lookup"] += U.local_op(5)
            left, right, low, high, g = self.slot
            c["equal"] += 2
            if left == sub:
                c["equal"] += 2
                if right == tail:
                    c["equal"] += 2
                    if low < floor:
                        c["equal"] += 2
                        if floor <= high:
                            # No intermediate Minimum and no second owner test.
                            g.summary = summary
                            c["refresh"] += 2 * WORD
                            c["restore"] += U.local_op(3) + 1
                            return Route("dispatch", c, g)
            self._release(g, c, "invalidate")

        values, low, high = actions(floor, sub, tail, c, True)
        base = Minimum(summary, values[0])
        base.zero, base.one, base.two = values[1], values[2], values[3]
        c["deliver"] += INSTALL
        shape = self.shape
        kind, _ = specialize(shape, base)
        static, _, native = charges(shape, Route("dispatch", c, base))
        c["probe"] += 2 * WORD + 1
        if self.bank is None:
            g = attach(One(base), kind, _tail_source)
            c["install"] += native
        else:
            g = Stream(base)
            g.operation = MethodType(self.bank[shape[0], kind][0], g)
            c["install"] += static
        self.slot = sub, tail, low, high, g
        c["save"] += U.local_op(5) + WORD + U.local_op(3) + 1
        return Route("dispatch", c, g)

    def finish(self, c):
        g = self.slot[4]
        del g.outer, g.single, g.rng, g.bits, g.costs, g.receipt
        g.summary = None
        c["clear"] += 2 * WORD + 1 + 6 * (2 * WORD) + 2 * WORD
        if self.bank is not None:
            del g.audit
            c["clear"] += 2 * WORD

    def close(self):
        c = Counter(init=self.opening, close=WORD + 1 + 3 * WORD)
        self.opening = 0
        if self.slot is not None:
            c["close"] += WORD
            self._release(self.slot[4], c, "close")
        return c
