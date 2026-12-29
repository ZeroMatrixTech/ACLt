# SPDX-License-Identifier: Apache-2.0
"""Replay element-memoization logs. The full M9 Rust experiment runs separately."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
import os
from pathlib import Path
import subprocess
import sys
from typing import NamedTuple


ROOT = Path(__file__).resolve().parents[1]
STUDY = Path("study/element-memoization/experiments")


class Case(NamedTuple):
    script: str
    log: str
    args: tuple[str, ...]

    def command(self):
        return ["-B", "-X", "utf8", (STUDY / self.script).as_posix(), *self.args]


def case(script, *args, log=None):
    return Case(script + ".py", (log or script) + ".log", args)


# Explicit cases, not a glob: a deleted script or log must fail the check.
BASE = (
    case("E1/zero-probe-convex-discovery-20261124"),
    case("E2/e2-loop-branch-discovery-20261124"),
    case("E2/e2-first-use-accounting-20261226"),
    case("E3/e3-element-merge-and-schedulability-20261125"),
    case("E4/redirect-reclaim-check-20261126"),
    case("E4/plan-reuse-delivery-20261127", log="E4/plan-reuse-delivery-rerun-20261128"),
    case("E5/e5-schedule-gated-delivery-timeline-20261127"),
    case("E5/e5-payload-inflight-check-20261127"),
    case("E6/e6-push-pull-race-interleaving-20261127"),
    case("admission/check"),
    case("section4/check", "--mixed", log="section4/mixed"),
    case("section4/check", "--compare", log="section4/compare"),
    case("section4/check", log="section4/random"),
    case("section4/grouped"),
    case("section4/positions"),
    case("section4/construction"),
    case("section4/representation"),
    case("section4/consumption"),
    case("section4/scaling"),
    case("section4/finite/single"),
    case("section4/finite/verify"),
    case("section4/finite/memory"),
)
EXTRA = {
    "with-reuse-online": (case("section4/reuse"), case("section4/online"),
                          case("section4/branch_candidate")),
    "with-section6": (case("section6/check"),),
    "with-m9-counts": (case("M9-accounting/current", "--counts-only", log="M9-accounting/counts"),),
}


def first_difference(expected, actual):
    # Keep trailing spaces, blank lines and a missing final newline significant.
    def display(value):
        return "<EOF>" if value is None else repr(value.decode("utf-8", "backslashreplace"))

    left, right = (data.replace(b"\r\n", b"\n").splitlines(keepends=True)
                   for data in (expected, actual))
    for line, (a, b) in enumerate(zip_longest(left, right), 1):
        if a != b:
            return f"line {line}\n  expected {display(a)}\n  actual   {display(b)}"
    return None


def check(item):
    script = STUDY / item.script
    log = STUDY / item.log
    try:
        expected = (ROOT / log).read_bytes()
        if not (ROOT / script).is_file():
            return f"missing script: {script}"
        run = subprocess.run([sys.executable, *item.command()], cwd=ROOT, capture_output=True,
                             env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except OSError as error:
        return str(error)
    if run.returncode:
        detail = (run.stderr or run.stdout).decode("utf-8", "backslashreplace")
        return f"exit {run.returncode}\n{detail}"
    return first_difference(expected, run.stdout)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1),
                        help="maximum concurrent experiments (default: up to 4)")
    for name, items in EXTRA.items():
        parser.add_argument("--" + name, action="store_true",
                            help="also require " + ", ".join(item.log for item in items))
    options = parser.parse_args(argv)
    if not __debug__:
        parser.error("assertions required: run without -O or PYTHONOPTIMIZE")
    if options.jobs < 1:
        parser.error("--jobs must be positive")

    cases = list(BASE)
    for name, items in EXTRA.items():
        if getattr(options, name.replace("-", "_")):
            cases.extend(items)
        else:
            print("Not selected:", "--" + name)

    failures = 0
    with ThreadPoolExecutor(max_workers=options.jobs) as pool:
        for item, error in zip(cases, pool.map(check, cases)):
            if error is None:
                print("PASS", item.log, flush=True)
            else:
                failures += 1
                print(f"FAIL {STUDY.as_posix()}/{item.log}: {error}", file=sys.stderr)
                print("  rerun from repository root:", Path(sys.executable).name,
                      *item.command(), file=sys.stderr)
    print(f"Study: {len(cases) - failures}/{len(cases)} matched")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
