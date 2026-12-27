# SPDX-License-Identifier: Apache-2.0
"""New paired runs. Log only the downstream part that is common to equal routes."""

from pathlib import Path
import sys

import _tail_source
from action_streams import sources
from action_table import Actions
from prep_compare import Audit, build, execute, fresh, outcome

FIELDS = "plain starts after other control wide replace unit static early".split()


def replay(groups):
    compiled = build()
    audit = Audit(Path(_tail_source.__file__).parent)
    print("first n depth hits path", *FIELDS)
    for inputs in groups:
        shared = Actions("span")
        for b in inputs:
            ref = fresh(b.count, b.bits, b.shape)
            chosen = shared.prepare(b.count, b.bits, b.shape)
            assert outcome(chosen) == outcome(ref)
            # Charge setup later at the actual batch width. Split only
            # identical downstream work into disjoint 128-item intervals.
            for i in range(b.first, b.first + b.count, 128):
                part = b._replace(first=i, count=128)
                assert outcome(fresh(128, b.bits, b.shape)) == outcome(ref)
                if ref.path == "dispatch":
                    assert ref.gate.summary == (len(b.bits), sum(b.bits))
                c = execute(compiled, audit, part, ref, chosen)
                print(i, part.count, b.shape[0], sum(b.bits), ref.path,
                      *(c[k] for k in FIELDS), flush=True)
        shared.close()


def work(j, extra):
    replay(sources(j, extra))


if __name__ == "__main__":
    if (not __debug__ or len(sys.argv) < 2 or sys.argv[1] not in ("single", "tall")
            or sys.argv[2:] not in ([], ["--reserve"])):
        sys.exit("python3 -B action_work.py single|tall [--reserve]")
    work(1 if sys.argv[1] == "single" else 3, "--reserve" in sys.argv)
