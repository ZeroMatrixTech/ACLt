# SPDX-License-Identifier: Apache-2.0
"""Local cost of importing existing records, excluding their creation (#122)."""

from contextlib import nullcontext
import json
from statistics import median
import sys
from time import process_time_ns
from unittest.mock import patch

import baseline
from dualhost import fixture
from general_vm import artifact_module, program
from measure_cbor_check import measure_peak
from measure_function_parse import make_artifact
import recorded_resources as records
from runtime import Runner, load_candidate
from tools.verification_profile import codec

REPEATS = 9


def measure(build, raw, data, limits, payload, expected, calls):
    def read(source):
        return build(raw, data, limits, source, rule=baseline.RULE)

    def verify(record):
        if record.outcome != expected or len(record._calls) != calls or record.meter_bytes() is not None:
            raise ValueError("unexpected imported record")

    # Count characters passed to the actual hex decoder, including any
    # repeated prefix, separately from searches for separators.
    decoded_chars = 0
    decode_chunk = getattr(records, "_hex_chunk", None)

    def track_hex(text, start, *args):
        nonlocal decoded_chars
        end, block = decode_chunk(text, start, *args)
        decoded_chars += end - start
        return end, block

    # The same script can be run on earlier revisions without a chunk hook.
    track = patch.object(records, "_hex_chunk", track_hex) if decode_chunk else nullcontext()
    # Count validation and serialization work outside the timed and traced runs.
    with (patch.object(baseline, "check_artifact", wraps=baseline.check_artifact) as check,
          patch.object(baseline, "_question", wraps=baseline._question) as question,
          patch.object(codec, "domain_hash", wraps=codec.domain_hash) as field,
          patch.object(codec, "decode", wraps=codec.decode) as decode,
          patch.object(codec, "decode_checked", wraps=codec.decode_checked) as views,
          patch.object(records, "abi_cost", wraps=records.abi_cost) as charge,
          track,
          patch.object(Runner, "run", side_effect=AssertionError("unexpected solve"))):
        verify(read(payload))
        work = dict(checks=check.call_count, questions=question.call_count, fields=field.call_count,
                    decodes=decode.call_count, host_checks=charge.call_count,
                    hex_chars_decoded=decoded_chars if decode_chunk else None,
                    output_views=sum(c.kwargs.get("view_key") == "output" for c in views.call_args_list))

    record, peak = measure_peak(read, payload)
    verify(record)
    times = []
    for _ in range(REPEATS):
        del record
        start = process_time_ns()
        record = read(payload)
        times.append((process_time_ns() - start) / 1000)
        verify(record)
    return dict(cpu_us=round(median(times), 2), peak_bytes=peak, work=work)


def compare(raw, data, limits):
    # Prepare a real successful report and, separately, a metered reference.
    runner = load_candidate(raw, [data], **limits)
    result = runner.run()
    if result["outcome"] != "OK":
        raise ValueError("need a successful source")
    report = dict(status="TASK_OUTCOME", result=result, host_trace=runner.host.trace)
    expected = records.record_execution(raw, data, limits).outcome
    return dict(artifact_bytes=len(raw), input_bytes=len(data), output_bytes=len(result["output_hex"]) // 2,
                calls=len(runner.host.trace),
                terminal=measure(records.from_trusted_outcome, raw, data, limits, expected, expected, 0),
                host=measure(records.from_trusted_host_report, raw, data, limits, report, expected,
                             len(runner.host.trace)))


def write_artifact(size):
    """Fill the requested output by writing at most two memory pages per call."""
    memory = baseline.SUPPORT["memory_pages"] * 65536
    instructions = []
    for offset in range(0, size, memory):
        length = min(memory, size - offset)
        instructions.extend([(0x41, 0), (0x41, length), (0x10, 3)])
    return program(artifact_module(), instructions)


def hex_cases(raw, limits):
    """Measure reported zero bytes with spaces and with competing source errors."""
    runner = load_candidate(raw, [b""], **limits)
    result = runner.run()
    expected = records.record_execution(raw, b"", limits).outcome
    text = result["output_hex"]
    size = len(text) // 2

    def report(value):
        return dict(status="TASK_OUTCOME", result=dict(result, output_hex=value), host_trace=runner.host.trace)

    # A leading space splits a pair at the first 64 KiB cut. Include gaps
    # after that pair, too. Prepare all source material before tracing.
    spaced = " " + text[:65536] + bytes.fromhex(text[65536:]).hex(" ")
    leading = " " + text
    mixed = "00 00\t00\n00\r00\v00\f" * (size // 6) + "00" * (size % 6)
    lines = ("00 " * 15 + "00\r\n") * (size // 16) + "00" * (size % 16)
    short_last = ("00\t" * 6 + "00\r\n") * (size // 7) + "\t".join(["00"] * (size % 7))
    # Alternate full rows of different widths and endings, without a fixed column.
    pattern = "00 " * 11 + "00\r\n" + "00 " * 19 + "00\n" + "00 " * 15 + "00\r\n"
    groups, rest = divmod(size, 48)
    varied = pattern * groups + "00" * rest
    # Change one group halfway through without changing its length or byte count.
    shifted = "00 " * 11 + "00\n" + "00 " * 19 + "00\r\n" + "00 " * 15 + "00\r\n"
    cut = len(pattern) * (groups // 2)
    changed = varied[:cut] + shifted + varied[cut + len(pattern):] if groups else varied
    # Leave a gap in one group and put its zero byte at the end. Separately
    # insert one space, which shifts the columns of the entire suffix.
    gap = varied[:cut] + "  " + varied[cut + 2:] + "00"
    inserted = varied[:cut] + " " + varied[cut:]

    def accepted(value):
        return measure(records.from_trusted_host_report, raw, b"", limits, report(value),
                       expected, len(runner.host.trace))

    good = dict(leading=accepted(leading), prefix=accepted(" \t\n" + text),
                spaced=accepted(spaced), mixed=accepted(mixed), lines=accepted(lines),
                short_last=accepted(short_last), varied=accepted(varied), changed=accepted(changed),
                gap=accepted(gap), inserted=accepted(inserted))
    tight = dict(limits, output_limit=size - 1)

    def rejected(args):
        cap, source = args
        try:
            records.from_trusted_host_report(raw, b"", cap, source, rule=baseline.RULE)
        except codec.CodecError as exc:
            return str(exc)
        raise ValueError("unexpected import")

    peaks, times = {}, {}
    bad = text[:-1] + "z"
    spaced_bad = spaced[:-1] + "z"
    lines_bad = lines[:-3] + "z\r\n" if lines.endswith("\r\n") else lines[:-1] + "z"
    varied_bad = varied[:-3] + "z\r\n" if varied.endswith("\r\n") else varied[:-1] + "z"
    for label, value, cap, error in (
        ("dense_over", text, tight, "invalid output"),
        ("space_over", leading, tight, "invalid output"),
        ("spaced_over", spaced, tight, "invalid output"),
        ("mixed_over", mixed, tight, "invalid output"),
        ("lines_over", lines, tight, "invalid output"),
        ("short_last_over", short_last, tight, "invalid output"),
        ("varied_over", varied, tight, "invalid output"),
        ("changed_over", changed, tight, "invalid output"),
        ("gap_over", gap, tight, "invalid output"),
        ("inserted_over", inserted, tight, "invalid output"),
        ("gap_bad_tail_over", gap[:-1] + "z", tight, "invalid output hex"),
        ("gap_bad_tail", gap[:-1] + "z", limits, "invalid output hex"),
        ("varied_bad_tail_over", varied_bad, tight, "invalid output hex"),
        ("varied_bad_tail", varied_bad, limits, "invalid output hex"),
        ("lines_bad_tail_over", lines_bad, tight, "invalid output hex"),
        ("lines_bad_tail", lines_bad, limits, "invalid output hex"),
        ("spaced_bad_tail_over", spaced_bad, tight, "invalid output hex"),
        ("spaced_bad_tail", spaced_bad, limits, "invalid output hex"),
        ("bad_tail_over", bad, tight, "invalid output hex"),
        ("bad_tail", bad, limits, "invalid output hex"),
    ):
        source = (cap, report(value))
        reason, peaks[label] = measure_peak(rejected, source)
        if reason != error:
            raise ValueError(reason)
        samples = []
        for _ in range(REPEATS):
            start = process_time_ns()
            reason = rejected(source)
            samples.append((process_time_ns() - start) / 1000)
            if reason != error:
                raise ValueError(reason)
        times[label] = round(median(samples), 2)
    return dict(output_bytes=size, spaced_chars=len(spaced), mixed_chars=len(mixed), lines_chars=len(lines),
                short_last_chars=len(short_last), varied_chars=len(varied), gap_chars=len(gap),
                inserted_chars=len(inserted), **good,
                reject_peak_bytes=peaks, reject_cpu_us=times)


def main():
    raw, data, limits = fixture()
    small = make_artifact(b"\x01")
    cases = dict(empty=compare(small, b"", limits),
                 large_input=compare(small, b"x" * baseline.SUPPORT["input_bytes_max"], limits),
                 stats=compare(raw, data, limits),
                 large_output=compare(write_artifact(1 << 20), b"", limits),
                 output_limit=compare(write_artifact(baseline.SUPPORT["output_bytes_max"]), b"", limits))
    formatting = hex_cases(write_artifact(baseline.SUPPORT["output_bytes_max"]), limits)
    print(json.dumps(dict(python=sys.version.split()[0], repeats=REPEATS, cases=cases,
                          hex_cases=formatting), indent=2))


if __name__ == "__main__":
    main()
