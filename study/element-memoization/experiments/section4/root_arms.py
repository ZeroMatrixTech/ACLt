# SPDX-License-Identifier: Apache-2.0
"""Single-form wrappers for a T whose root has two explicit child draws."""

import random
from types import MethodType

from check import SEED, Source
from cutoff import Both, Single
from native import Ordinary, bind, skip, start


def left(g, op, a, b):
    source = (op, a, b), 0, None
    return g.skip(source) if g.tiny(a) else g.start_here(source)


def right(g, op, a, b):
    source = (op, a, b), 0, None
    return g.skip(source) if g.tiny(b) else g.start_here(source)


def attach(g, kind, module):
    if kind is None:
        fn = module.raw
    elif kind is Both:
        fn = module.both
    else:
        assert kind is Single
        fn = module.single
    g._native = (("x", "i", -1, 0, 1, 2), ("add", "mul"), (skip, start, left, right))
    g.operation = MethodType(fn, g)
    return g


class Raw(Ordinary):
    """Single-form timing control without the observer's Python counters."""
    def __init__(self, module, split):
        self.raw = Source()
        if split:
            attach(self, None, module)
        else:
            bind(self, None, module, "plain")

    def run(self, number, bits, shape):
        depth, self.outer, self.single = shape
        self.rng = random.Random(SEED + number)
        self.bits = bits
        if self.rng.randrange(4) == 0:
            return self.skip((self.raw.leaf(self.rng), 0, None))
        return self.operation(depth)
