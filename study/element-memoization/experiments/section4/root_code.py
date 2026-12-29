# SPDX-License-Identifier: Apache-2.0
"""Replay the three consumer loops from this build on observed successful draws."""

from functools import cache
from pathlib import Path
import sys

from native_build import build, instructions

VARIANTS = {"native": (), "root": ("-DROOT_ARMS",), "flat": ("-DCOMBINED",),
            "fused": ("-DROOT_ARMS", "-DCOMBINED"),
            "tail": ("-DROOT_ARMS", "-DCOMBINED", "-DTAIL_KIND")}


def cost(size, op):
    # Same scalar/word convention as the native comparison. Extra return
    # address transfers and memory operands are not single register ops.
    name = op.split()[0]
    if name in ("call", "ret"):
        return 3
    if name in ("push", "pop"):
        return 2
    if " PTR " in op:
        return {"mov": 2, "movsxd": 2, "cmp": 3, "dec": 5}[name]
    return 1


def signature(code):
    return [(n, op.split()[0], " PTR " in op) for n, op in code]


def block(code, start, stop):
    return sum(cost(n, op) for n, op in code[start:stop])


def helpers(old, new, kind, leaf, leaves, ops, block=block):
    """Difference outside the consumer, by executed basic blocks. See ROOT.md."""
    # ops is the number of operation children of the root. All actual
    # non-root operations join once. Direct leaves bypass next_leaf.
    direct = 2 - ops
    joins = leaves - 2
    nested = leaves - direct
    # pick, push, PyTuple_New and refcount paths have the same arguments
    # and multiplicities. Exclude the common conditional INCREF body.
    a = lambda i, j: block(old, i, j)
    b = lambda i, j: block(new, i, j)
    before = ((leaves + 1) * (a(0, 9) + a(65, 69))
              + (leaves + joins + 1) * a(9, 11) + (joins + 1) * a(11, 13)
              + joins * (a(13, 17) + a(19, 32)) + a(64, 65)
              + leaves * (a(46, 60) + a(62, 64)))
    after = ((nested + ops) * (b(0, 9) + b(66, 70))
             + (nested + joins) * b(9, 11)
             + joins * (b(11, 15) + b(17, 33)) + ops * b(33, 35)
             + nested * (b(49, 63) + b(65, 66)))
    # Both top-level draws moved out of the depth loop. The remaining
    # kind decisions, pushes and depth checks are identical.
    assert signature(old[32:46]) == signature(new[35:49])
    before += 2 * (a(43, 46) + a(32, 38)) + ops * a(38, 43)
    after += 2 * (block(kind, 0, 7) + block(kind, 13, 15)) + ops * block(kind, 7, 13)
    after += direct * (block(leaf, 0, 16) + block(leaf, 18, 20) + block(leaf, 21, 23))
    return after - before


def loop(code, events, unit=False):
    """Follow objdump targets. All helper results and control labels are checked."""
    # objdump labels use offsets relative to the function. Fall through
    # using the actual encoded instruction lengths, including near branches.
    ip = value = fee = wide = 0
    z = sign = overflow = False
    calls = iter(events)
    for _ in range(2048):
        size, op = code[ip]
        name, _, arg = op.partition(" ")
        fee += 1 if unit else cost(size, op)
        ip += size
        if name.startswith("j"):
            wide += size > 2
            take = {"jmp": True, "je": z, "jne": not z, "js": sign,
                    "jns": not sign, "jo": overflow}[name]
            if take:
                ip = int(arg.split("+")[-1].rstrip(">"), 16)
        elif name == "call":
            target, value = next(calls)
            assert arg.endswith("<" + target + ">")
        elif name == "test":
            assert arg == "eax,eax"
            z, sign = value == 0, value < 0
        elif name == "cmp":
            if arg == "al,0x1":
                assert value in (-128, 0, 1)
                z, overflow = value == 1, value == -128
            else:
                assert arg == "eax,0xffffff80"
                z = value == -128
        elif name in ("inc", "dec"):
            assert arg == "eax"
            value += 1 if name == "inc" else -1
            z = value == 0
        elif name == "mov" and arg.startswith("eax,"):
            value = int(arg[4:], 16)
        elif name == "xor":
            assert arg == "eax,eax"
            value = 0
        elif name == "setne":
            value = int(not z)
        elif name == "add":
            assert arg == "eax,eax"
            value *= 2
        elif name == "ret":
            assert next(calls, None) is None
            return value, fee, wide
        else:
            assert op in ("endbr64", "push rbx", "pop rbx", "mov rbx,rdi",
                          "mov rdi,rbx", "movzx eax,al"), op
    raise AssertionError("unexpected control path")


def program(code):
    result, offset = {}, 0
    for size, op in code:
        result[offset] = size, op
        offset += size
    return result


def events(child):
    if len(child) == 1:
        return [("child_kind", 0), ("direct_leaf", int(child))]
    return ([("child_kind", 1)] + [("next_leaf", int(x)) for x in child]
            + [("next_leaf", -128)])


class Audit:
    def __init__(self, path):
        def read(name, fn):
            return list(instructions(path / ("_" + name + "_source.so"), fn))

        self.code = {(name, fn): program(read(name, fn)) for name in ("root", "fused", "tail")
                     for fn in ("ordinary", "watch", "require_both")}
        self.old = program(read("native", "ordinary"))
        self.blocks = (read("native", "next_leaf"), read("root", "next_leaf"),
                       read("root", "child_kind"), read("root", "direct_leaf"))
        assert [len(x) for x in self.blocks] == [69, 70, 15, 23]
        for fn in ("ordinary", "child_kind", "direct_leaf", "next_leaf"):
            assert signature(read("root", fn)) == signature(read("fused", fn))
        for fn in ("direct_leaf", "next_leaf"):
            assert signature(read("fused", fn)) == signature(read("tail", fn))
        self.tail = read("tail", "child_kind")
        assert [op.split()[0] for _, op in self.tail] == (
            "push mov mov mov call test js mov je mov pop jmp mov pop ret".split())
        assert self.tail[11][0] == 5 and self.tail[11][1].endswith("<push>")
        for fn in ("generate", "push", "pick.isra.0", "raw", "both", "single"):
            assert len({tuple(signature(read(name, fn))) for name in VARIANTS}) == 1, fn
        for fn in ("next_leaf", "next_both"):
            assert signature(read("native", fn)) == signature(read("flat", fn))
        for fn, targets in (("watch", ["next_leaf", "next_leaf"]),
                            ("require_both", ["next_both", "next_leaf"])):
            steps = read("flat", fn)
            assert [op.split()[0] for _, op in steps] == (
                "endbr64 push mov mov call cmp jo jne jmp add jmp mov call test jns sub pop ret".split())
            assert [op.split("<")[1][:-1] for _, op in steps if op.startswith("call")] == targets

    def tail_change(self, ops, block=block):
        # The original call/ret surrounds push. The tail jump reuses
        # child_kind's return address. push's own body and ret are common.
        kind = self.blocks[2]
        before = 2 * (block(kind, 0, 7) + block(kind, 13, 15)) + ops * block(kind, 7, 13)
        after = (2 * block(self.tail, 0, 9) + ops * block(self.tail, 9, 12)
                 + (2 - ops) * block(self.tail, 13, 15))
        return after - before

    def unit_moves(self):
        """Recount one per instruction for every possible pair of child sizes."""
        def count(rows, i, j):
            return len(rows[i:j])

        result = {}
        for left in range(1, 17):
            for right in range(1, 17):
                n = left + right
                ops = int(left > 1) + int(right > 1)
                old = [("next_leaf", 0)] * n + [("next_leaf", -1)]
                steps = events("0" * left) + events("0" * right)
                raw = loop(self.code["root", "ordinary"], steps, unit=True)[1]
                before = loop(self.old, old, unit=True)[1]
                delta = (raw - before + helpers(*self.blocks, n, ops, count)
                         + self.tail_change(ops, count))
                assert result.setdefault(ops, delta) == delta
        return [result[i] for i in range(3)]

    @cache
    def prices(self, both, a, b):
        # Only the position of the first i matters in each child.
        stream = events(a) + events(b)
        fn = "require_both" if both else "watch"
        zero, base, width = loop(self.code["root", "ordinary"], stream)
        assert zero == width == 0
        exit1, fee, long1 = loop(self.code["root", fn], stream)
        exit2, fused, long2 = loop(self.code["fused", fn], stream)
        tail = [(name, 1-k if name == "child_kind" else k) for name, k in stream]
        assert loop(self.code["tail", "ordinary"], tail) == (0, base, 0)
        assert loop(self.code["tail", fn], tail) == (exit2, fused, long2)
        expected = 0
        if "1" not in a + b:
            if min(len(a), len(b)) > 1:
                expected = 1
            elif not both:
                expected = 2 if len(a) > 1 else 3 if len(b) > 1 else 0
        assert exit1 == exit2 == expected
        leaves, ops = len(a) + len(b), int(len(a) > 1) + int(len(b) > 1)
        old = [("next_leaf", int(x)) for x in a + b] + [("next_leaf", -1)]
        assert len(stream) - len(old) == 1 + ops
        baseline = loop(self.old, old)
        assert baseline[0] == 0
        change = base - baseline[1] + helpers(*self.blocks, leaves, ops)
        return fee - base, fused - base, long1, long2, change, 1 + ops


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        sys.exit("python3 -B root_code.py OUTDIR")
    output = Path(sys.argv[1])
    for name, flags in VARIANTS.items():
        build(output, name, flags)
    Audit(output)
    for name in VARIANTS:
        for fn in ("ordinary", "watch", "require_both", "next_leaf", "next_both",
                   "child_kind", "direct_leaf"):
            rows = list(instructions(output / ("_" + name + "_source.so"), fn))
            if rows:
                print(name, fn, len(rows), "bytes", sum(n for n, _ in rows))
                # Omit repeated helpers, the previous build is in native-code.log.
                if (name == "native" or (name == "flat" and fn.startswith("next_"))
                        or (name in ("fused", "tail") and fn in ("direct_leaf", "next_leaf"))
                        or (name == "fused" and fn in ("ordinary", "child_kind"))):
                    continue
                for i, (n, op) in enumerate(rows):
                    print(i, n, op)
