#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Apply a complete MAP test checkpoint to an isolated local projection."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.verification_profile.map_projection import apply_checkpoint


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--create', action='store_true', help='build a new file, never replace an existing one')
    for name in ('authorization-context', 'registration', 'assurance-profile', 'map-policy',
                 'map-log-basis', 'map-frontier'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        report = apply_checkpoint(args.database, create=args.create,
                                  context=args.authorization_context.read_text(encoding='utf-8'),
                                  registration=args.registration.read_bytes(),
                                  assurance=args.assurance_profile.read_bytes(),
                                  policy=args.map_policy.read_text(encoding='utf-8'),
                                  basis=args.map_log_basis.read_bytes(), frontier=args.map_frontier.read_bytes())
    except (UnicodeError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report['status'] in ('COMMITTED', 'REPLAY') else 1


if __name__ == '__main__':
    sys.exit(main())
