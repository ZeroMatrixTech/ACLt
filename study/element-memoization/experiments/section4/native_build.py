# SPDX-License-Identifier: Apache-2.0
"""Build out of tree. Report the actual uninstrumented x86-64 control path."""

import resource
import subprocess
import sys
import sysconfig
from pathlib import Path


def build(out, variant='native', flags=()):
    def cpu():
        usage = resource.getrusage(resource.RUSAGE_CHILDREN)
        return usage.ru_utime + usage.ru_stime

    src = Path(__file__).with_name("native_source.c")
    out.mkdir(parents=True, exist_ok=True)
    print(subprocess.check_output(["cc", "--version"], text=True).splitlines()[0])
    for name in ("_" + variant + "_source", "_count_" + ("source" if variant == "native" else variant)):
        dest = out / (name + ".so")
        define = ["-DRECORD"] if name.startswith("_count_") else []
        t = cpu()
        subprocess.run(["cc", "-std=c11", "-Os", "-DNDEBUG", *flags, *define, "-fPIC",
                        "-Wall", "-Wextra", "-Werror", "-I" + sysconfig.get_path("include"),
                        "-shared", src, "-o", dest], check=True)
        print(name, "bytes", dest.stat().st_size, "build_cpu_ms", round(1000 * (cpu() - t), 2))


def instructions(filename, name):
    text = subprocess.check_output(["objdump", "-dw", "-Mintel", "--disassemble=" + name,
                                    filename], text=True)
    for line in text.splitlines():
        fields = line.split("\t")
        if len(fields) == 3:
            yield len(bytes.fromhex(fields[1])), " ".join(fields[2].split())


def audit(filename):
    # This is deliberately tied to the measured compiler/flags. Keep the
    # actual branches and targets visible for inspection on other builds.
    ops, code = {}, {}
    stubs = ("raw", "single", "both", "late")
    for name in (*stubs, "ordinary", "watch", "require_both", "late_both", "next_leaf", "next_both"):
        rows = code[name] = list(instructions(filename, name))
        assert rows, name
        ops[name] = [op.split()[0] for _, op in rows]
        jumps = [n for n, op in rows if op.startswith("j")]
        print(name, "bytes", sum(n for n, _ in rows), "jumps", *jumps)
        for size, op in rows:
            print(" ", size, op)
        if name in stubs:
            assert ops[name] == ["endbr64", "mov", "lea", "jmp"]
            assert rows[-1][1].endswith("<generate>") and jumps == [5]
        elif not name.startswith("next_"):
            assert max(jumps) == 2, name
    assert ops["ordinary"] == "endbr64 push mov mov call test jns inc pop ret".split()
    assert ops["watch"] == ops["require_both"] == (
        "endbr64 push mov mov call test js dec jne mov call test jns inc jmp add pop ret".split())
    assert ops["late_both"] == (
        "endbr64 push mov call cmp jne mov mov xor cmp jne mov cmp sete movzx pop ret".split())
    raw, checked = ops["next_leaf"], ops["next_both"]
    index = checked.index("cmove")
    assert checked[index-2:index+1] == ["cmp", "mov", "cmove"]
    assert checked[:index-2] + checked[index+1:] == raw
    # Match the ordinary operand instructions too. Relative targets move
    # with layout, but the jump widths and helper calls must still agree.
    other = code["next_both"]
    for a, b in zip(code["next_leaf"], other[:index-2] + other[index+1:], strict=True):
        if a[1].startswith("j"):
            assert a[0] == b[0]
        else:
            assert a == b, (a, b)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        sys.exit("python3 -B native_build.py OUTDIR")
    output = Path(sys.argv[1])
    build(output)
    audit(output / "_native_source.so")
