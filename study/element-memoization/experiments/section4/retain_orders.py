# SPDX-License-Identifier: Apache-2.0
"""Exercise fixed additional permutations of the same 101 distinct counts."""

from collections import Counter
import random
import sys

from action_compare import HERE, read_blocks
from count_inputs import SEED
from retain_compare import CONTROLS, paired
import retain_inputs as inputs


def orders(j):
    name = "single" if j == 1 else "tall"
    blocks = read_blocks(HERE / f"retain-changes-work-{name}.log", inputs.change_sources(j))
    original = inputs.changing(j, "forward")
    seen = set()
    for seed in range(SEED, SEED+32):
        jobs = original.copy()
        random.Random(seed).shuffle(jobs)
        order = tuple(b.source.yes for b in jobs)
        assert sorted(order) == list(range(101)) and order not in seen
        seen.add(order)
        rows = list(paired("orders", jobs, None, blocks, j))
        events = Counter(event for _, _, _, event in rows)
        print(seed, *(f"{m}={sum(v[m] for v, *_ in rows)}" for m in (
                  "plain", "starts", "body", "calls")),
              *(f"{m}={events[m]}" for m in ("skip", "cold", "hit", "keep", "rebind")),
              *(f"{m}={sum(v[m] for _, v, *_ in rows)}" for m in (*CONTROLS, "retain", "cold_retain")),
              flush=True)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["single"], ["tall"]):
        sys.exit("python3 -B retain_orders.py single|tall")
    orders(1 if sys.argv[1] == "single" else 3)
