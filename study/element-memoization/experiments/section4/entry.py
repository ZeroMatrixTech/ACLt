# SPDX-License-Identifier: Apache-2.0
"""Single-tree generation with early budgeting and two checked action entries."""

from collections import Counter
import random

import _tail_source
from action_table import INSTALL, actions
from batch import MIN_WATCH, TABLE_WORK, SharedWhole, full_fee
from binding import ADAPTER
from count_inputs import Batch, Runs, pattern
from discovery import U, WORD
from handoff import Fused
from joint_pricing import Walk
from native import Both, Single
from native_compare import BIND, BIND_PAIR, CONFIG, EDGE
from quote_structure import remaining
from root_arms import attach
from root_compare import EXITS
from targets import Minimum


class Early(Fused):
    """Use only the original emitter's lengths. Keep Walk and the old action slot."""

    mode = 0
    keep_binding = False

    def __init__(self):
        Walk.__init__(self)
        self.__base = self.__motif = self.__total = None
        self.slot = self.summary = None
        self.opening += 6 * WORD  # stream, three producer fields and two action fields

    def begin(self, job, *, expose=None):
        first, count, shape, source = job
        depth, outer, single = shape
        if not single or depth < 2 or outer < 0:
            raise ValueError("expected a single tree, depth >= 2 and outer >= 0")
        if self.summary is not None:
            raise ValueError("finish the active batch first")
        c = Counter(init=self.opening, r_make=U.local_op(2), form=U.local_op(3) + 5,
                    active=WORD + 1, r_edit=WORD + 1, r_return=U.local_op(4) + 1)
        self.opening = 0

        # The two bulk forms already have a list. For individual draws the
        # original range also supplies the exact length, including zero.
        draws = None
        c["r_branch"] += 1
        if source is None:
            if self.__base is None:
                unit, times = pattern()
                self.__base = unit * times
                self.__motif = unit, times
                c["r_motif"] += U.local_op(2) + WORD
            bits = list(self.__base)
        elif isinstance(source, Runs):
            positive = [True]*source.yes
            bits = positive + [False]*source.no
            random.Random(source.seed).shuffle(bits)
            c["r_hold"] += WORD  # retain the positive part until the decision
        else:
            rng = random.Random(source.seed)
            draws = range(source.rounds)
            bits = []

        # An editor may resize the list in either direction. Never decide
        # from a provisional length or count in that case.
        if expose is not None:
            c["r_branch"] += 1
            if draws is not None:
                for _ in draws:
                    bits.append(bool(rng.getrandbits(1)))
                draws = None
                c["r_branch"] += 1
            expose(bits)
            c["r_edit"] += U.local_op(2) + 2 + WORD
        length = len(bits) if draws is None else len(draws)
        c["r_branch"] += 1
        c["route"] += 1
        c["lengths"] += 2 * WORD
        c["budget"] += 1 + 3 + 1
        budget = count * MIN_WATCH
        scan = WORD + length * (WORD + 2) + 1 + 2 * U.local_op(2)
        if budget < scan:
            c["r_branch"] += 1
            if draws is not None:
                for _ in draws:
                    bits.append(bool(rng.getrandbits(1)))
            return Batch(first, count, shape, bits), "plain-small", None, c

        c["r_branch"] += 1
        if expose is not None:
            hits = sum(bits)
            c["record"] += scan  # retain the full old opaque-record charge
        else:
            c["r_branch"] += 1
            if draws is not None:
                hits = 0
                c["r_init"] += WORD
                for _ in draws:
                    bit = bool(rng.getrandbits(1))
                    bits.append(bit)
                    hits += bit
                c["r_add"] += length
            else:
                c["r_branch"] += 1
                if source is None:
                    hits = self.__total
                    c["r_copy"] += WORD + 1
                    if hits is None:
                        unit, times = self.__motif
                        hits = self.__total = sum(unit) * times
                        self.__motif = None
                        c["r_motif"] += 2 * WORD + 2 * U.local_op(2) + WORD
                        c["r_seed"] += WORD + len(unit) * (WORD + 2) + 1 + WORD + 1
                else:
                    hits = len(positive)
                    c["r_runs"] += 2 * WORD  # reload positive, read its length
            c["record"] += U.local_op(2)
        summary = length, hits
        b = Batch(first, count, shape, bits)
        leaves = 1 << depth
        ops = leaves - 1
        c["shape"] += 2
        mode = self.mode
        c["mode"] += WORD + 2
        if mode == 0:
            plan = self.search(ops, leaves, depth, outer, summary, budget, scan, self, c)
            c["unpack"] += U.local_op(3)
            return b, plan.path, plan.gate, c

        # In-place specialization of Walk.search. Same real cold request,
        # fallback and ordered prices, with hits and shape still in scope.
        observe = self.observe
        parts = self.parts
        c["q_trace"] += WORD + 1
        c["q_probe"] += WORD + 1
        cold = parts is None
        if cold:
            price = self.cold(ops, summary, c)
            parts = self.parts
            c["q_cold"] += 2 * U.local_op(3) + WORD
        rewrite, planning, per_node, fixed = parts
        entry = WORD + rewrite + planning
        base = fixed + per_node
        stride = 2 * per_node
        c["q_load"] += U.local_op(4)
        c["q_common"] += 4 + 1
        if not cold:
            saved = hits * (ops - WORD)
            adopt = ops + entry - saved
            guard = base + ops * stride
            c["q_full"] += 6 + 2
            if adopt < 0:
                price = guard + adopt
                c["q_full"] += 1
            else:
                price = remaining(ops, hits, saved, rewrite, guard, c)
        if observe is not None:
            observe(ops, summary, price)
        c["compare"] += 1
        if price is None:
            return b, "plain-entry", None, c
        c["compare"] += 3
        if price + full_fee(leaves) >= 0:
            return b, "plain-price", None, c
        c["fixed"] += WORD + 2
        if budget < scan + TABLE_WORK:
            return b, "whole", SharedWhole(summary), c

        adopt = WORD + entry
        guard = base + WORD * stride
        c["q_start"] += 3
        for size in range(WORD + 1, ops + 1):
            c["next"] += 3
            if size == ops:
                candidate = price
            else:
                adopt = adopt + 1 - hits
                guard += stride
                c["q_advance"] += 3
                c["q_entry"] += 2
                if adopt < 0:
                    candidate = guard + adopt
                    c["q_entry"] += 1
                else:
                    saved = hits * (size - WORD)
                    c["q_recover"] += 2
                    candidate = remaining(size, hits, saved, rewrite, guard, c)
                c["q_trace"] += 1
                if observe is not None:
                    observe(size, summary, candidate)
            c["select"] += 2
            if candidate is not None and candidate < 0:
                break
        else:
            raise AssertionError("paid witness missing from scan")
        c["chosen"] += 1
        if observe is not None:
            observe(None, summary, size)

        # The first eligible size is known. No pre-quote lookup, no
        # decision based on an old price or on the next program's draws.
        slot = self.slot
        c["lookup"] += WORD + 1
        c["mode"] += 2
        if mode != 2:
            if slot is not None:
                left, right, low, high = slot
                c["lookup"] += U.local_op(4)
                c["equal"] += 2
                if left == depth:
                    c["equal"] += 2
                    if right == outer:
                        c["equal"] += 2
                        if low < size:
                            c["equal"] += 2
                            if size <= high:
                                self.summary = summary
                                c["refresh"] += 2 * WORD
                                return b, "dispatch", self, c
                # Unpack once for both comparison and assignment. Keeping this
                # in the stale arm avoids retesting slot on the cold path.
                # Only a stale slot reaches the experimental policy switch.
                # Preserve the archived Span/Hybrid bills. retain_compare also
                # reports their shared-runner cost including this switch.
                sub = (leaves >> 1) - 1
                tail = (1 << outer) - 1
                c["limits"] += 4
                (possible, zero, one, two), low, high = mode(size, sub, tail, c, True)
                if self.keep_binding:
                    c["policy"] += WORD + 1
                    # direct checks top and returns one in {0, 1}. These
                    # values select Single and Both respectively. Reuse
                    # the old live operand, never a previous quote.
                    c["kind_check"] += WORD + 2
                    if self.one == one:
                        self.summary, self.possible = summary, possible
                        self.zero, self.one, self.two = zero, one, two
                        self.slot = depth, outer, low, high
                        c["rewrite_actions"] += 5 * (2 * WORD)
                        c["replace_range"] += U.local_op(4) + 2 * WORD + U.local_op(4)
                        return b, "dispatch", self, c
                self._drop(c, "invalidate")
            else:
                sub = (leaves >> 1) - 1
                tail = (1 << outer) - 1
                c["limits"] += 4
                (possible, zero, one, two), low, high = mode(size, sub, tail, c, True)
            Minimum.__init__(self, summary, possible)
            self.zero, self.one, self.two = zero, one, two
            c["deliver"] += INSTALL
            self.slot = depth, outer, low, high
            c["save"] += U.local_op(4) + WORD
            kind = Both if one else Single
        else:
            # Emit the four original minimum values directly. Preserve
            # even the actions not used by the single-tree native exit.
            possible, zero, one, two = emit(size, leaves, ops, outer, c)
            kind = Both if one else Single
            if slot is None:
                Minimum.__init__(self, summary, possible)
                self.zero, self.one, self.two = zero, one, two
                c["deliver"] += INSTALL
            else:
                self.summary, self.possible = summary, possible
                self.zero, self.one, self.two = zero, one, two
                c["refresh"] += 5 * (2 * WORD)
                c["equal"] += 2
                if slot is kind:
                    c["equal"] += 1  # kind selection is inside install on a rebind
                    return b, "dispatch", self, c
                del self.operation, self._native
                c["invalidate"] += 2 * (2 * WORD)
            self.slot = kind
            c["save"] += WORD
        assert self.zero > 0 and self.two == 0
        attach(self, kind, _tail_source)
        c["install"] += (EDGE - ADAPTER + WORD + 1 + 2 * WORD + BIND_PAIR
                         + (0 if kind is Both else 2 * WORD) + BIND + CONFIG + EXITS)
        return b, "dispatch", self, c

    def close(self):
        if self.summary is not None:
            raise ValueError("finish the active batch first")
        c = Walk.close(self)
        c["init"] += self.opening
        self.opening = 0
        c["close"] += 2 * (WORD + 1) + 4 * WORD
        if self.slot is not None:
            self._drop(c, "close")
        c["close"] += WORD + 1
        if self.__motif is not None:
            c["close"] += U.local_op(2)
        self.__motif = self.__base = self.__total = None
        return c


class Span(Early):
    """Compare depth, outer and the interval in place before the first draw."""

    # The already loaded selector names the builder. Only a miss calls it.
    mode = staticmethod(actions)


class Emit(Early):
    """Emit fresh actions; retain only the binding under identical native kind."""

    mode = 2

    def _drop(self, c, field):
        del self.operation, self._native, self.raw, self.possible
        del self.zero, self.one, self.two
        self.slot = None
        c[field] += U.local_op(2) + 2 + 8 * (2 * WORD)


def emit(size, leaves, ops, outer, c):
    """Direct comparisons for first(1), first(1+sub), first(top), in order."""
    c["emit"] += U.local_op(4) + 2 + 2 * U.local_op(4)
    tail = (1 << outer) - 1
    possible = 2 + tail >= size
    c["emit"] += 2 + 3
    c["emit"] += 2
    if 1 >= size:
        zero = 0
    else:
        c["emit"] += 2
        if 3 >= size:
            zero = 1
        else:
            c["emit"] += 3
            zero = 2 if 4 + tail >= size else 3
    half = leaves >> 1
    c["emit"] += 1 + 2
    if half >= size:
        one = 0
    else:
        twice = 2 * half
        c["emit"] += 2 + 2
        if twice + 1 >= size:
            one = 1
        else:
            c["emit"] += 2 + 2
            one = 2 if twice + 2 + tail >= size else 3
    c["emit"] += 2
    if ops < size:
        raise ValueError("outside full-tree range")
    return possible, zero, one, 0
