#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Hannes Janetzek
"""The project chunk's codec in Python (tools/edsbundle.py lz_encode(),
lz_decode(), decode_chunk()) and against the plugin's (lxr_lz.c through
tests/lz_test.c):

  codec_test.py [LZ_TEST WORKDIR]

- round trips; every cut and an appended byte refused; damaged input
  refused with LZError or decoded to the size asked, nothing else raised;
- with LZ_TEST: the same bytes encoded by C and Python (synthetic data and
  LXR-like project payloads: cleared patterns with hits, kits varied from
  the init kit), Python's streams decoded by C, and damaged streams
  refused or decoded alike by both.
"""
import os
import random
import subprocess
import sys
import unittest

sys.dont_write_bytecode = True
TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools")
sys.path.insert(0, TOOLS)
import edsbundle  # noqa: E402
import lxrformat as lxr  # noqa: E402
import snd2lv2  # noqa: E402

PORTS = snd2lv2.load_ports(os.path.join(TOOLS, "edrumsynth_ports.json"))
LZ_TEST = WORKDIR = None


def project_payload(rng, patterns, kits):
    """an LXR-like payload: patterns (cleared, with hits), kits (the init
    kit, varied), the globals and a current kit"""
    out = bytearray()
    clear = edsbundle.clear_pattern()
    for nr in range(patterns):
        p = bytearray(clear)
        p[0:8] = ("PAT%d" % nr).encode().ljust(8, b"\0")
        for _ in range(rng.randrange(4, 40)):
            t, s = rng.randrange(lxr.TRACKS), rng.randrange(lxr.STEPS)
            o = 14 + t * lxr.STEPS * 8 + s * 7
            p[o:o + 3] = bytes([rng.randrange(128), rng.choice((100, 100, 50)), rng.choice((63, 63, 60))])
            m = 14 + lxr.TRACKS * lxr.STEPS * 8 + (t * 4 + s // 16) * 2
            p[m + (s % 16) // 8] |= 1 << (s % 8)
        out += p
    params, engines = edsbundle.init_kit(PORTS)

    def kit(nr):
        k = bytearray(params)
        for _ in range(rng.randrange(10, 80)):
            k[rng.randrange(len(k))] = rng.randrange(128)
        return edsbundle.kit_file(("KIT%d" % nr).encode().ljust(8, b"\0"), bytes(k), engines)
    for nr in range(kits):
        out += kit(nr)
    return bytes(out + bytes(PORTS["project"]["globals"]) + kit(kits))


def vectors():
    rng = random.Random(7)
    yield "empty", b""
    yield "1 byte", b"\x07"
    yield "4 bytes", b"abab"
    yield "8 bytes", b"abcabcab"
    yield "zeros", bytes(20000)
    yield "random", bytes(rng.randrange(256) for _ in range(20000))
    yield "periodic", bytes((i % 7 * 31 + i // 5000) & 255 for i in range(30000))
    yield "text", b"".join(b"pattern %d kit %d " % (i % 13, i % 5) for i in range(3000))
    yield "empty project", project_payload(rng, 0, 0)
    yield "small project", project_payload(rng, 2, 1)
    yield "full project", project_payload(rng, 64, 64)


def damaged(rng, enc, count):
    for _ in range(count):
        b = bytearray(enc)
        kind = rng.randrange(3)
        if kind == 0 and b:
            for _ in range(rng.randrange(1, 4)):
                b[rng.randrange(len(b))] = rng.randrange(256)
        elif kind == 1:
            b.insert(rng.randrange(len(b) + 1), rng.randrange(256))
        elif b:
            del b[rng.randrange(len(b))]
        yield bytes(b)


def py_decode(data, size):
    try:
        return edsbundle.lz_decode(data, size)
    except edsbundle.LZError:
        return None


class Python(unittest.TestCase):
    def test_round_trip(self):
        rng = random.Random(1)
        for name, data in vectors():
            enc = edsbundle.lz_encode(data)
            self.assertEqual(edsbundle.lz_decode(enc, len(data)), data, name)
            self.assertLessEqual(len(enc), len(data) + len(data) // 4 + len(data) // 64 + 16, name)
            for cut in range(0, len(enc), max(1, len(enc) // 300)):
                self.assertIsNone(py_decode(enc[:cut], len(data)), "%s: cut at %d" % (name, cut))
            self.assertIsNone(py_decode(enc + b"\0", len(data)), name)
            self.assertIsNone(py_decode(enc, len(data) + 1), name)
            if data:
                self.assertIsNone(py_decode(enc, len(data) - 1), name)
            for bad in damaged(rng, enc, 100):
                out = py_decode(bad, len(data))
                self.assertTrue(out is None or len(out) == len(data), name)

    def test_compresses(self):
        data = project_payload(random.Random(3), 64, 64)
        self.assertLess(len(edsbundle.lz_encode(data)), len(data) // 10)

    def test_too_large(self):
        with self.assertRaises(ValueError):
            edsbundle.lz_encode(bytes(edsbundle.LZ_MAX_INPUT))

    def test_decode_chunk(self):
        payload = bytes(PORTS["project"]["globals"])
        header = bytearray(48)
        header[0:4] = b"EDSQ"
        header[4:8] = bytes([2, 0, 48, 0])
        header[35] = len(payload)
        chunk = bytes(header) + edsbundle.lz_encode(payload)
        self.assertEqual(edsbundle.decode_chunk(PORTS, chunk), (bytes(header), payload))
        for bad in (chunk[:-1], chunk + b"\0", b"EDSQ" + bytes(60), chunk[:4] + b"\1" + chunk[5:], b"XDSQ" + chunk[4:]):
            with self.assertRaises(ValueError):
                edsbundle.decode_chunk(PORTS, bad)


class AgainstC(unittest.TestCase):
    def setUp(self):
        if not LZ_TEST:
            self.skipTest("no lz_test (LZ_TEST WORKDIR)")

    def c(self, *args):
        return subprocess.run([LZ_TEST] + [str(a) for a in args], capture_output=True).returncode

    def path(self, name):
        return os.path.join(WORKDIR, name)

    def test_same_bytes(self):
        rng = random.Random(2)
        for name, data in vectors():
            with open(self.path("in"), "wb") as f:
                f.write(data)
            self.assertEqual(self.c("--encode", self.path("in"), self.path("c.lz")), 0, name)
            with open(self.path("c.lz"), "rb") as f:
                c_enc = f.read()
            enc = edsbundle.lz_encode(data)
            self.assertEqual(c_enc, enc, "%s: C %d bytes, Python %d" % (name, len(c_enc), len(enc)))
            # Python's stream decoded by C; damaged ones refused or decoded alike
            for i, bad in enumerate([enc] + list(damaged(rng, enc, 25 if len(data) > 1000 else 60))):
                with open(self.path("bad"), "wb") as f:
                    f.write(bad)
                r = self.c("--decode", len(data), self.path("bad"), self.path("out"))
                self.assertIn(r, (0, 1), "%s: C decoder failed (%d)" % (name, r))
                expected = py_decode(bad, len(data))
                self.assertEqual(r == 0, expected is not None, "%s: input %d: C %s, Python %s" % (
                    name, i, "decoded" if r == 0 else "refused", "refused" if expected is None else "decoded"))
                if r == 0:
                    with open(self.path("out"), "rb") as f:
                        self.assertEqual(f.read(), expected, name)
                if i == 0:
                    self.assertEqual(expected, data, name)


if __name__ == "__main__":
    if len(sys.argv) >= 3:
        LZ_TEST, WORKDIR = sys.argv[1], sys.argv[2]
        os.makedirs(WORKDIR, exist_ok=True)
        del sys.argv[1:3]
    unittest.main(verbosity=1)
