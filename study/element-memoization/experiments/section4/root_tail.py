# SPDX-License-Identifier: Apache-2.0
"""Independent generation pass: give tail calls to both Plain and reuse."""

from collections import Counter
from pathlib import Path
import sys

import _count_fused
import _count_tail
import _tail_source
from batch import paired
from root_compare import (Audit, Both, One, attach, by_minimum, cases, control, decide,
                          pattern, specialize)

LABELS = "single tall single_full grid short fresh holdout new new_single new_tall blind_single blind_tall extra next reserve".split()


def replay(audit, first, shape, bits, count):
    plan = decide(count, bits, shape, base_only=False, builder=by_minimum)
    c = Counter()
    if plan.path == "whole":
        # No tail calls, but still measure this route independently of root_compare.
        rows = {"plain": Counter(), "whole": Counter()}
        for i in range(first, first + count):
            paired(i, bits, shape, None, {"whole": plan.gate}, rows)
        c.update(starts=rows["whole"]["starts"], other=rows["whole"]["fee"])
    elif plan.path == "dispatch":
        gate = plan.gate
        kind, _ = specialize(shape, gate)
        raw = attach(control(One, gate), None, _tail_source)
        fused, tail, selected = (attach(control(One, gate), kind, mod)
                                 for mod in (_count_fused, _count_tail, _tail_source))
        for i in range(first, first + count):
            answer = fused.run(i, bits, shape)
            assert not raw.run(i, bits, shape)
            assert answer == tail.run(i, bits, shape) == selected.run(i, bits, shape)
            assert fused.receipt == tail.receipt == selected.receipt == raw.receipt
            assert fused.costs == tail.costs == selected.costs
            c["starts"] += answer
            c["other"] += selected.costs.total()
            t = selected.receipt[0][0]
            if not isinstance(t, tuple):
                continue
            assert fused._trace == tail._trace
            a, b = pattern(t[1]), pattern(t[2])
            _, fee, _, wide, delta, calls = audit.prices(kind is Both, a, b)
            ops = calls - 1
            c["shared"] += fee
            c["near_fused"] += wide
            c["replace"] += delta
            c["tail_calls"] += ops
            c["adjust"] += audit.tail_change(ops)
            c["count" + str(ops)] += 1
    print("first", first, "count", count, "hits", sum(bits),
          *(f"{k}={c[k]}" for k in ("starts", "other", "shared", "near_fused", "replace",
            "count0", "count1", "count2", "tail_calls", "adjust")), flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    audit = Audit(Path(_tail_source.__file__).parent)
    for label in sys.argv[1:] or LABELS:
        print("batch", label)
        for args in cases(label):
            replay(audit, *args)
