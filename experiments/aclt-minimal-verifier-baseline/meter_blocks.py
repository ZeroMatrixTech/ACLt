# SPDX-License-Identifier: Apache-2.0
"""Local storage for nondecreasing u32 meter readings. No external wire format."""

from array import array
from bisect import bisect_right
from collections import OrderedDict
from itertools import accumulate, chain
from operator import sub
from struct import Struct
import zlib

# One 4 KiB input block on the experiment host. Index by number of attempts,
# not gas span: a single unpayable ABI call may need over 500 million gas.
BLOCK = 1024
_END = Struct("=I")


def _end(page):
    # The upper bound is in the compressed page header, or the last raw
    # value. In particular a tiny recording needs no separate index array.
    return page[-1] if isinstance(page, array) else _END.unpack_from(page)[0]


def _base(pages, block):
    return _end(pages[block - 1]) if block else 0


class BlockWriter:
    """Hold only the current raw block while recording a solve."""

    __slots__ = ("_pages", "_pending")

    def __init__(self):
        self._pages = []
        self._pending = array("I")

    def append(self, value):
        self._pending.append(value)
        if len(self._pending) == BLOCK:
            self._flush()

    def _flush(self):
        values = self._pending
        base = _base(self._pages, len(self._pages))
        differences = array("I", map(sub, values, chain((base,), values)))
        packed = zlib.compress(differences)
        # Keep small or incompressible blocks in their original representation.
        if len(packed) + _END.size >= len(values) * values.itemsize:
            self._pages.append(values)
        else:
            self._pages.append(_END.pack(values[-1]) + packed)
        self._pending = array("I")

    def finish(self):
        if self._pending:
            self._flush()
        if not self._pages:
            return self._pending
        if len(self._pages) == 1:
            return self._pages[0]
        return tuple(self._pages)


def compact_column(values):
    writer = BlockWriter()
    for value in values:
        writer.append(value)
    return writer.finish()


def _deltas(page):
    return memoryview(zlib.decompress(memoryview(page)[_END.size:])).cast("I")


def _expand(page, base, deltas):
    totals = accumulate(deltas, initial=base)
    next(totals)  # The previous block's end is not a reading in this block.
    values = array("I", totals)
    if values[-1] != _end(page):
        raise ValueError("meter block does not reach its recorded end")
    return values


class BlockWindow:
    """One batch-local column. A later visit to an evicted block decodes it again."""

    __slots__ = ("_page", "_base", "_values")

    def __init__(self):
        self._page = None

    def read(self, page, base):
        if isinstance(page, array):
            return page
        if self._page is not page or self._base != base:
            values = _expand(page, base, _deltas(page))
            self._page, self._base, self._values = page, base, values
        return self._values


class BlockCache:
    """One batch's shared LRU. The limit covers retained decoded u32 buffers only."""

    __slots__ = ("limit", "resident_bytes", "_recent")

    def __init__(self, limit):
        if type(limit) is not int or limit < 0:
            raise ValueError("decoded_cache_bytes must be a nonnegative integer")
        self.limit = limit
        self.resident_bytes = 0
        self._recent = OrderedDict()

    def clear(self):
        self._recent.clear()
        self.resident_bytes = 0

    def read(self, page, base):
        if isinstance(page, array):
            return page  # Already resident in the source record.
        # The source owns the immutable bytes. Both the entire page and its
        # starting value matter, even when two columns have the same end.
        key = (page, base)
        cached = self._recent.get(key)
        if cached is not None:
            self._recent.move_to_end(key)
            if isinstance(cached, memoryview):
                # Only a revisit pays to build absolute readings. The slice
                # drops the growable array's spare capacity on CPython.
                cached = _expand(page, base, cached)[:]
                self._recent[key] = cached
            return cached

        deltas = _deltas(page)
        size = deltas.nbytes
        if size > self.limit:
            # One-use delta view. Skip insertion without evicting smaller pages.
            return deltas
        while self.resident_bytes + size > self.limit:
            _, removed = self._recent.popitem(last=False)
            self.resident_bytes -= len(removed) * removed.itemsize
            del removed
        self._recent[key] = deltas
        self.resident_bytes += size
        return deltas


def _read(page, base, window):
    """Return absolute readings (array) or decoded deltas (memoryview)."""
    if isinstance(page, array):
        return page
    if window is not None:
        return window.read(page, base)
    return _deltas(page)


def first_above(column, limit, window=None):
    """Return (index of first reading > limit, preceding reading) or None."""
    if isinstance(column, array):
        index = bisect_right(column, limit)
        if index == len(column):
            return None
        return index, column[index - 1] if index else 0

    if isinstance(column, bytes):
        column = (column,)
    # Skip *all* blocks ending exactly at the limit, including zero-byte writes.
    block = bisect_right(column, limit, key=_end)
    if block == len(column):
        return None
    before = _base(column, block)
    page = _read(column[block], before, window)
    if isinstance(page, array):
        index = bisect_right(page, limit)
        return block * BLOCK + index, page[index - 1] if index else before
    for index, cost in enumerate(page):
        if before + cost > limit:
            return block * BLOCK + index, before
        before += cost
    raise ValueError("meter block does not reach its recorded end")


def value_at(column, index, window=None):
    """Look up the gas charged at a known output attempt."""
    if isinstance(column, array):
        return column[index]
    if isinstance(column, bytes):
        column = (column,)
    block, offset = divmod(index, BLOCK)
    base = _base(column, block)
    page = _read(column[block], base, window)
    if isinstance(page, array):
        return page[offset]
    return base + sum(page[:offset + 1])


def storage_bytes(column):
    """Numeric buffers and compressed pages including headers, excluding Python objects."""
    if isinstance(column, array):
        return len(column) * column.itemsize
    if isinstance(column, bytes):
        return len(column)
    return sum(storage_bytes(page) for page in column)
