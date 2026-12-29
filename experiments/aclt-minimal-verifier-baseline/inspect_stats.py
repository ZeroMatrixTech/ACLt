# SPDX-License-Identifier: Apache-2.0
"""Inspect the fixed stats-int-v1 whole-task resource path without dispatching a job."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path

from baseline import QuestionRejected
from dualhost import fixture
from job import analyze_stats_root
from tools.verification_profile import codec


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, help="defaults to the published stats artifact")
    parser.add_argument("--input", type=Path, help="binary stats input, defaults to the five-value example")
    parser.add_argument("--gas-limit", type=int, required=True)
    parser.add_argument("--output-limit", type=int, required=True, help="bytes")
    parser.add_argument("--call-depth-limit", type=int, default=1)
    parser.add_argument("--memory-pages-limit", type=int, default=2)
    args = parser.parse_args(argv)
    limits = dict(gas_limit=args.gas_limit, output_limit=args.output_limit,
                  call_depth_limit=args.call_depth_limit, memory_pages_limit=args.memory_pages_limit)
    try:
        artifact, data, _ = fixture()
        if args.artifact is not None:
            artifact = args.artifact.read_bytes()
        if args.input is not None:
            data = args.input.read_bytes()
        resources = analyze_stats_root(artifact, data, limits)
    except QuestionRejected as error:
        print(json.dumps(dict(status="REJECTED", reason=str(error))))
        return 2
    except codec.CodecError as error:
        print(json.dumps(dict(status="OUT_OF_SCOPE", reason=str(error))))
        return 2
    except (OSError, MemoryError) as error:
        print(json.dumps(dict(status="HOST_FAULT", reason=type(error).__name__)))
        return 3
    if resources is None:
        print(json.dumps(dict(status="OUT_OF_SCOPE", reason="unsupported stats artifact")))
        return 2
    candidate = resources.candidate()
    print(json.dumps(dict(status="PREDICTION", limits=limits, **asdict(resources),
                          candidate_hex=None if candidate is None else candidate.hex())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
