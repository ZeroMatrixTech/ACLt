# SPDX-License-Identifier: Apache-2.0
"""Keep one installed entry. Batch-local data are discarded at every boundary."""

from collections import Counter
import sys
from time import process_time_ns
from types import MethodType

import _tail_source
from cutoff import specialize
from native import One
from prep_compare import charges, outcome
from prep_cpu import run
from prep_streams import holdout, streams
from preparation import Preparation, U, WORD, fresh, snapshot
from root_arms import attach
from static_branches import Stream, build
from static_cpu import execute

# These are all the fields added during run(), including the last source.
VOLATILE = ("outer", "single", "rng", "bits", "costs", "receipt")


class Installed:
    """Exclusive stream. The saved plan belongs to one fixed code version."""

    def __init__(self, bank=None):
        self.core = Preparation("last")
        self.bank = bank
        self.owner = self.g = self.alias = None
        self.opening = 5 * WORD

    def _release(self, c):
        c["release"] += WORD + 1
        if self.g is not None:
            del self.g.operation  # break the bound-method cycle
            self.owner = self.g = None
            c["release"] += 4 * WORD + U.local_op(8)
        c["release"] += WORD + 1
        if self.alias is not None:
            self.alias = None
            c["release"] += U.local_op(3) + WORD

    def begin(self, batch):
        _, count, shape, bits = batch
        c = Counter(init=self.opening, probe=WORD + 1)
        self.opening = 0
        # Alias only an actual tuple of bool and a fixed tuple of scalars.
        # Hold strong references. Never accept pointer equality for a list.
        if self.alias is not None:
            record, form, size = self.alias
            c["probe"] += 2 * WORD + 2
            if bits is record:
                c["probe"] += 2 * WORD + 2
                if shape is form:
                    c["probe"] += 2 * WORD + 2
                    if count == size:
                        c["probe"] += WORD + 1
                        return "dispatch", self.g, c
            self.alias = None
            c["release"] += U.local_op(3) + WORD

        route = self.core.prepare(count, bits, shape)
        c.update(route.costs)
        c["probe"] += WORD + 1
        if route.path != "dispatch":
            self._release(c)
            return route.path, route.gate, c
        # The immutable slot object itself changes on *every* replacement.
        c["probe"] += 2 * WORD + 2
        if self.owner is not self.core.saved:
            self._release(c)
            kind, _ = specialize(shape, route.gate)
            direct, _, tail = charges(shape, route)
            if self.bank is None:
                self.g = attach(One(route.gate), kind, _tail_source)
                c["install"] += tail
            else:
                self.g = Stream(route.gate)
                self.g.operation = MethodType(self.bank[shape[0], kind][0], self.g)
                c["install"] += direct
            self.owner = self.core.saved
            c["retain"] += 3 * WORD + 1
        c["probe"] += WORD + 1
        if type(bits) is tuple:
            c["probe"] += WORD + 1
            if type(shape) is tuple:
                self.alias = (bits, shape, count)
                c["retain"] += U.local_op(3) + WORD
        c["probe"] += WORD + 1
        return route.path, self.g, c

    def finish(self, c):
        # A nonempty dispatch has just returned normally.
        g = self.g
        del g.outer, g.single, g.rng, g.bits, g.costs, g.receipt
        c["clear"] += WORD + 1 + 6 * (2 * WORD)
        if self.bank is not None:
            del g.audit
            c["clear"] += 2 * WORD

    def close(self):
        c = self.core.close()
        self._release(c)
        c["close"] += 2 * WORD
        return c


def verify(j):
    print("stream batch starts install probe retain clear release other total")
    for suite in (streams, holdout):
        for label, inputs in suite(j):
            ready = Installed()
            for k, b in enumerate(inputs):
                before = fresh(b.count, b.bits, b.shape)
                path, g, costs = ready.begin(b)
                assert path == before.path
                starts = 0
                if path == "dispatch":
                    assert (path, (g.summary, g.possible, g.zero, g.one, g.two)) == outcome(before)
                    fields = set(vars(g))
                    assert fields.isdisjoint(VOLATILE)
                    for i in range(b.first, b.first + b.count):
                        result = g.run(i, b.bits, b.shape)
                        assert g.bits is b.bits
                        if not isinstance(result[1], dict):
                            root, builder, out = result
                            assert not builder.pending and root.occ == builder._next_occ - 1
                            starts += 1
                    ready.finish(costs)
                    assert set(vars(g)) == fields
                else:
                    # Identical non-table routes share prep_compare's replay.
                    assert (path, g and g.summary) == outcome(before)
                    assert ready.g is ready.owner is ready.alias is None
                if k == 0 and label.startswith("fixed"):
                    costs["copy"] += snapshot(len(b.bits))
                if k + 1 == len(inputs):
                    costs.update(ready.close())
                    if label.startswith("fixed"):
                        costs["close"] += WORD
                fees = [costs[f] for f in ("install", "probe", "retain", "clear", "release")]
                print(label, k, starts, *fees, costs.total()-sum(fees), costs.total(), flush=True)


def timed(inputs, bank, fixed):
    held = Installed(bank)
    record = tuple(inputs[0].bits) if fixed else None
    outputs = []
    for b in inputs:
        if fixed:
            b = b._replace(bits=record)
        path, g, costs = held.begin(b)
        if path != "dispatch":
            assert g is None
            outputs.extend(execute(None, "recursive", range(b.first, b.first+b.count),
                                   b.shape, b.bits))
            continue
        for i in range(b.first, b.first+b.count):
            r = g.run(i, b.bits, b.shape)
            outputs.append(r[1]["acc"] if isinstance(r[1], dict) else sum(r[2][0]))
        held.finish(costs)
    held.close()
    return outputs


def profile(j):
    t = process_time_ns()
    bank = build()
    print("static", process_time_ns()-t)
    cases = dict(streams(j))
    cases.update(holdout(j))
    arms = ["recursive", "fresh", "held", "static_held"]
    for label in ("alt256", "last_bit", "fixed_new128", "fixed_new256", "fixed_new512"):
        inputs = cases[label][:8]
        fixed = label.startswith("fixed")
        if fixed:
            bits = list(inputs[0].bits)
            assert all(b.bits is inputs[0].bits for b in inputs)
            inputs = [b._replace(bits=bits) for b in inputs]
        expected = None
        for k in range(len(arms)):
            times = {}
            for arm in arms[k:] + arms[:k]:
                t = process_time_ns()
                if arm in ("held", "static_held"):
                    values = timed(inputs, bank if arm == "static_held" else None, fixed)
                else:
                    values = run(inputs, arm, bank, _tail_source)
                times[arm] = process_time_ns() - t
                if expected is None:
                    expected = values
                assert values == expected
                del values
            print(label, len(inputs), sum(b.count for b in inputs), 1,
                  *(f"{a}={v}" for a, v in times.items()), flush=True)


if __name__ == "__main__":
    if (not __debug__ or len(sys.argv) < 2 or sys.argv[1] not in ("single", "tall")
            or sys.argv[2:] not in ([], ["--cpu"])):
        sys.exit("python3 -B prep_held.py single|tall [--cpu]")
    (profile if sys.argv[2:] else verify)(1 if sys.argv[1] == "single" else 3)
