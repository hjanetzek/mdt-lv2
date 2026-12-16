# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Hannes Janetzek
"""eDrumSynth presets of LXR projects and kits: the plugin's project chunk
(its LV2 state) from an LXR project folder, the port values of a project's
start (its kit and the sequencer's panel), and LV2 preset bundles (banks,
one file per preset).

Shared by lxr2preset.py (one project as a preset), lxrpack2lv2.py
(downloaded LXR packs as preset bundles) and make_factory.py (the factory
patterns). The LXR format: lxrformat.py; the port map and the chunk's
layout: edrumsynth_ports.json; the kit mapping: snd2lv2.py.

Python 3, no dependencies.
"""
import base64
import os
import re
import sys

sys.dont_write_bytecode = True     # no __pycache__ next to the tools
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lxrformat as lxr  # noqa: E402
import snd2lv2  # noqa: E402

NAME_SIZE = 8
NO_AUTOMATION = 255
ENGINE_BLOCK = b"OE02"
ZYNTHIAN_PRESETS = "/zynthian/zynthian-my-data/presets/lv2"
# GLO.CFG: the LXR's globals from PAR_BPM; PAR_PATTERN_MODE's place
# (Parameters.h: PAR_BPM .. PAR_MIDI_NOTE7, PAR_PATTERN_MODE, PAR_MIXER_LIMITER)
GLOBAL_BPM, GLOBAL_PATTERN_MODE = 0, 29


def name_bytes(data):
    """the 8 name bytes of a file, as the plugin keeps them (raw)"""
    return bytes(data[:NAME_SIZE]).ljust(NAME_SIZE, b"\0")


def clear_pattern():
    """a cleared pattern as a V3 pattern file (seq_clearPattern() of a
    pattern set that was zero: shuffle 0, kit 0)"""
    out = bytearray(NAME_SIZE) + b"PatV03"
    for t in range(lxr.TRACKS):
        for i in range(lxr.STEPS):
            out += bytes([127 | (0x80 if i % 8 == 0 else 0), 100, lxr.DEFAULT_NOTE, NO_AUTOMATION, 0, NO_AUTOMATION, 0])
        out += bytes([lxr.SHIFT_NONE << 4] * lxr.STEPS)
    out += bytes(lxr.TRACKS * 4 * 2)
    out += bytes([0]) + bytes([lxr.BAR] * lxr.TRACKS) + bytes([0])
    return bytes(out)


def pattern_v3(data):
    """an LXR pattern file (V1, V2, V3) as the plugin stores it (a V3
    pattern file, the bytes as they are: lxr_sequencer.c readPattern()),
    or None if it's not one"""
    version, o = 1, 8
    if len(data) >= 14 and data[8:12] == b"PatV" and data[12:13] == b"0" and data[13:14] in (b"2", b"3"):
        version, o = data[13] - ord("0"), 14
    need = o + lxr.TRACKS * lxr.STEPS * (8 if version > 2 else 7) + lxr.TRACKS * 4 * 2 + 1 + lxr.TRACKS + (version > 1)
    if len(data) < need:
        return None
    out = bytearray(name_bytes(data)) + b"PatV03"
    for t in range(lxr.TRACKS):
        out += data[o:o + lxr.STEPS * 7]
        o += lxr.STEPS * 7
        if version > 2:
            out += data[o:o + lxr.STEPS]
            o += lxr.STEPS
        else:
            out += bytes([lxr.SHIFT_NONE << 4] * lxr.STEPS)
    out += data[o:o + lxr.TRACKS * 8]
    o += lxr.TRACKS * 8
    out += data[o:o + 1 + lxr.TRACKS]
    o += 1 + lxr.TRACKS
    out.append(data[o] if version > 1 else 0)
    return bytes(out)


def kit_parts(m, data):
    """(name bytes, the 247 parameters, the engines) of an LXR kit file as
    the plugin reads it (lxr_sequencer.c readKit()), or None"""
    if len(data) < NAME_SIZE + 128:
        return None
    size = m["kit_size"]
    n = min(len(data) - NAME_SIZE, size)
    params = bytes(data[NAME_SIZE:NAME_SIZE + n]) + bytes(size - n)
    engines = snd2lv2.kit_engines(m, data[NAME_SIZE + n:])
    return name_bytes(data), params, engines


def kit_file(name, params, engines):
    return name + params + ENGINE_BLOCK + bytes([len(engines)]) + bytes(engines)


def init_kit(m):
    """the LXR's init kit's parameters, from the port map"""
    params = bytearray(m["kit_size"])
    for p in m["ports"]:
        if p.get("kit_init") is not None and p["param"] is not None:
            params[p["param"]] = p["kit_init"]
    for par, v in m["unmapped_kit_params"].items():
        params[int(par)] = v
    stock = [m["engines"].index(s["stock_engine"]) for s in m["slots"]]
    return bytes(params), stock


def default_song(nr):
    return bytes([0] + [lxr.SONG_END] * (lxr.SONG_LENGTH - 1)) if nr == 0 else bytes([lxr.SONG_END] * lxr.SONG_LENGTH)


def read(path):
    with open(path, "rb") as f:
        return f.read()


# ---- the chunk's codec (engine/Synth_LXR/src/lxr_lz.c: the same bytes) ----
#
# Sequences of: varint L, L literal bytes, [varint M - 4, varint D - 1] (a
# match: M >= 4 bytes from D >= 1 bytes back, possibly overlapping); varint:
# LEB128, at most 5 bytes. The decoded size is known; the last sequence's
# literals end exactly there, nothing may follow. The encoder: hash chains
# of 4-byte keys (u32 LE * 2654435761 mod 2^32 >> 17), the longest match
# among a chain's first 64 entries (the nearest of equal ones), greedy with
# one step of lazy matching.

LZ_MIN_MATCH = 4
LZ_HASH_BITS = 15
LZ_DEPTH = 64
LZ_MAX_INPUT = 1 << 21


class LZError(ValueError):
    pass


CHUNK_VERSION = 2
CHUNK_HEADER = 48


def _varint(out, v):
    while v >= 0x80:
        out.append(v & 0x7F | 0x80)
        v >>= 7
    out.append(v)


def lz_encode(data):
    """data (below 2 MiB) encoded, as lxr_lz_encode()"""
    data = bytes(data)
    n = len(data)
    if n >= LZ_MAX_INPUT:
        raise ValueError("lz_encode: %d bytes is too much" % n)
    shift = 32 - LZ_HASH_BITS
    keys = [(int.from_bytes(data[p:p + 4], "little") * 2654435761 & 0xFFFFFFFF) >> shift
            for p in range(n - LZ_MIN_MATCH + 1)]
    head = [-1] * (1 << LZ_HASH_BITS)
    prev = [-1] * n
    inserted = 0

    def insert_up_to(p):
        nonlocal inserted
        last = min(p, len(keys))
        for q in range(inserted, last):
            k = keys[q]
            prev[q] = head[k]
            head[k] = q
        inserted = max(inserted, p)

    def match_len(a, b, limit):
        # common prefix of data[a:] and data[b:], up to limit (in blocks)
        n = 0
        step = 32
        while n < limit:
            m = min(step, limit - n)
            if data[a + n:a + n + m] == data[b + n:b + n + m]:
                n += m
                step = min(step * 2, 4096)
                continue
            if m <= 8:
                while n < limit and data[a + n] == data[b + n]:
                    n += 1
                return n
            step = 8
        return n

    def search(p):
        if p + LZ_MIN_MATCH > n:
            return 0, 0
        limit = n - p
        best = dist = 0
        c = head[keys[p]]
        depth = LZ_DEPTH
        while c >= 0 and depth:
            length = match_len(c, p, limit)
            if length > best:
                best, dist = length, p - c
                if length == limit:
                    break
            c = prev[c]
            depth -= 1
        return (best, dist) if best >= LZ_MIN_MATCH else (0, 0)

    out = bytearray()
    pos = lit = 0
    while pos < n:
        insert_up_to(pos)
        length, dist = search(pos)
        if length and pos + 1 < n:
            insert_up_to(pos + 1)
            length2, dist2 = search(pos + 1)
            if length2 > length:
                pos += 1
                length, dist = length2, dist2
        if length:
            _varint(out, pos - lit)
            out += data[lit:pos]
            _varint(out, length - LZ_MIN_MATCH)
            _varint(out, dist - 1)
            pos += length
            lit = pos
        else:
            pos += 1
    _varint(out, n - lit)
    out += data[lit:n]
    return bytes(out)


def lz_decode(src, size):
    """src decoded into exactly size bytes, as lxr_lz_decode(); LZError if
    it is damaged or cut"""
    src = bytes(src)
    out = bytearray()
    i = 0

    def varint():
        nonlocal i
        v = 0
        for shift in range(0, 35, 7):
            if i >= len(src):
                raise LZError("cut short")
            b = src[i]
            i += 1
            v |= (b & 0x7F) << shift
            if b < 0x80:
                return v
        raise LZError("a varint too long")

    while True:
        lits = varint()
        if lits > size - len(out) or lits > len(src) - i:
            raise LZError("literals past the end")
        out += src[i:i + lits]
        i += lits
        if len(out) == size:
            if i != len(src):
                raise LZError("bytes after the end")
            return bytes(out)
        length, dist = varint(), varint()
        if size - len(out) < LZ_MIN_MATCH or length > size - len(out) - LZ_MIN_MATCH or dist >= len(out):
            raise LZError("a match out of bounds")
        length += LZ_MIN_MATCH
        dist += 1
        if dist >= length:
            out += out[len(out) - dist:len(out) - dist + length]
        else:
            for _ in range(length):
                out.append(out[-dist])


def decode_chunk(m, chunk):
    """a chunk's (header, payload uncompressed), as lxr_seq_chunk_read()
    takes it; LZError (a ValueError) if it isn't one"""
    pm = m["project"]
    if len(chunk) < CHUNK_HEADER or chunk[:4] != pm["magic"].encode():
        raise LZError("not an eDrumSynth project")
    if int.from_bytes(chunk[4:6], "little") != CHUNK_VERSION or int.from_bytes(chunk[6:8], "little") != CHUNK_HEADER:
        raise LZError("an older or unknown project version")
    masks = [int.from_bytes(chunk[o:o + 8], "little") for o in (8, 16, 24)]
    size = (bin(masks[0]).count("1") * pm["pattern_file"] + bin(masks[1]).count("1") * pm["kit_file"]
            + bin(masks[2]).count("1") * pm["song_file"] + chunk[35] + (pm["kit_file"] if chunk[34] & 2 else 0))
    return bytes(chunk[:CHUNK_HEADER]), lz_decode(chunk[CHUNK_HEADER:], size)


class ProjectChunk:
    """an LXR project folder as the plugin's project chunk"""

    def __init__(self, m, folder, warn):
        self.m = m
        pm = m["project"]
        if pm["version"] != CHUNK_VERSION or pm["header"] != CHUNK_HEADER:
            raise lxr.FormatError("the port map's project chunk is version %d (this tool writes %d)"
                                  % (pm["version"], CHUNK_VERSION))
        self.project = lxr.Project(folder)
        self.clear = clear_pattern()
        assert len(self.clear) == pm["pattern_file"]
        self.patterns = {}
        for nr, path in sorted(self.project.files["PAT"].items()):
            v3 = pattern_v3(read(path))
            if v3 is None:
                warn("%s: not a pattern, left out" % path)
                continue
            self.patterns[nr] = v3
        self.kits = {}
        for nr, path in sorted(self.project.files["SND"].items()):
            parts = kit_parts(m, read(path))
            if parts is None:
                warn("%s: not a kit, left out" % path)
                continue
            self.kits[nr] = parts
        self.songs = {}
        for nr, path in sorted(self.project.files["SNG"].items()):
            data = read(path)
            if len(data) < NAME_SIZE:
                warn("%s: not a song, left out" % path)
                continue
            entries = bytes(data[NAME_SIZE:NAME_SIZE + lxr.SONG_LENGTH])
            self.songs[nr] = (name_bytes(data), entries + bytes([lxr.SONG_END] * (lxr.SONG_LENGTH - len(entries))))
        self.globals = bytearray(pm["globals"])
        glo = lxr.find_file(folder, "GLO.CFG")
        if glo:
            data = read(glo)
            self.globals[:min(len(data), len(self.globals))] = data[:len(self.globals)]
        nfo = lxr.find_file(folder, "PRJ.NFO")
        self.name = name_bytes(read(nfo)) if nfo else bytes(NAME_SIZE)

    def bpm(self):
        return self.project.bpm

    def kit_autoload(self):
        return self.globals[GLOBAL_PATTERN_MODE] >= 1

    def pattern_kit(self, nr):
        v3 = self.patterns.get(nr, self.clear)
        return v3[-1]

    def has_steps(self, nr):
        v3 = self.patterns.get(nr)
        if not v3:
            return False
        o = 14 + lxr.TRACKS * lxr.STEPS * 8
        return any(v3[o:o + lxr.TRACKS * 8])

    def start_kit(self, pattern):
        """(name, params, engines) of the kit in the engine at the start"""
        for nr in ((self.pattern_kit(pattern), 0) if self.kit_autoload() else (0,)):
            if nr in self.kits:
                return self.kits[nr]
        params, engines = init_kit(self.m)
        return bytes(NAME_SIZE), params, engines

    def chunk(self, pattern, song, song_mode):
        """the chunk (lxr_sequencer.c: lxr_seq_chunk_write()'s layout): the
        header, the payload compressed"""
        pm = self.m["project"]
        pmask = sum(1 << nr for nr, v3 in self.patterns.items() if v3 != self.clear)
        kmask = sum(1 << nr for nr in self.kits)
        smask = sum(1 << nr for nr, (name, entries) in self.songs.items()
                    if entries != default_song(nr) or name != bytes(NAME_SIZE))
        header = bytearray(pm["header"])
        header[0:4] = pm["magic"].encode()
        header[4:6] = pm["version"].to_bytes(2, "little")
        header[6:8] = pm["header"].to_bytes(2, "little")
        header[8:16] = pmask.to_bytes(8, "little")
        header[16:24] = kmask.to_bytes(8, "little")
        header[24:32] = smask.to_bytes(8, "little")
        header[32] = pattern
        header[33] = song
        header[34] = (1 if song_mode else 0) | 2
        header[35] = len(self.globals)
        header[36:44] = self.name
        out = bytearray()
        for nr in range(lxr.STEPS):
            if pmask >> nr & 1:
                out += self.patterns[nr]
        for nr in range(lxr.STEPS):
            if kmask >> nr & 1:
                out += kit_file(*self.kits[nr])
        for nr in range(lxr.STEPS):
            if smask >> nr & 1:
                out += self.songs[nr][0] + self.songs[nr][1]
        out += self.globals
        name, params, engines = self.start_kit(pattern)
        out += kit_file(name, params, engines)
        return bytes(header) + lz_encode(out)


def safe_name(name):
    return re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-") or "project"


PREFIXES = ("@prefix lv2: <http://lv2plug.in/ns/lv2core#> .\n"
            "@prefix pset: <http://lv2plug.in/ns/ext/presets#> .\n"
            "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
            "@prefix state: <http://lv2plug.in/ns/ext/state#> .\n"
            "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n\n")


def port_values(m, pc, pattern, song, song_mode, warn):
    """symbol -> value: the start kit's ports, the panel's inputs"""
    _, params, engines = pc.start_kit(pattern)
    values = snd2lv2.kit_values(m, params, engines, warn)
    panel = {p["symbol"]: p for p in m["panel_ports"] if p["direction"] == "input"}
    for sym, p in panel.items():
        values[sym] = p["default"]
    values.update({
        "seq_mode": 1,
        "seq_tempo": max(panel["seq_tempo"]["min"], min(panel["seq_tempo"]["max"], pc.bpm())),
        "seq_pattern": pattern,
        "seq_song_mode": 1 if song_mode else 0,
        "seq_song": song,
        "seq_kit_autoload": 1 if pc.kit_autoload() else 0,
        "seq_kit": pc.pattern_kit(pattern) if pc.pattern_kit(pattern) < 64 else 64,
    })
    return values



def ports_ttl(values, order):
    """the lv2:port list of a preset (symbols in order)"""
    return " , ".join("[\n\t\tlv2:symbol \"%s\" ;\n\t\tpset:value %.1f\n\t]" % (s, values[s]) for s in order)


def preset_ttl(m, name, label, bank, values, order, chunk=None, comment=""):
    """a preset file's text: its port values, and the project chunk as its
    state (chunk None: port values only)"""
    text = "# %s\n" % comment + PREFIXES
    text += "<%s>\n\ta pset:Preset ;\n\tlv2:appliesTo <%s> ;\n\trdfs:label %s ;\n\tpset:bank <%s> ;\n\tlv2:port %s" % (
        name, m["uri"], snd2lv2.ttl_string(label), bank, ports_ttl(values, order))
    if chunk is None:
        return text + " .\n"
    return text + " ;\n\tstate:state [\n\t\t<%s> \"%s\"^^xsd:base64Binary\n\t] .\n" % (
        m["project"]["property"], base64.b64encode(chunk).decode())


def kit_order(m):
    """the kit ports, in the port map's order"""
    return [p["symbol"] for p in m["ports"] if p["kit"]]


def project_order(m):
    """a project preset's ports: the kit ports and the panel's saved inputs
    (its edit ports, "saved": false, pprops:notAutomatic, aren't stored: the
    project is the state)"""
    return kit_order(m) + [p["symbol"] for p in m["panel_ports"] if p["direction"] == "input" and p.get("saved", True)]


class Bundle:
    """an LV2 presets bundle: banks, one file per preset (Zynthian loads
    presets one by one), the manifest listing them"""

    def __init__(self, m, out, tool):
        self.m, self.out, self.tool = m, out, tool
        self.entries = []
        self.used = set()
        self.banks = 0
        self.presets = []      # (bank uri, label, file name, has state)

    def bank(self, label):
        self.banks += 1
        uri = "manifest.ttl#bank%d" % self.banks
        self.entries.append("<%s>\n\ta pset:Bank ;\n\tlv2:appliesTo <%s> ;\n\trdfs:label %s .\n\n"
                            % (uri, self.m["uri"], snd2lv2.ttl_string(label)))
        return uri

    def preset(self, bank, label, values, order, chunk=None, comment=None, file_label=None):
        """adds a preset (its file written now); returns its file name"""
        os.makedirs(self.out, exist_ok=True)
        name = snd2lv2.file_name(file_label or label, self.used)
        self.entries.append("<%s>\n\ta pset:Preset ;\n\tlv2:appliesTo <%s> ;\n\trdfs:label %s ;\n"
                            "\trdfs:seeAlso <%s> .\n\n" % (name, self.m["uri"], snd2lv2.ttl_string(label), name))
        with open(os.path.join(self.out, name), "w", encoding="utf-8") as f:
            f.write(preset_ttl(self.m, name, label, bank, values, order, chunk,
                               comment or "generated by %s" % self.tool))
        self.presets.append((bank, label, name, chunk is not None))
        return name

    def write(self):
        """the manifest"""
        os.makedirs(self.out, exist_ok=True)
        with open(os.path.join(self.out, "manifest.ttl"), "w", encoding="utf-8") as f:
            f.write(("# generated by %s (eDrumSynth %s)\n" % (self.tool, self.m["version"]) + PREFIXES
                     + "".join(self.entries)).rstrip("\n") + "\n")
