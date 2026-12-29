# SPDX-License-Identifier: Apache-2.0
"""Keep Span's hit path. On a miss emit all four actions and both bounds."""

from discovery import U
from entry import Span


def direct(size, sub, tail, c, capture):
    """Same builder interface as action_table.actions, always capturing bounds.

    Each branch also consumes its own comparison. No second table walk.
    The scalar charges next to each update cover the test and conditional write.
    """
    c["emit"] += 2 * U.local_op(3) + 2  # arguments, indirect transfer and return
    c["bounds"] += 1
    if not capture:
        raise ValueError("the combined builder requires both bounds")
    top = 1 + 2 * sub
    low, high = 0, top
    c["emit"] += 2
    c["bounds"] += 2

    # possible. A failed limit raises the open lower end; a passed
    # limit can narrow the closed upper end.
    limit = 2 + tail
    possible = limit >= size
    c["emit"] += 3
    if possible:
        c["bounds"] += 2
        if limit < high:
            high = limit
            c["bounds"] += 1
    else:
        low = limit
        c["bounds"] += 1

    # first(1). Keep the original order even for tiny entries.
    c["emit"] += 2
    if 1 >= size:
        zero = 0
        high = 1
        c["bounds"] += 1
    else:
        c["bounds"] += 2
        if 1 > low:
            low = 1
            c["bounds"] += 1
        c["emit"] += 2
        if 3 >= size:
            zero = 1
            c["bounds"] += 2
            if 3 < high:
                high = 3
                c["bounds"] += 1
        else:
            c["bounds"] += 2
            if 3 > low:
                low = 3
                c["bounds"] += 1
            limit = 4 + tail
            c["emit"] += 3
            if limit >= size:
                zero = 2
                c["bounds"] += 2
                if limit < high:
                    high = limit
                    c["bounds"] += 1
            else:
                zero = 3
                low = limit
                c["bounds"] += 1

    # first(1+sub). As in Emit, the size came from the paid full-tree
    # witness. Still check the second limit and the final full-tree action.
    half = 1 + sub
    c["emit"] += 3
    if half >= size:
        one = 0
        c["bounds"] += 2
        if half < high:
            high = half
            c["bounds"] += 1
    else:
        c["bounds"] += 2
        if half > low:
            low = half
            c["bounds"] += 1
        c["emit"] += 4
        if 2 * half + 1 < size:
            raise ValueError("outside the single-tree second action")
        one = 1
        # The second limit exceeds top. No upper end can move past top.

    c["emit"] += 2
    if top < size:
        raise ValueError("outside the single-tree full action")
    c["bounds"] += 4  # reject a bad range before installation
    if not low < size <= high:
        raise ValueError("invalid action interval")
    c["deliver_actions"] += 2 * U.local_op(4) + 2 * U.local_op(3)
    return (possible, zero, one, 0), low, high


class Hybrid(Span):
    """One range per stream. Invalidation and full installation match Span."""

    mode = staticmethod(direct)
