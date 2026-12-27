# SPDX-License-Identifier: Apache-2.0
"""Content compared by the Monte Carlo replay and cross-run checks.

Only known record fields are projected. Opaque bytes (including artifacts, inputs
and outcomes) stay byte-exact. No record on disk is rewritten.
"""

from general_job import Journal, c


def environment(value):
    # Source revisions here are git commit pins. Keep the actual host settings.
    return {key: item for key, item in value.items()
            if key not in ("source_revision", "source_commit", "source_manifest_sha256",
                           "executor_sha256", "kernel_sha256", "initramfs_sha256",
                           "initial_initramfs_sha256")}


def _binary_records(row, *fields):
    """Keep the field and the 32-byte type constraint, discard the digest value."""
    c.need(type(row) is dict, "expected campaign map")
    for key in fields:
        if key in row:
            c.digest_bytes(row[key])
            row[key] = bytes(32)


def _execution(raw):
    value = c.decode(raw)
    _binary_records(value, "declaration_id", "plan_id")
    return c.encode(value)


def _frame(raw, *, response):
    value = c.decode(raw)
    if response:
        _binary_records(value, "request")
    else:
        _binary_records(value, "execution_id")
        if value.get("dependency") != b"":
            _binary_records(value, "dependency")
        question = c.decode(value["question"])
        _binary_records(question, "artifact_digest", "input_digest")
        value["question"] = c.encode(question)
    if "answer" in value:
        _binary_records(value["answer"], "question_id")
    return c.encode(value)


def _event(event):
    row = dict(event)
    if "execution" in row:
        row["execution"] = _execution(row["execution"])
    for key in ("request", "response"):
        if key in row:
            row[key] = _frame(row[key], response=key == "response")
    return row


def content(kind, raw):
    """Return canonical comparison bytes for a specific campaign record type."""
    if kind == "execution":
        return _execution(raw)
    if kind in ("request", "response"):
        return _frame(raw, response=kind == "response")
    if kind == "events":
        return c.encode([_event(event) for event in raw])
    value = c.decode(raw)
    c.need(type(value) is dict, "expected campaign map")
    if kind == "profile":
        if "job_sha256" in value:
            c.text(value["job_sha256"])
            value["job_sha256"] = ""
    elif kind == "job":
        # The plan's artifact table contains digest records. The outer bundle
        # contains the actual executable bytes and is compared in full.
        plan = c.decode(value["plan"])
        _binary_records(plan["artifacts"], *plan["artifacts"])
        value["plan"] = c.encode(plan)
        value["execution"] = _execution(value["execution"])
    elif kind == "result":
        _binary_records(value, "execution_id", "declaration_id", "plan_id",
                        "output_digest", "journal_digest")
        if "evidence" in value:
            c.need(type(value["evidence"]) is list, "expected acceptance evidence list")
            for digest in value["evidence"]:
                c.digest_bytes(digest)
            value["evidence"] = len(value["evidence"])
    elif kind == "fault":
        for row in value.get("injections", ()):
            c.need(type(row) is dict, "expected fault injection")
            for key in ("execution_id", "request_sha256", "response_sha256"):
                row.pop(key, None)
    elif kind == "schedule":
        if "environment" in value:
            value["environment"] = environment(value["environment"])
    else:
        raise ValueError(f"unknown campaign record {kind}")
    return c.encode(value)


class CampaignJournal(Journal):
    """Use the same field rules for replay and for comparing two campaigns."""

    @staticmethod
    def same_record(kind, left, right):
        if left is None or right is None:
            return False
        return content(kind, left) == content(kind, right)
