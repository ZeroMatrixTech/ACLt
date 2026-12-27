# SPDX-License-Identifier: Apache-2.0
"""Read-only Outcome candidates for changed limits in the experimental stats core (#122).

Pass actual source bytes and a trusted local Outcome, or observe one ordinary
solve. Never turn a prediction into acceptance, delivery or a new solve charge.
"""

from array import array
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from io import BytesIO

from baseline import RULE, SUPPORT, ArtifactParseLimiter, _checked_limits, ask, query_limits, solve
from meter_blocks import (BlockCache, BlockWindow, BlockWriter, DecodedBlockPool, PoolBatch,
                          compact_column, first_above, storage_bytes, value_at)
from runtime import HostFault, abi_cost
from tools.verification_profile import codec

GAS = "TRAP_GAS_EXHAUSTED"
OUTPUT = "TRAP_OUTPUT_LIMIT"
DEPTH = "TRAP_CALL_DEPTH"
RESOURCE_TRAPS = (GAS, OUTPUT, DEPTH)
OTHER_TRAPS = ("TRAP_HOST_ARGUMENT", "TRAP_MEMORY_OOB", "TRAP_UNREACHABLE",
               "TRAP_INTEGER_DIVIDE_BY_ZERO", "TRAP_INTEGER_OVERFLOW")


def _recorded_gas(value, limits):
    used = codec.uint(value)
    codec.need(SUPPORT["gas_min"] <= used <= limits["gas_limit"], "invalid recorded gas")
    return used


def _check_outcome(raw, limits):
    """Check shape and source caps only. The caller supplies the actual binding."""
    codec.need(type(raw) is bytes, "expected canonical Outcome bytes")
    result = codec.decode_checked(raw, view_key="output")
    codec.fields(result, ("outcome", "gas_used"), ("output", "abort_code"))
    kind = result["outcome"]
    _recorded_gas(result["gas_used"], limits)
    if kind == "OK":
        codec.fields(result, ("outcome", "gas_used", "output"))
        output = result["output"]
        codec.need(type(output) is memoryview and len(output) <= limits["output_limit"], "invalid output")
    elif kind == "ABORT":
        codec.fields(result, ("outcome", "gas_used", "abort_code"))
        codec.need(codec.uint(result["abort_code"]) < 2**32, "invalid abort code")
    else:
        codec.fields(result, ("outcome", "gas_used"))
        codec.need(kind in RESOURCE_TRAPS + OTHER_TRAPS, "unknown task outcome")
    return result


def _trap(kind, used):
    return codec.encode(dict(outcome=kind, gas_used=used))


class _Meter:
    """One local solve only. No import of caller-constructed step histories."""

    __slots__ = ("charges", "output_sizes", "output_gas", "depth_gas", "compact")

    def __init__(self, *, compact=False):
        # Even the largest u32-length ABI attempt plus prior gas fits u32.
        self.compact = compact
        self.charges = BlockWriter() if compact else array("I")
        self.output_sizes = BlockWriter() if compact else array("I")
        self.output_gas = BlockWriter() if compact else array("I")
        # At most the admitted depths and the first rejected depth.
        self.depth_gas = array("I")

    def finish(self):
        if self.compact:
            self.charges = self.charges.finish()
            self.output_sizes = self.output_sizes.finish()
            self.output_gas = self.output_gas.finish()
        return self

    def compressed_copy(self):
        saved = _Meter()
        saved.charges = compact_column(self.charges)
        saved.output_sizes = compact_column(self.output_sizes)
        saved.output_gas = compact_column(self.output_gas)
        saved.depth_gas = self.depth_gas[:]
        saved.compact = True
        return saved

    def charge(self, required):
        self.charges.append(required)

    def write(self, used, size):
        # Called after charging and checking memory, before the output cap.
        self.output_sizes.append(size)
        self.output_gas.append(used)

    def enter(self, used, depth):
        # Only the first attempt at each new module depth can hit a tighter cap.
        if depth > len(self.depth_gas):
            self.depth_gas.append(used)

    def predict(self, limits, kind, outcome, windows=None):
        charges, sizes, writes = windows or (None, None, None)
        gas = limits["gas_limit"]
        depth = limits["call_depth_limit"]
        write = first_above(self.output_sizes, limits["output_limit"], sizes)
        checks = []
        if write is not None:
            checks.append((value_at(self.output_gas, write[0], writes), OUTPUT))
        if depth < len(self.depth_gas):
            checks.append((self.depth_gas[depth], DEPTH))
        if checks:
            used, reason = min(checks)
            if used <= gas:
                return _trap(reason, used)

        unpaid = first_above(self.charges, gas, charges)
        if unpaid is not None:
            # Admitted questions always cover instantiation. An instruction
            # that fails to charge consumes none of the remaining balance.
            return _trap(GAS, unpaid[1])

        # Crossing the original stop would need an unobserved instruction
        # effect or continuation. Do not extrapolate success or another trap.
        return None if kind in RESOURCE_TRAPS else outcome


@dataclass(frozen=True, slots=True)
class Prediction:
    """One local query result. A task trap is also a candidate Outcome."""

    outcome: bytes | None = None
    rejection: str | None = None

    @property
    def status(self) -> str:
        if self.rejection is not None:
            return "REJECTED"
        return "UNKNOWN" if self.outcome is None else "CANDIDATE"


@dataclass(frozen=True, slots=True, eq=False)
class _Record:
    _artifact: bytes
    _data: bytes
    outcome: bytes
    _kind: str
    _used: int
    _gas_cap: int
    _output_bound: int
    _depth_cap: int
    _meter: _Meter | None
    _calls: tuple[tuple[int, int, int], ...] = ()

    def compact(self):
        """Compress an existing local step record without evaluating it again."""
        if self._meter is None or self._meter.compact:
            return self
        return replace(self, _meter=self._meter.compressed_copy())

    def meter_bytes(self) -> int | None:
        """Stored step data and indexes, excluding Python objects and shared inputs/results."""
        meter = self._meter
        if meter is None:
            return None
        return sum(storage_bytes(c) for c in
                   (meter.charges, meter.output_sizes, meter.output_gas, meter.depth_gas))

    def predict(self, artifact: bytes, data: bytes, limits: dict, *, rule: str = RULE) -> bytes | None:
        """Return canonical candidate bytes or None. Invalid questions still raise."""
        target = _checked_limits(artifact, data, limits, rule, require_gas=True)
        if artifact != self._artifact or data != self._data:
            return None
        return self._predict(target)

    def predict_many(self, artifact: bytes, data: bytes, targets: Iterable[dict], *,
                     rule: str = RULE, decoded_cache_bytes: int | None = None,
                     block_pool: DecodedBlockPool | PoolBatch | None = None,
                     parse_limiter: ArtifactParseLimiter | None = None) -> Iterator[Prediction]:
        """Stream one result per target, preserving order, duplicates and per-row errors.

        By default keep the last block per column. Supply either an iterator's
        private byte limit (zero retains none) or an explicit shared pool.
        An independent parse limiter covers only the initial artifact check.
        """
        cache = None
        if block_pool is not None:
            if decoded_cache_bytes is not None:
                raise ValueError("use either decoded_cache_bytes or block_pool")
            if not isinstance(block_pool, (DecodedBlockPool, PoolBatch)):
                raise TypeError("expected a DecodedBlockPool or pool.batch()")
            cache = block_pool._reader()
        elif decoded_cache_bytes is not None:
            cache = BlockCache(decoded_cache_bytes)
        matches = None
        windows = None
        try:
            for checked in query_limits(artifact, data, targets, rule=rule, parse_limiter=parse_limiter):
                if isinstance(checked, str):
                    yield Prediction(rejection=checked)
                    continue
                if matches is None:
                    matches = artifact == self._artifact and data == self._data
                    if matches and self._meter is not None and self._meter.compact:
                        if cache is None:
                            windows = BlockWindow(), BlockWindow(), BlockWindow()
                        else:
                            windows = (cache,) * 3
                yield Prediction(self._predict(checked, windows) if matches else None)
        finally:
            if cache is not None:
                cache.clear()

    def _predict(self, target, windows=None):
        kind = self._kind
        if self._meter is not None:
            return self._meter.predict(target, kind, self.outcome, windows)

        # With only the terminal result, keep every earlier check covered.
        gas = target["gas_limit"]
        output = target["output_limit"]
        depth = target["call_depth_limit"]
        if depth < self._depth_cap:
            return None
        if gas < self._used or output < self._output_bound:
            # Successful legacy reports only locate the imported calls.
            # A gap may contain ordinary charges of unknown sizes.
            for before, paid, written in self._calls:
                if gas < before:
                    return None
                if gas < paid:
                    return _trap(GAS, before)
                if output < written:
                    return _trap(OUTPUT, paid)
            return None
        if kind == GAS and gas > self._gas_cap:
            return None
        if kind == OUTPUT and output > self._output_bound:
            return None
        if kind == DEPTH and depth > self._depth_cap:
            return None
        return self.outcome


def _record(artifact, data, limits, outcome, meter):
    """Build a record from the checked limits of the source execution."""
    result = _check_outcome(outcome, limits)
    # Successful writes only append. Traps discard all partial output.
    bound = len(result["output"]) if result["outcome"] == "OK" else limits["output_limit"]
    return _Record(artifact, data, outcome, result["outcome"], result["gas_used"],
                   limits["gas_limit"], bound, limits["call_depth_limit"], meter)


def from_trusted_outcome(artifact: bytes, data: bytes, limits: dict, outcome: bytes, *, rule: str) -> _Record:
    """The caller must already know this exact execution's bytes, rule, limits and result."""
    checked = _checked_limits(artifact, data, limits, rule, require_gas=True)
    return _record(artifact, data, checked, outcome, None)


_HEX_CHARS = 64 * 1024
_HEX_SPACE = " \t\n\r\v\f"
_HEX_LAYOUT = str.maketrans(dict.fromkeys("0123456789abcdefABCDEF", "0"))


def _hex_chunk(text, start, stop=None):
    """Return the next aligned position and its decoded bytes, keeping whitespace intact."""
    if stop is None:
        stop = len(text)
    end = min(start + _HEX_CHARS, stop)
    if end < stop:
        # A valid run after the last space starts at a high nibble.
        # Include the next character if the cut splits that run's pair.
        last = max(text.rfind(c, start, end) for c in _HEX_SPACE)
        digits = end - max(start, last + 1)
        end += digits % 2
    try:
        return end, bytes.fromhex(text[start:end])
    except ValueError as exc:
        raise codec.CodecError("invalid output hex") from exc


def _hex_chunks(text, *, tail_first=False):
    start = 0
    stop = len(text)
    tail = None
    if tail_first and stop > _HEX_CHARS:
        # A fit inferred from separators can hide a malformed tail until
        # after almost all the output is buffered. Check and keep one block.
        cut = stop - _HEX_CHARS
        first = min((i for c in _HEX_SPACE if (i := text.find(c, cut)) >= 0), default=stop)
        # Work backwards from the first separator (or end) to a byte boundary.
        stop = cut + (first - cut) % 2
        _, tail = _hex_chunk(text, stop)
    while start < stop:
        start, chunk = _hex_chunk(text, start, stop)
        yield chunk
        del chunk
    if tail is not None:
        yield tail


def _line_pattern(text):
    """Look for a repeating group of lines, ignoring the values of the digits."""
    # Keep the slice and its translated copy within one block together.
    sample = text[:_HEX_CHARS // 2].translate(_HEX_LAYOUT)
    # A repeat of the first half suggests a period at most half the sample.
    width = sample.find(sample[:(len(sample) + 1) // 2], 1)
    if width <= 0:
        return ""
    pattern = sample[:width]
    return pattern if "\n" in pattern or "\r" in pattern else ""


def _writes_suggest_overflow(trace, cap, chars):
    """Choose preflight only. Never accept, reject or allocate from a trace hint."""
    # Limit speculative work to one plain row per full text block. Other
    # traces still get the normal validation after decoding and gas checks.
    if type(trace) is not list or len(trace) > chars // _HEX_CHARS:
        return False
    for row in trace:
        if type(row) is not dict or len(row) != 3 or any(type(k) is not str for k in row):
            return False
        name = row.get("name")
        if type(name) is not str or name != "output_write":
            continue
        args = row.get("args")
        if type(args) is not list or len(args) != 2:
            return False
        length = args[1]
        if type(length) is not int or length < 0:
            return False
        if length > cap:
            return True
        cap -= length
    return False


def _line_fit_bound(text, cap, pattern):
    """Count a common inline separator once, revisiting only changed blocks."""
    width = len(pattern)
    groups = _HEX_CHARS // width
    block = groups * width
    stop = (len(text) - 1) // block * block
    # The last block may have a short row or an extra line ending.
    remaining = len(text) - sum(text.count(c, stop) for c in _HEX_SPACE)
    inline = [c for c in _HEX_SPACE if c not in "\r\n" and c in pattern]
    sep = inline[0] if len(inline) == 1 else None
    if sep:
        # Count actual occurrences, including any extra spaces in the middle.
        remaining -= text.count(sep, 0, stop)
    others = _HEX_SPACE.replace(sep, "") if sep else _HEX_SPACE
    per_block = groups * sum(pattern.count(c) for c in others)
    if (remaining - stop // block * per_block) // 2 > cap:
        # Even matching all columns would leave too many digits. Look for
        # extra gaps of the uncounted kinds instead of decoding twice.
        for char in others:
            first = text.find(char, 0, stop)
            if first >= 0:
                remaining -= text.count(char, first, stop)
                if remaining // 2 <= cap:
                    return remaining // 2
        return None

    for start in range(0, stop, block):
        end = start + block
        for offset, char in enumerate(pattern):
            if char in others and text[start + offset:end:width].count(char) != groups:
                # Discard this block's guesses, not its neighbours' counts.
                remaining -= sum(text.count(c, start, end) for c in others)
                # Insertions can shift every subsequent column. Try the new
                # alignment only if it preserves the group counts, and still
                # check each of its proposed separators in the next block.
                if end < stop:
                    candidate = text[end:end + width].translate(_HEX_LAYOUT)
                    if candidate in pattern + pattern:
                        pattern = candidate
                break
        else:
            remaining -= per_block
        if remaining // 2 <= cap:
            return remaining // 2
    return remaining // 2 if remaining // 2 <= cap else None


def _hex_fit_bound(text, cap):
    """Discount only confirmed separators. None leaves the size undecided."""
    if not text.isascii():
        return None
    wrapped = "\n" in text or "\r" in text
    pattern = _line_pattern(text) if wrapped else ""
    if pattern:
        return _line_fit_bound(text, cap, pattern)

    remaining = stop = len(text)
    for start in range(0, stop, _HEX_CHARS):
        end = min(start + _HEX_CHARS, stop)
        hits = sorted(pos for c in _HEX_SPACE if (pos := text.find(c, start, end)) >= 0)
        if not hits:
            continue
        # hits contains only the first occurrence of each kind.
        if wrapped and sum(text[i] not in "\r\n" for i in hits) <= 1:
            remaining -= sum(text.count(text[i], i, end) for i in hits)
            if remaining // 2 <= cap:
                return remaining // 2
            continue
        first = hits[0]
        other = hits[1] if len(hits) > 1 else end
        repeat = text.find(text[first], first + 1, other)
        second = repeat if repeat >= 0 else other
        if second == end:
            remaining -= 1
        else:
            # Try one separator per group of bytes. Skip this shortcut if
            # even continuing that spacing to the end would not prove a fit.
            step = second - first
            if (remaining - len(range(first, stop, step))) // 2 > cap:
                return None
            if len(hits) == 1:
                remaining -= text.count(text[first], first, end)
            else:
                # Check every proposed position against the six ASCII spaces.
                if step == 1 or not text[first:end:step].encode("ascii").isspace():
                    return None
                remaining -= len(range(first, end, step))
        if remaining // 2 <= cap:
            return remaining // 2
    return None


def _hex_size_bound(text, cap, *, trace=None):
    """Stop when even a dense suffix fits, or return the exact oversized length."""
    start = size = 0
    upper = len(text) // 2
    if upper > cap and not _writes_suggest_overflow(trace, cap, len(text)):
        bound = _hex_fit_bound(text, cap)
        if bound is not None:
            return bound
    while upper > cap and start < len(text):
        start, chunk = _hex_chunk(text, start)
        size += len(chunk)
        del chunk
        # The cut is between bytes. Even after crossing the cap, finish
        # decoding so a malformed tail still takes precedence over gas and size.
        upper = size + (len(text) - start) // 2
    return upper


def _reported_outcome(result, limits, *, trace=None):
    """Decode straight into the canonical success record, retaining the trace size."""
    codec.fields(result, ("outcome", "gas_used", "output_hex"), ("outcome_digest",))
    codec.need(result["outcome"] == "OK" and type(result["output_hex"]) is str, "expected success")
    text = result["output_hex"]
    cap = limits["output_limit"]
    upper = _hex_size_bound(text, cap, trace=trace)
    prefix = codec.head(5, 3) + codec.encode("output")
    offset = len(prefix) + len(codec.head(2, min(upper, cap)))
    with BytesIO() as wire:
        wire.seek(offset)
        size = upper
        if upper <= cap:
            chunks = _hex_chunks(text, tail_first=len(text) // 2 > cap)
            size = sum(map(wire.write, chunks))
        used = _recorded_gas(result["gas_used"], limits)
        codec.need(size <= cap, "invalid output")

        # Canonical key order. Backfill the exact bstr header once we know
        # the decoded length. Whitespace can make the header shorter.
        header = prefix + codec.head(2, size)
        tail = codec.encode("outcome") + codec.encode("OK") + codec.encode("gas_used") + codec.encode(used)
        if len(header) < offset:
            # At the current 4,800,000-byte cap this only copies up to 65,535 bytes.
            with wire.getbuffer() as buf:
                return b"".join((header, buf[offset:], tail)), size
        wire.write(tail)
        wire.seek(0)
        wire.write(header)
        return wire.getvalue(), size


def from_trusted_host_report(artifact: bytes, data: bytes, limits: dict, report: dict, *, rule: str) -> _Record:
    """Import a successful execute.py report with independently known source conditions."""
    checked = _checked_limits(artifact, data, limits, rule, require_gas=True)
    codec.need(type(report) is dict and report.get("status") == "TASK_OUTCOME", "expected task report")
    outcome, output_size = _reported_outcome(report.get("result"), checked, trace=report.get("host_trace"))
    record = _record(artifact, data, checked, outcome, None)

    rows = report.get("host_trace")
    codec.need(type(rows) is list, "missing host trace")
    memory = SUPPORT["memory_pages"] * 65536
    last = SUPPORT["gas_min"]
    size = 0
    calls = []
    for row in rows:
        codec.fields(row, ("name", "args", "gas_used"))
        name, args = row["name"], row["args"]
        codec.need(type(name) is str and type(args) is list and name != "abort", "unexpected import")
        try:
            cost = abi_cost(name, args)
        except HostFault as exc:
            raise codec.CodecError("invalid host call") from exc
        paid = codec.uint(row["gas_used"])
        before = paid - cost
        codec.need(last <= before and paid <= record._used, "inconsistent host charges")
        if name == "output_write":
            src, length = args
            codec.need(src + length <= memory, "invalid output range")
            size += length
        elif name == "input_len":
            codec.need(args[0] == 0, "invalid input index")
        elif name == "input_read":
            index, offset, dst, length = args
            codec.need(index == 0 and offset + length <= len(data) and dst + length <= memory,
                       "invalid input range")
        calls.append((before, paid, size))
        last = paid
    codec.need(size == output_size, "trace and output sizes disagree")
    return replace(record, _calls=tuple(calls))


def record_execution(artifact: bytes, data: bytes, limits: dict, *, rule: str = RULE,
                     compact: bool = True) -> _Record:
    """Run once with an in-memory meter. Use compact=False for the raw control."""
    question = ask(artifact, data, limits, rule=rule)
    meter = _Meter(compact=compact)
    answer = solve(question, artifact, data, meter=meter)
    # The caller may have changed limits since ask. Use what solve received.
    checked = codec.decode(question)["limits"]
    return _record(artifact, data, checked, answer.outcome, meter.finish())
