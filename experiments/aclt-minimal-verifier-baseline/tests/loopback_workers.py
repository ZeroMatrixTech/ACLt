# SPDX-License-Identifier: Apache-2.0
"""Shared TCP worker harness for the C2 and deployment comparisons."""
from contextlib import contextmanager
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

from baseline import ROOT
import general_vm
import guest_multivm

ROLES = ("A", "B", "C", "D")
WORKERS = ROLES[1:]


def free_ports(count):
    listeners = [socket.create_server(("127.0.0.1", 0)) for _ in range(count)]
    try:
        return [listener.getsockname()[1] for listener in listeners]
    finally:
        for listener in listeners:
            listener.close()


@contextmanager
def loopback_workers(base, executor, *, injection=""):
    """Run the guest service on three local processes with a coordinator-only A."""
    roots = {role: base / role for role in ROLES}
    for root in roots.values():
        root.mkdir(parents=True)
    ports = dict(zip(WORKERS, free_ports(len(WORKERS))))
    environment = dict(os.environ, PYTHONPATH=str(ROOT))

    def start_worker(role):
        return subprocess.Popen(
            [sys.executable, "-B", "-c",
             "import sys; from pathlib import Path; from general_vm import Injection, serve; "
             "serve(sys.argv[1], int(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]), "
             "drop_first_b=False, inject=Injection.parse(sys.argv[5]), address='127.0.0.1', peer='127.0.0.1')",
             role, str(ports[role]), str(executor), str(roots[role]), injection],
            cwd=Path(general_vm.__file__).parent, env=environment)

    def connect(owner):
        deadline = time.monotonic() + 30
        while True:
            try:
                connection = socket.create_connection(("127.0.0.1", ports[owner]), timeout=5)
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
            else:
                connection.settimeout(30)
                return connection

    dispatch = guest_multivm.C1Dispatch(connect, roots["A"], "A")
    workers = []
    try:
        for role in WORKERS:
            workers.append(start_worker(role))
        yield roots, dispatch
        for role in WORKERS:
            dispatch.stop(role)
        codes = [worker.wait(30) for worker in workers]
    finally:
        for worker in workers:
            if worker.poll() is None:
                worker.kill()
                worker.wait()
    if codes != [0, 0, 0]:
        raise RuntimeError(f"workers failed: {codes}")
