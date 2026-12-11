#!/usr/bin/env python3
"""Merge several Intel HEX files into one, ordered by absolute address.

Pure-Python, dependency-free replacement for `mergehex` on Linux/CI
(Nordic's `mergehex` ships only in the nRF Command Line Tools). The device
flash erases to 0xFF, so gaps between input regions are intentionally left
unprogrammed rather than filled.

Usage:
    python3 tools/merge_hex.py -o out.hex in1.hex in2.hex [in3.hex ...]

Overlapping bytes are an error unless the overlapping value is identical
(mirrors mergehex behaviour closely enough for our SD+BL+APP+settings merge).
"""
import argparse
import sys


def read_hex(path):
    """Return {absolute_address: byte} for one Intel HEX file."""
    mem = {}
    upper = 0
    with open(path, "r", encoding="ascii") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            if not line.startswith(":"):
                raise ValueError("%s:%d: not an Intel HEX record" % (path, lineno))
            try:
                rec = bytes.fromhex(line[1:])
            except ValueError:
                raise ValueError("%s:%d: invalid hex digits" % (path, lineno))
            if len(rec) < 5:
                raise ValueError("%s:%d: record too short" % (path, lineno))
            count = rec[0]
            addr = (rec[1] << 8) | rec[2]
            rtype = rec[3]
            data = rec[4:4 + count]
            if len(data) != count or len(rec) < 5 + count:
                raise ValueError("%s:%d: truncated data" % (path, lineno))
            chk = rec[4 + count]
            if (sum(rec[:4 + count]) + chk) & 0xFF != 0:
                raise ValueError("%s:%d: bad checksum" % (path, lineno))

            if rtype == 0x00:  # data
                base = upper + addr
                for i, b in enumerate(data):
                    a = base + i
                    if a in mem and mem[a] != b:
                        raise ValueError(
                            "%s: byte at 0x%X overlaps with a different value "
                            "(0x%02X vs 0x%02X)" % (path, a, mem[a], b))
                    mem[a] = b
            elif rtype == 0x01:  # end of file
                break
            elif rtype == 0x02:  # extended segment address
                upper = ((data[0] << 8) | data[1]) << 4
            elif rtype == 0x04:  # extended linear address
                upper = ((data[0] << 8) | data[1]) << 16
            elif rtype in (0x03, 0x05):
                pass  # start address records: ignored
            else:
                raise ValueError("%s:%d: unknown record type 0x%02X" % (path, lineno, rtype))
    return mem


def _record(addr, rtype, data):
    rec = bytes([len(data), (addr >> 8) & 0xFF, addr & 0xFF, rtype]) + data
    chk = (-sum(rec)) & 0xFF
    return ":" + (rec + bytes([chk])).hex().upper()


def write_hex(mem, path, reclen=16):
    addrs = sorted(mem)
    out = []
    upper = None
    i = 0
    n = len(addrs)
    while i < n:
        start = addrs[i]
        chunk = [start]
        j = i + 1
        # pack up to `reclen` contiguous bytes that stay inside one 64K page
        while (j < n and len(chunk) < reclen
               and addrs[j] == addrs[j - 1] + 1
               and (addrs[j] >> 16) == (start >> 16)):
            chunk.append(addrs[j])
            j += 1
        hi = start >> 16
        if upper != hi:
            out.append(_record(0, 0x04, bytes([(hi >> 8) & 0xFF, hi & 0xFF])))
            upper = hi
        out.append(_record(start & 0xFFFF, 0x00, bytes(mem[a] for a in chunk)))
        i = j
    out.append(":00000001FF")
    with open(path, "w", encoding="ascii") as f:
        f.write("\n".join(out) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Merge Intel HEX files by address.")
    ap.add_argument("-o", "--output", help="output merged hex file")
    ap.add_argument("inputs", nargs="+", help="input hex files (merged by address)")
    ap.add_argument("--print-range", action="store_true",
                    help="print 'start end bytes' of a single input as hex and exit")
    args = ap.parse_args(argv)

    if args.print_range:
        if len(args.inputs) != 1:
            sys.exit("ERROR: --print-range takes exactly one input file")
        mem = read_hex(args.inputs[0])
        if not mem:
            sys.exit("ERROR: no data found in input")
        print("0x%05X 0x%05X %d" % (min(mem), max(mem) + 1, len(mem)))
        return

    if not args.output:
        sys.exit("ERROR: -o/--output is required")

    mem = {}
    for p in args.inputs:
        part = read_hex(p)
        for a, b in part.items():
            if a in mem and mem[a] != b:
                sys.exit("ERROR: 0x%X differs between inputs; aborting" % a)
            mem[a] = b
    if not mem:
        sys.exit("ERROR: no data found in inputs")

    write_hex(mem, args.output)
    lo, hi = min(mem), max(mem) + 1
    print("Merged %d file(s) -> %s  (0x%05X..0x%05X, %d bytes)"
          % (len(args.inputs), args.output, lo, hi, len(mem)))


if __name__ == "__main__":
    main()
