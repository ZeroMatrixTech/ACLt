# SPDX-License-Identifier: Apache-2.0
"""One search per batch for the single-position Size witness only."""

from batch import BatchSearch, Route, SharedWhole, TABLE_WORK, full_fee
from quote_structure import Common, U, WORD, remaining


class Joint(Common, BatchSearch):
    """Keep the original full quote, screens and ascending first-fit traversal."""

    walk = False
    observe = None  # optional differential test, charge the hook even when absent

    def search(self, ops, leaves, depth, outer, summary, budget, scan, builder, c):
        # The inherited account() pays for passing and selecting this strategy.
        # One call with the receiver and eight arguments, excluding the meter.
        c["q_bridge"] += U.local_op(9) + WORD + 1
        observe = self.observe
        c["q_trace"] += WORD + 1
        parts = self.parts
        cold = parts is None
        c["q_probe"] += WORD + 1
        if cold:
            # Even a failed first request must use the original scorer. Never
            # charge or execute another full quote to initialize the loop.
            price = self.cold(ops, summary, c)
            parts = self.parts
            c["q_cold"] += 2 * U.local_op(3) + WORD
        rewrite, planning, per_node, fixed = parts
        hits = summary[1]
        entry = WORD + rewrite + planning
        base = fixed + per_node
        stride = 2 * per_node
        c["q_load"] += U.local_op(4) + WORD
        c["q_common"] += 4 + 1  # includes the warm test below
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

        # Exactly the screens and charges of batch.after_scan. No read of
        # the walk mode or preparation of smaller sizes on these early exits.
        c["compare"] += 1
        if price is None:
            return Route("plain-entry", c, None)
        c["compare"] += 3
        if price + full_fee(leaves) >= 0:
            return Route("plain-price", c, None)
        c["fixed"] += WORD + 2
        if budget < scan + TABLE_WORK:
            return Route("whole", c, SharedWhole(summary))

        c["limits"] += 2 * WORD + 5
        sub = (1 << (depth - 1)) - 1
        tail = (1 << outer) - 1
        walk = self.walk
        c["q_mode"] += WORD + 1
        if walk:
            # Initialize at the predecessor of the first size. This is paid
            # even if the first size is already the full-tree witness.
            adopt = WORD + entry
            guard = base + WORD * stride
            c["q_start"] += 3
        for size in range(WORD + 1, ops + 1):
            c["next"] += 2 + 1
            if size == ops:
                candidate = price
            else:
                c["q_mode"] += 1
                if walk:
                    adopt = adopt + 1 - hits
                    guard += stride
                    c["q_advance"] += 3
                else:
                    saved = hits * (size - WORD)
                    adopt = size + entry - saved
                    guard = base + size * stride
                    c["q_direct"] += 6
                c["q_entry"] += 2
                if adopt < 0:
                    candidate = guard + adopt
                    c["q_entry"] += 1
                else:
                    # Preserve first-use and loop checks on every entry miss.
                    c["q_fall_test"] += 1
                    if walk:
                        saved = hits * (size - WORD)
                        c["q_recover"] += 2
                    candidate = remaining(size, hits, saved, rewrite, guard, c)
                c["q_trace"] += 1
                if observe is not None:
                    observe(size, summary, candidate)
            c["select"] += 2
            if candidate is not None and candidate < 0:
                c["publish"] += WORD + 2 * U.local_op(2)
                return builder(size, sub, tail, summary, c)
        raise AssertionError("paid witness missing from scan")


class Walk(Joint):
    """Update just the current entry delta and node bill between adjacent sizes."""

    walk = True
