# SPDX-License-Identifier: Apache-2.0
"""C2: stop exactly after a coordinator crash at a persistence boundary.

A restarted coordinator reads the durable journal and the frames it retained, names the
boundary it finds, and stops.  It dispatches nothing, appends nothing and publishes
nothing: a safe stop is reported as a stop, never as a recovery.
"""

import json
import os
from pathlib import Path
import signal
import sys
import traceback

from general_job import Journal, persist
from general_vm import append_record, read_lines, replay, split_observations, wire_name
from tools.verification_profile import codec as c

# Requested crash point -> the boundary a restarted coordinator has to name.
BOUNDARIES = {
    "reserve": "RESERVED_NOT_SENT",
    "solved": "SOLVED_NOT_RECORDED",
    "answer": "ANSWERED_NOT_VERIFIED",
    "accept": "ACCEPT_COMMITTED",
    "publish": "PUBLISHED_NOT_DELIVERED",
}
COMMITTED = {"reserve": "RESERVE", "answer": "ANSWER", "accept": "ACCEPT", "publish": "PUBLISH"}
SAFE_STOP = "SAFE_STOP"
SAFE_STOP_EXIT = 78


class CrashPoint:
    """Kill the coordinating process at one boundary, after recording the ledger it leaves."""

    def __init__(self, boundary, output, *, slot=0, attempt=1):
        c.need(boundary in BOUNDARIES, "unknown crash boundary")
        self.boundary = boundary
        self.output = Path(output)
        self.slot = slot
        self.attempt = attempt

    def targets(self, fields):
        return (fields.get("slot"), fields.get("attempt")) == (self.slot, self.attempt)

    def before(self, kind, fields, journal):
        """The reply reached the coordinator, but its ANSWER is not durable yet."""
        if self.boundary == "solved" and kind == "ANSWER" and self.targets(fields):
            self.crash(journal)

    def after(self, kind, fields, journal):
        """The event is durable, but the write has not returned to its caller."""
        if COMMITTED.get(self.boundary) == kind and (kind == "PUBLISH" or self.targets(fields)):
            self.crash(journal)

    def crash(self, journal):
        persist(self.output / "crash_journal.cbor", journal.path.read_bytes())
        append_record(self.output / "crash.jsonl", dict(
            event="crash", boundary=self.boundary, slot=self.slot, attempt=self.attempt,
            journal_events=len(journal.events), merge_ns=journal.merge_ns,
            dispatch_records=len(read_lines(self.output / "dispatch.jsonl"))))
        os.kill(os.getpid(), signal.SIGKILL)


class CrashJournal(Journal):
    """The ordinary journal with one crash point around its durable writes."""

    def __init__(self, job, path, events=(), *, source=None, crash):
        super().__init__(job, path, events, source=source)
        self.crash = crash

    def add(self, kind, **fields):
        self.crash.before(kind, fields, self)
        result = super().add(kind, **fields)
        self.crash.after(kind, fields, self)
        return result


def _exchange_state(root, raw, unsent, unknown, received):
    """Name what the retained frames of one frozen request show about its exchange.

    The coordinator makes the request frame durable before sending and the response frame
    durable before recording it, so a missing request frame means nothing was sent.  A
    request frame alone does not show whether the peer received or executed it.
    """
    name = wire_name(raw)
    request, response = root / f"{name}-request.cbor", root / f"{name}-response.cbor"
    if not request.exists():
        c.need(not response.exists(), "a retained reply has no request")
        return unsent
    c.need(request.read_bytes() == raw, "retained request differs from the frozen request")
    return received if response.exists() else unknown


def inspect(job, root):
    """Replay one coordinator directory and name the boundary at which it stopped."""
    root = Path(root)
    path = root / "journal.cbor"
    journal = Journal(job, path, c.decode(path.read_bytes()) if path.exists() else ())
    last = journal.events[-1] if journal.events else {}
    unfinished = [(key, attempt) for key, attempt in journal.attempts.items()
                  if attempt["state"] in ("RESERVED", "ANSWER")]
    c.need(len(unfinished) <= 1, "one coordinator left more than one unfinished attempt")
    publication = root / "publication.cbor"
    c.need(journal.final is not None or not publication.exists(), "output delivered without a commit")
    slot = attempt = None
    if unfinished:
        (slot, attempt), entry = unfinished[0]
        ledger = entry["state"]
        if ledger == "RESERVED":
            boundary = _exchange_state(root, entry["request"], "RESERVED_NOT_SENT",
                                       "SOLVE_OUTCOME_UNKNOWN", "SOLVED_NOT_RECORDED")
        else:
            # The serving boot of a VERIFY request is not in the ledger before ACCEPT.
            retained = root / f"{journal.epoch}-{slot}-{attempt}-VERIFY-request.cbor"
            boot = c.decode(retained.read_bytes()).get("boot") if retained.exists() else None
            raw = journal.frame(slot, attempt, "VERIFY", entry["answer"], boot=boot)
            boundary = _exchange_state(root, raw, "ANSWERED_NOT_VERIFIED",
                                       "VERIFY_OUTCOME_UNKNOWN", "VERIFIED_NOT_RECORDED")
    elif journal.final is not None:
        ledger = "PUBLISHED"
        boundary = "PUBLISHED_NOT_DELIVERED"
        if publication.exists():
            c.need(publication.read_bytes() == c.encode(journal.final), "delivered output differs")
            boundary = "PUBLISHED_AND_DELIVERED"
    else:
        ledger = "QUIESCENT"
        boundary = f"{last['kind']}_COMMITTED" if last else "NOT_STARTED"
        slot, attempt = last.get("slot"), last.get("attempt")
    try:
        Journal(job, path, [*journal.events, dict(kind="HANDOFF", epoch=journal.epoch + 1)])
    except c.CodecError as error:
        handoff = dict(admissible=False, reason=str(error))
    else:
        # The existing handoff rule would admit a successor here.  C2 only stops.
        handoff = dict(admissible=True, reason=None)
    return dict(status=SAFE_STOP, boundary=boundary, ledger_state=ledger, slot=slot, attempt=attempt,
                last_event=last.get("kind"), journal_events=len(journal.events),
                charged=journal.charged, reserved=journal.reserved,
                accepted=sorted(journal.accepted), committed=journal.final is not None,
                delivered=publication.exists(), handoff=handoff, resumed=False)


def _process(action):
    """Run one action in its own process and return its exit code or negative signal."""
    sys.stdout.flush()
    sys.stderr.flush()
    child = os.fork()
    if child == 0:
        code = 1
        try:
            code = action()
        except BaseException:
            traceback.print_exc()
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(code)
    return os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])


def supervise(job, output, coordinate):
    """Let a coordinating process die at its crash point, then restart it once.

    The restarted process shares nothing with the dead one except the files on disk.
    """
    output = Path(output)

    def doomed():
        coordinate()
        return 1

    def restarted():
        stop = inspect(job, output)
        persist(output / "stop.json", (json.dumps(stop, indent=2) + "\n").encode())
        return SAFE_STOP_EXIT

    status = _process(doomed)
    crashes = read_lines(output / "crash.jsonl")
    if status != -signal.SIGKILL or len(crashes) != 1:
        raise RuntimeError(f"coordinator did not die at its crash point: status {status}")
    restart = _process(restarted)
    if restart != SAFE_STOP_EXIT:
        raise RuntimeError(f"restarted coordinator did not stop safely: status {restart}")
    return dict(crashes[0], coordinator_status=status, restart_status=restart)


def check(job, roots, executor, boundary):
    """Check one crashed and restarted run from the retained evidence of every role."""
    c.need(boundary in BOUNDARIES, "unknown crash boundary")
    journal = replay(job, roots, executor, in_flight=True)
    root = Path(roots["A"])
    crashes = read_lines(root / "crash.jsonl")
    c.need(len(crashes) == 1 and crashes[0]["boundary"] == boundary, "wrong crash record")
    crash = crashes[0]
    target = crash["slot"], crash["attempt"]

    c.need((root / "crash_journal.cbor").read_bytes() == (root / "journal.cbor").read_bytes(),
           "the restart changed the durable journal")
    stop = json.loads((root / "stop.json").read_bytes())
    c.need(stop == inspect(job, root), "the recorded stop differs from the retained evidence")
    c.need(stop["boundary"] == BOUNDARIES[boundary], "the restart named another boundary")
    c.need(boundary == "publish" or (stop["slot"], stop["attempt"]) == target,
           "the restart named another attempt")
    c.need(not (root / "publication.cbor").exists(), "a stopped run delivered an output")

    # The dead coordinator wrote every activation; the supervisor only stops the workers.
    dispatches = read_lines(root / "dispatch.jsonl")
    c.need(all(row["event"] == "stop" for row in dispatches[crash["dispatch_records"]:]),
           "something was dispatched after the crash")
    fields = ("epoch", "boot")
    sent = {row["sequence"]: (row["role"], *(row[field] for field in fields))
            for row in dispatches if row["event"] == "activation"}
    received = {}
    begins, ends = [], []
    for role in roots:
        if role == "A":
            continue
        c.need(not read_lines(Path(roots[role]) / "rejections.jsonl"), "a worker refused a request")
        for row in read_lines(Path(roots[role]) / "activations.jsonl"):
            c.need(row["accepted"] and row["dispatch"] not in received, "unexpected activation")
            received[row["dispatch"]] = (role, *(row[field] for field in fields))
        for row in read_lines(Path(roots[role]) / "executions.jsonl"):
            key = (role, row["boot"], row["execution_id"], row["slot"], row["attempt"], row["action"])
            (begins if row["event"] == "execute-begin" else ends).append(key)
    c.need(sent == received, "worker activations differ from the coordinator's dispatches")

    # Exactly the requests that the ledger implies were executed, each of them once.
    execution = job.execution_id.hex()
    expected = []
    for event in journal.events:
        if event["kind"] not in ("RESERVE", "ACCEPT"):
            continue
        solve = event["kind"] == "RESERVE"
        if solve and boundary == "reserve" and (event["slot"], event["attempt"]) == target:
            continue
        expected.append((event["worker" if solve else "verifier"], event["boot"].hex(), execution,
                         event["slot"], event["attempt"], "SOLVE" if solve else "VERIFY"))
    c.need(sorted(begins) == sorted(expected) == sorted(ends),
           "executions differ from the ones the ledger implies")

    # Accepted work is charged once at its measured use; only an unfinished attempt is reserved.
    used = sum(c.uint(entry["outcome"]["gas_used"]) for entry in journal.attempts.values()
               if entry["state"] == "ACCEPTED")
    unfinished = boundary in ("reserve", "solved", "answer")
    c.need(journal.charged == used and journal.reserved == (job.caps[target[0]] if unfinished else 0),
           "the ledger lost or repeated a charge")
    c.need(set(journal.accepted) - {target[0]}, "no earlier accepted result was at risk")
    c.need((target[0] in journal.accepted) != unfinished, "the target slot has the wrong disposition")
    c.need((journal.final is not None) == (boundary == "publish"), "unexpected publication commit")
    guest = json.loads((root / "guest.json").read_bytes())
    c.need(guest["general_status"] == SAFE_STOP, "the stop was reported as another status")
    return dict(crash=crash, stop=stop, **split_observations(roots, journal),
                merge_ns=crash["merge_ns"])
