# SPDX-License-Identifier: Apache-2.0
"""Two local retention locations. The independent current evidence is a test premise."""
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import runpy
import sqlite3
import tempfile

from tools.verification_profile import codec as c


base = runpy.run_path(str(Path(__file__).with_name('rebuild_entry_trial.py')))
Archive, RecoveryTrial = base['Archive'], base['RecoveryTrial']


@dataclass(frozen=True)
class Review:
    status: str
    missing: tuple = ()
    conflicts: tuple = ()


def compare(copies, inventory):
    """Compare by generation; never select a winner from incompatible observations."""
    expected = None if inventory is None else dict(enumerate(inventory, 1))
    seen = {}
    conflicts = set()
    extra = False
    for copy in copies:
        if copy is None:
            continue
        for g, raw in copy.items():
            if seen.setdefault(g, raw) != raw:
                conflicts.add(g)
            if expected is not None:
                if g not in expected:
                    extra = True
                elif expected[g] != raw:
                    conflicts.add(g)
    if conflicts:
        return Review('CONFLICT', conflicts=tuple(sorted(conflicts)))
    if expected is None or extra:
        return Review('UNVERIFIED')
    missing = tuple((index, tuple(g for g in expected if not copy or g not in copy))
                    for index, copy in enumerate(copies, 1) if copy is None or len(copy) < len(expected))
    return Review('MISSING' if missing else 'MATCH', missing)


class Pair:
    """The original locations remain available for inspection after a repair."""
    def __init__(self, origin, owner, locations, *, selected=None, create=False,
                 witness=None, hook=lambda point: None):
        self.origin = origin
        self.owner = str(Path(owner).resolve())
        self.locations = tuple(Path(p).resolve() for p in locations)
        self.paths = self.locations if selected is None else tuple(Path(p).resolve() for p in selected)
        self.hook = hook
        self.witness = witness
        c.need(len(self.locations) == len(self.paths) == 2, 'two test locations')
        self.original_layout = self._layout(self.locations)
        self.layout = self._layout(self.paths)
        self._distinct()
        if create:
            for i, path in enumerate(self.paths):
                Archive(path, create_for=self._scope(i))

    def _layout(self, paths):
        return c.encode(dict(origin=self.origin, owner=self.owner, locations=list(map(str, self.locations)),
                             selected=list(map(str, paths))))

    def _scope(self, i):
        return c.encode(dict(layout=self.original_layout, position=i+1))

    def _distinct(self):
        paths = self.locations if self.paths == self.locations else self.locations + self.paths
        c.need(len(set(paths)) == len(paths), 'duplicate location')
        files = [p.stat() for p in paths if p.exists()]
        c.need(len({(s.st_dev, s.st_ino) for s in files}) == len(files), 'same retention file')

    @contextmanager
    def _inspect(self, paths):
        self._distinct()
        with ExitStack() as locks:
            copies = []
            for i, path in enumerate(paths):
                if not path.exists():
                    copies.append(None)
                    continue
                db = locks.enter_context(closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True,
                                                                 isolation_level=None)))
                db.execute('BEGIN IMMEDIATE')
                c.need(db.execute('SELECT origin FROM scope').fetchall() == [(self._scope(i),)],
                       'wrong retention scope')
                rows = db.execute('SELECT g,proposal FROM proposals ORDER BY g').fetchall()
                c.need(all(c.uint(g) and type(raw) is bytes for g, raw in rows), 'invalid retained row')
                copies.append(dict(rows))
            yield copies

    def review(self, evidence):
        self._scope_check(evidence)
        with self._inspect(self.paths) as copies:
            return compare(copies, evidence.inventory)

    def _scope_check(self, evidence):
        c.need(evidence.origin == self.origin and evidence.layout == self.layout, 'wrong retention evidence')

    def _expected(self):
        c.need(self.witness is not None, 'no independent retention basis')
        rows = self.witness.inventory(self.original_layout)
        c.need(type(rows) is tuple, 'no current retention basis')
        return rows

    def observed(self, origin):
        # Recovery can import a pending intent, but missing copies still block dispatch.
        c.need(origin == self.origin, 'wrong origin')
        with ExitStack() as locks:
            copies = locks.enter_context(self._inspect(self.locations))
            if self.paths != self.locations:
                copies = copies + locks.enter_context(self._inspect(self.paths))
            expected = self._expected()
            c.need(compare(copies, expected).status in ('MATCH', 'MISSING'), 'retention conflict or unknown')
            return expected

    @contextmanager
    def locked(self, origin):
        c.need(origin == self.origin, 'wrong origin')
        with ExitStack() as locks:
            originals = None
            if self.paths != self.locations:
                originals = locks.enter_context(self._inspect(self.locations))
            copies = locks.enter_context(self._inspect(self.paths))
            c.need(all(copy is not None for copy in copies), 'missing retention location')
            rows = self._expected()
            c.need(compare(copies, rows).status == 'MATCH', 'retention mismatch or gap')
            if originals is not None:
                c.need(compare(originals, rows).status in ('MATCH', 'MISSING'), 'original retention conflict')
            yield None, rows

    def record(self, origin, generation, proposal):
        c.need(origin == self.origin, 'wrong origin')
        # The harness retains the intended sequence independently of either copy.
        self.witness.observe(self.original_layout, generation, proposal)
        for i, path in enumerate(self.paths):
            Archive(path).record(self._scope(i), generation, proposal)
            self.hook('COPY_' + str(i+1))
        with self.locked(origin) as (_, rows):
            c.need(len(rows) == generation and rows[-1] == proposal, 'retention write mismatch')

    def repair(self, folder, backend, config, initial, reference, evidence, *, current):
        """After retirement only. Independently validate the full inventory before copying it."""
        self._scope_check(evidence)
        c.need(self.paths == self.locations and evidence.inventory is not None, 'coverage required')
        folder = Path(folder).absolute()
        c.need(not os.path.lexists(folder), 'destination exists')
        with tempfile.TemporaryDirectory(dir=folder.parent) as scratch:
            candidate = RecoveryTrial(Path(scratch)/'check', backend, config, initial,
                                      create=True, replacement=True)
            with candidate._locked() as (db, log), self._inspect(self.locations) as copies, ExitStack() as locks:
                evidence.check(candidate, log, reference)
                c.need(log.active_entry is None and log.retention == self.layout
                       and tuple(log.records) == evidence.journal, 'not at retired position')
                review = compare(copies, evidence.inventory)
                c.need(review.status == 'MISSING', 'repair refused: ' + review.status)
                c.need(evidence.inventory == self._expected(), 'different witnessed inventory')
                candidate._check(db, log, reference, rebuilding=True, inventory=evidence.inventory)
                authority = backend.authority(log)
                if authority is None:
                    c.need(callable(current) and current() == evidence, 'no independent current inventory')
                else:
                    locks.enter_context(authority.guard('REPAIR', evidence))
                # Exclusive directory creation. A partial set never qualifies for handover.
                folder.mkdir(mode=0o700)
                replacement = Pair(self.origin, self.owner, self.locations,
                                   selected=(folder/'first.db', folder/'second.db'), create=True, witness=self.witness)
                for i, path in enumerate(replacement.paths):
                    for g, raw in enumerate(evidence.inventory, 1):
                        Archive(path).record(self._scope(i), g, raw)
                with replacement._inspect(replacement.paths) as repaired:
                    c.need(compare(repaired, evidence.inventory).status == 'MATCH', 'repair incomplete')
        return replacement
