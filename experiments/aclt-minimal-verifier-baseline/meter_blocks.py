# SPDX-License-Identifier: Apache-2.0
"""Local storage for nondecreasing u32 meter readings. No external wire format."""

from array import array
from bisect import bisect_right
from collections import OrderedDict
from itertools import accumulate, chain
from operator import sub
from struct import Struct
from threading import RLock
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

    def _hit(self, key):
        cached = self._recent[key]
        self._recent.move_to_end(key)
        if isinstance(cached, memoryview):
            # Only a revisit pays to build absolute readings. The slice
            # drops the growable array's spare capacity on CPython.
            page, base = key
            cached = _expand(page, base, cached)[:]
            self._recent[key] = cached
        return cached

    def _store(self, key, values):
        self._recent[key] = values
        self.resident_bytes += len(values) * values.itemsize

    def _remove(self, key):
        values = self._recent.pop(key)
        size = len(values) * values.itemsize
        self.resident_bytes -= size
        return size

    def read(self, page, base):
        if isinstance(page, array):
            return page  # Already resident in the source record.
        # The source owns the immutable bytes. Both the entire page and its
        # starting value matter, even when two columns have the same end.
        key = (page, base)
        if key in self._recent:
            return self._hit(key)

        deltas = _deltas(page)
        if deltas.nbytes > self.limit:
            # One-use delta view. Skip insertion without evicting smaller pages.
            return deltas
        while self.resident_bytes + deltas.nbytes > self.limit:
            self._remove(next(iter(self._recent)))
        self._store(key, deltas)
        return deltas


class PoolBatch:
    """Optional handle for a caller that knows when its batch is paused."""

    def __init__(self, pool):
        self._pool = pool
        self._blocks = None

    def _reader(self):
        with self._pool._lock:
            if self._blocks is not None:
                raise ValueError("this pool batch is already in use")
            reader = _PoolReader(self)
            self._blocks = BlockCache(self._pool.limit)
            return reader

    def yield_space(self):
        """Offer this batch's blocks for eviction without changing its position."""
        with self._pool._lock:
            if self._blocks is not None:
                self._pool._offer(self._blocks)


class _PoolReader:
    __slots__ = ("batch",)

    def __init__(self, batch):
        self.batch = batch

    def read(self, page, base):
        return self.batch._pool._read(self.batch._blocks, page, base)

    def clear(self):
        self.batch._pool._release(self.batch)


class DecodedBlockPool:
    """Share decoded readings across concurrent local batches, never predictions.

    Charge each block to its first reader. Reclaim released space first, then
    evict from the largest holder, preferring the requester on ties. The lock
    covers one read (including the decode), never the input stream or a yield.
    """

    def __init__(self, limit: int):
        self._released = BlockCache(limit)
        # Collection of an abandoned iterator can run its finalizer during
        # an allocation by a different reader in this same thread.
        self._lock = RLock()
        self._active = {}
        self._owners = {}
        self._resident = 0

    @property
    def limit(self):
        return self._released.limit

    @property
    def resident_bytes(self):
        with self._lock:
            return self._resident

    def batch(self):
        """Return a handle for one stream at a time. Plain callers can pass the pool."""
        return PoolBatch(self)

    def _reader(self):
        return self.batch()._reader()

    def _victim(self, requester):
        if self._released.resident_bytes:
            return self._released
        largest = max(self._active, key=lambda bucket: bucket.resident_bytes)
        return requester if requester.resident_bytes == largest.resident_bytes else largest

    def _discard(self):
        # A failed transfer can leave a partially updated index. Only decoded
        # data is disposable. Keep live readers so they can refill on demand.
        for bucket in self._active:
            bucket.clear()
        self._released.clear()
        self._owners.clear()
        self._resident = 0

    def _read(self, requester, page, base):
        key = (page, base)
        with self._lock:
            self._active[requester] = None
            owner = self._owners.get(key)
            if owner is not None:
                values = owner._hit(key)
                if owner is not self._released:
                    return values
            else:
                values = _deltas(page)
                if values.nbytes > self.limit:
                    return values

            try:
                if owner is self._released:
                    owner._remove(key)
                else:
                    while self._resident + values.nbytes > self.limit:
                        bucket = self._victim(requester)
                        oldest = next(iter(bucket._recent))
                        self._resident -= bucket._remove(oldest)
                        del self._owners[oldest]
                    self._resident += values.nbytes
                requester._store(key, values)
                self._owners[key] = requester
            except BaseException:
                self._discard()
                raise
            return values

    def _offer(self, blocks):
        # A peer may still need these readings. Reclaim them before taking
        # space from active holders. The caller holds the lock.
        try:
            for key, values in blocks._recent.items():
                self._released._store(key, values)
                self._owners[key] = self._released
        except BaseException:
            self._discard()
            raise
        finally:
            blocks.clear()

    def _release(self, batch):
        with self._lock:
            blocks = batch._blocks
            batch._blocks = None
            if blocks not in self._active:
                return
            del self._active[blocks]
            if self._active:
                self._offer(blocks)
            else:
                blocks.clear()
                self._discard()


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
