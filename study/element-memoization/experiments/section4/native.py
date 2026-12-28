# SPDX-License-Identifier: Apache-2.0
"""Native T generation. Build the private CPython modules before running."""

from types import MethodType

from cutoff import Both, Edge, Single
from paired_branches import Mixed


class One(Single):
    def run(self, number, bits, shape):
        # The root draw already branches in the original generator.
        result = super().run(number, bits, shape)
        del self.costs["root"]
        return result


class Ordinary(One):
    """No gate or summary. For timing a native single-form Plain."""
    def __init__(self):
        pass


def skip(g, op, left, right):
    return g.unobserved((op, left, right), g.form())


def start(g, op, left, right):
    return g.start_here(((op, left, right), 0, None))


def bind(g, kind, module, mode):
    if mode == "plain":
        fn, accept = module.raw, skip
    elif kind is Both:
        fn, accept = (module.late if mode == "late" else module.both), start
    else:
        fn, accept = module.single, kind.clean_pair
    g._native = (("x", "i", -1, 0, 1, 2), ("add", "mul"), (skip, accept))
    g.operation = MethodType(fn, g)
    return g


def factory(kind):
    return Mixed if kind is Edge else One
