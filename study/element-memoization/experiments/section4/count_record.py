# SPDX-License-Identifier: Apache-2.0
"""Single-owner record production. No change to quoting, budgets or execution."""

from collections import Counter
import random

from count_inputs import Batch, Runs, pattern
from discovery import U, WORD


class Producer:
    """One private source per stream. Never adopt a caller's mutable list."""

    def __init__(self, *, reread=False):
        self.__base = self.__total = None
        self.reread = reread
        self.opening = 3 * WORD  # producer handle, extra total, method

    def make(self, job):
        first, count, shape, source = job
        c = Counter(r_open=self.opening, r_make=U.local_op(2))  # producer and job
        self.opening = 0
        if source is None:
            if self.__base is None:
                unit, times = pattern()
                self.__base = unit * times
                c["r_source"] += WORD + 1 + WORD  # method, branch, store total
                if self.reread:
                    self.__total = sum(self.__base)
                    c["r_seed"] += 2 * WORD + len(self.__base) * (WORD + 2) + 1
                else:
                    self.__total = sum(unit) * times
                    c["r_seed"] += WORD + len(unit) * (WORD + 2) + 1 + WORD + 1
            bits = list(self.__base)
            hits = self.__total
            c["r_copy"] += WORD
        elif isinstance(source, Runs):
            positive = [True]*source.yes
            hits = len(positive)
            bits = positive + [False]*source.no
            random.Random(source.seed).shuffle(bits)
            c["r_runs"] += 3 * WORD  # length read, retain and reload across shuffle
        else:
            rng = random.Random(source.seed)
            bits = []
            hits = 0
            c["r_init"] += WORD
            for _ in range(source.rounds):
                bit = bool(rng.getrandbits(1))
                bits.append(bit)
                hits += bit
            c["r_add"] += len(bits)  # one live scalar addition per emission
        return _Record(Batch(first, count, shape, bits), hits, c)

    def close(self):
        self.__base = self.__total = None
        c = Counter(r_open=self.opening, r_close=3 * WORD)
        self.opening = 0
        return c


class _Record:
    """Private until handed off once. Exposure invalidates even without a write."""

    def __init__(self, batch, hits, c):
        self.__batch = batch
        self.__hits = hits
        self.costs = c
        c["r_save"] += 2 * U.local_op(2) + WORD  # inputs, two fields, return owner

    def expose(self):
        if self.__batch is None:
            raise ValueError("record already used")
        self.__hits = None
        self.costs["r_invalid"] += 2 * WORD + 1 + WORD + 2 * WORD + WORD
        return self.__batch.bits

    def _summary(self, bits, c, scan):
        # Called synchronously by decide, only after the old budget check.
        if self.__batch is None or self.__batch.bits is not bits:
            raise ValueError("different or expired record")
        c["r_check"] += 1 + U.local_op(3) + 2 * WORD + 1 + 2
        hits = self.__hits
        c["r_load"] += WORD + 1
        if hits is None:
            c["record"] += scan
            return len(bits), sum(bits)
        c["record"] += WORD + 2 * U.local_op(2)  # length, pair and delivery
        return len(bits), hits

    def begin(self, state, pricer):
        b = self.__batch
        if b is None:
            raise ValueError("record already used")
        # Pass owner through Inline and decide. The batch is common to both.
        self.costs["r_pass"] += U.local_op(3) + WORD + 1 + 2 * WORD + U.local_op(4)
        try:
            path, gate, c = state.begin(b, pricer=pricer, _record=self)
        finally:
            self.__batch = self.__hits = None
            self.costs["r_clear"] += U.local_op(2) + WORD
        c.update(self.costs)
        return b, path, gate, c
