# SPDX-License-Identifier: Apache-2.0
"""Read-only Outcome candidates for changed limits in the experimental stats core (#122).

Pass actual source bytes and a trusted local Outcome, or observe one ordinary
solve. Never turn a prediction into acceptance, delivery or a new solve charge.
"""

from array import array
from bisect import bisect_right
from dataclasses import dataclass, replace

from baseline import RULE, SUPPORT, ask, solve
from runtime import HostFault, abi_cost
from tools.verification_profile import codec

GAS = "TRAP_GAS_EXHAUSTED"
OUTPUT = "TRAP_OUTPUT_LIMIT"
DEPTH = "TRAP_CALL_DEPTH"
RESOURCE_TRAPS = (GAS, OUTPUT, DEPTH)
OTHER_TRAPS = ("TRAP_HOST_ARGUMENT", "TRAP_MEMORY_OOB", "TRAP_UNREACHABLE",
               "TRAP_INTEGER_DIVIDE_BY_ZERO", "TRAP_INTEGER_OVERFLOW")


def _check_outcome(raw, limits):
    """Check shape and source caps only. The caller supplies the actual binding."""
    codec.need(type(raw) is bytes, "expected canonical Outcome bytes")
    result = codec.decode(raw)
    codec.fields(result, ("outcome", "gas_used"), ("output", "abort_code"))
    kind = result["outcome"]
    used = codec.uint(result["gas_used"])
    codec.need(SUPPORT["gas_min"] <= used <= limits["gas_limit"], "invalid recorded gas")
    if kind == "OK":
        codec.fields(result, ("outcome", "gas_used", "output"))
        output = result["output"]
        codec.need(type(output) is bytes and len(output) <= limits["output_limit"], "invalid output")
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

    def __init__(self):
        # Cumulative gas, including the first unaffordable attempt if any.
        # Even the largest u32-length ABI attempt plus prior gas fits u32.
        self.charges = array("I")
        self.output_sizes = array("I")
        self.output_gas = array("I")
        self.depth_gas = []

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

    def predict(self, limits, kind, outcome):
        gas = limits["gas_limit"]
        depth = limits["call_depth_limit"]
        write = bisect_right(self.output_sizes, limits["output_limit"])
        checks = []
        if write < len(self.output_sizes):
            checks.append((self.output_gas[write], OUTPUT))
        if depth < len(self.depth_gas):
            checks.append((self.depth_gas[depth], DEPTH))
        if checks:
            used, reason = min(checks)
            if used <= gas:
                return _trap(reason, used)

        paid = bisect_right(self.charges, gas)
        if paid < len(self.charges):
            # Admitted questions always cover instantiation. An instruction
            # that fails to charge consumes none of the remaining balance.
            return _trap(GAS, self.charges[paid - 1])

        # Crossing the original stop would need an unobserved instruction
        # effect or continuation. Do not extrapolate success or another trap.
        return None if kind in RESOURCE_TRAPS else outcome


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

    def predict(self, artifact: bytes, data: bytes, limits: dict, *, rule: str = RULE) -> bytes | None:
        """Return canonical candidate bytes or None. Invalid questions still raise."""
        target = codec.decode(ask(artifact, data, limits, rule=rule))["limits"]
        if artifact != self._artifact or data != self._data:
            return None
        kind = self._kind
        if self._meter is not None:
            return self._meter.predict(target, kind, self.outcome)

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


def _record(artifact, data, question, outcome, meter):
    limits = codec.decode(question)["limits"]
    result = _check_outcome(outcome, limits)
    # Successful writes only append. Traps discard all partial output.
    bound = len(result["output"]) if result["outcome"] == "OK" else limits["output_limit"]
    return _Record(artifact, data, outcome, result["outcome"], result["gas_used"],
                   limits["gas_limit"], bound, limits["call_depth_limit"], meter)


def from_trusted_outcome(artifact: bytes, data: bytes, limits: dict, outcome: bytes, *, rule: str) -> _Record:
    """The caller must already know this exact execution's bytes, rule, limits and result."""
    question = ask(artifact, data, limits, rule=rule)
    return _record(artifact, data, question, outcome, None)


def from_trusted_host_report(artifact: bytes, data: bytes, limits: dict, report: dict, *, rule: str) -> _Record:
    """Import a successful execute.py report with independently known source conditions."""
    question = ask(artifact, data, limits, rule=rule)
    codec.need(type(report) is dict and report.get("status") == "TASK_OUTCOME", "expected task report")
    result = report.get("result")
    codec.fields(result, ("outcome", "gas_used", "output_hex"), ("outcome_digest",))
    codec.need(result["outcome"] == "OK" and type(result["output_hex"]) is str, "expected success")
    try:
        output = bytes.fromhex(result["output_hex"])
    except ValueError as exc:
        raise codec.CodecError("invalid output hex") from exc
    outcome = codec.encode(dict(outcome="OK", gas_used=codec.uint(result["gas_used"]), output=output))
    record = _record(artifact, data, question, outcome, None)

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
    codec.need(size == len(output), "trace and output sizes disagree")
    return replace(record, _calls=tuple(calls))


def record_execution(artifact: bytes, data: bytes, limits: dict, *, rule: str = RULE) -> _Record:
    """Run once with an in-memory meter. Rejections and host errors produce no record."""
    question = ask(artifact, data, limits, rule=rule)
    meter = _Meter()
    answer = solve(question, artifact, data, meter=meter)
    return _record(artifact, data, question, answer.outcome, meter)
