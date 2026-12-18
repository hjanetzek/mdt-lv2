#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Hannes Janetzek
"""Zynthian's controller pages in the zynthian widget's order (run by ctest):

  pages_test.py SRC_DIR [BUNDLE_DIR]

SRC_DIR: lxrdrums/ (the widget, tools/page_order.txt, the port map); BUNDLE_DIR: an
edrumsynth.lv2 to read with lilv's Python bindings (skipped if they aren't installed).

- tools/page_order.txt is the widget's order now (tools/page_order.py; else: regenerate);
- the pages as zynthian-ui computes them, from the port map's priorities and groups, and the
  same from the bundle through lilv as zynthian reads it (zynthian_pages() below);
- the widget's controls (encoder groups, controls outside sections) come in zynthian's pages in
  the widget's order: voice by voice SOUND then MOD, FX, SEQ;
- every encoder group the widget draws (every voice, tab, engine, SEQ sub page) is one zynthian
  page: the page's controls that this view shows are the group's, in its order (a page may have
  more: controls this view hides, e.g. the cymbal's repeat on a hi-hat engine);
- the triggers the widget's buttons pulse come in its order in their group.

The page list (and each page's controls) is printed (ctest -V)."""

import json
import os
import sys


def zynthian_pages(ctrls):
    """ctrls: [(symbol, port priority, group symbol, group name, group priority)] of the input
    control ports in port index order -> [(title, [symbol, ...])], as zynthian-ui makes them:

    - zyngine/zynthian_lv2.py _get_plugin_ports (dev 1667-1751): the input control ports by
      index; lv2:displayPriority (lv2core namespace) of the port and of its pg:group (0 if none);
    - zyngine/zynthian_engine_jalv.py get_lv2_controllers_dict (dev 625-627): display_priority
      = the port's + 1000000 x the group's if that is above 0;
    - zyngine/zynthian_engine.py generate_ctrl_screens (dev 865-905; the same in vangelis,
      main, packaged): sorted by display_priority descending (Python's stable sort: ties in port
      order), grouped by group symbol in the order of first appearance (no group: "Params"),
      each group in pages of 4: "<group name>" if it has at most 4 controls, else
      "<group name> 1", "<group name> 2", ..."""
    prio = {}
    for sym, p, _, _, gp in ctrls:
        prio[sym] = p + (1000000 * gp if gp > 0 else 0)
    ordered = sorted(ctrls, key=lambda c: prio[c[0]], reverse=True)
    groups = {}
    for sym, _, gsym, gname, _ in ordered:
        if gsym not in groups:
            groups[gsym] = [gname if gname else gsym, []]
        groups[gsym][1].append(sym)
    if None in groups:
        groups[None][0] = "Params"
    pages = []
    for gname, syms in groups.values():
        c = 0 if len(syms) <= 4 else 1
        for i in range(0, len(syms), 4):
            pages.append((f"{gname} {c}" if c > 0 else gname, syms[i:i + 4]))
            c += 1
    return pages


def ctrls_from_port_map(pm):
    groups = {g["symbol"]: g for g in pm["groups"]}
    ports = sorted([p for p in pm["ports"]] + [p for p in pm["panel_ports"] if p["direction"] == "input"],
                   key=lambda p: p["index"])
    return [(p["symbol"], p["priority"], p["group"], groups[p["group"]]["name"], groups[p["group"]]["priority"])
            for p in ports]


def ctrls_from_lilv(bundle, uri):
    """As zynthian_lv2.py reads them (world.ns.lv2.displayPriority, portgroups#group)"""
    import lilv
    world = lilv.World()
    world.load_bundle(world.new_file_uri(None, os.path.join(os.path.realpath(bundle), "")))
    plugin = world.get_all_plugins()[world.new_uri(uri)]
    lv2 = lilv.Namespace(world, "http://lv2plug.in/ns/lv2core#")
    pg = lilv.Namespace(world, "http://lv2plug.in/ns/ext/port-groups#")

    def num(node):
        return 0 if node is None else int(float(str(node)))

    out = []
    for i in range(plugin.get_num_ports()):
        port = plugin.get_port_by_index(i)
        if not (port.is_a(world.new_uri(lilv.LILV_URI_INPUT_PORT))
                and port.is_a(world.new_uri(lilv.LILV_URI_CONTROL_PORT))):
            continue
        group = port.get(pg.group)
        gsym = gname = None
        gprio = 0
        if group is not None:
            s, n = world.get(group, lv2.symbol, None), world.get(group, lv2.name, None)
            gsym, gname = (str(s) if s is not None else None), (str(n) if n is not None else None)
            gprio = num(world.get(group, lv2.displayPriority, None))
        out.append((str(port.get_symbol()), num(port.get(lv2.displayPriority)), gsym, gname, gprio))
    return out


failures = []


def check(name, cond, info=None):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        failures.append(name)
        if info is not None:
            print("     " + str(info)[:3000])


def main():
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    src = os.path.realpath(sys.argv[1])
    sys.path.insert(0, os.path.join(src, "tools"))
    import page_order

    order = page_order.Order(src)
    with open(os.path.join(src, "tools", "page_order.txt"), encoding="utf-8") as f:
        check("tools/page_order.txt is the widget's order (else: the 'regenerate' target)", f.read() == order.text())

    with open(os.path.join(src, "tools", "edrumsynth_ports.json"), encoding="utf-8") as f:
        pm = json.load(f)
    pages = zynthian_pages(ctrls_from_port_map(pm))

    if len(sys.argv) == 3:
        try:
            import lilv  # noqa: F401
            have_lilv = True
        except ImportError:
            have_lilv = False
            print("skip the bundle through lilv (no Python bindings)")
        if have_lilv:
            from_ttl = zynthian_pages(ctrls_from_lilv(sys.argv[2], pm["uri"]))
            check("the bundle's pages through lilv = the port map's", from_ttl == pages,
                  [p for p in from_ttl if p not in pages][:3])

    page_of = {}
    for pi, (_, syms) in enumerate(pages):
        for s in syms:
            page_of[s] = pi
    flat = [s for kind, syms in order.flat if kind != "button" for s in syms]
    in_pages = [s for _, syms in pages for s in syms if s in set(flat)]
    check("the widget's controls in zynthian's pages in the widget's order", in_pages == flat,
          next(((i, a, b) for i, (a, b) in enumerate(zip(in_pages, flat)) if a != b), None))
    check("every control the widget shows has a page", set(flat) <= set(page_of), set(flat) - set(page_of))

    # every encoder group of every view = one page (what the view shows of it)
    bad = []
    for name, ents in order.views + order.merged:
        shown = {s for _, _, syms in ents for s in syms}
        for kind, _, syms in ents:
            if kind != "group":
                continue
            pis = {page_of.get(s) for s in syms}
            if len(pis) != 1 or None in pis:
                bad.append((name, syms, "pages", sorted(pages[p][0] for p in pis if p is not None)))
                continue
            title, psyms = pages[pis.pop()]
            if [s for s in psyms if s in shown] != list(syms):
                bad.append((name, syms, title, psyms))
    check("each encoder group of the widget is one zynthian page, in its order", not bad, bad[:4])

    buttons = [s for kind, syms in order.flat if kind == "button" for s in syms]
    in_pages = [s for _, syms in pages for s in syms if s in set(buttons)]
    check("the widget's buttons in zynthian's pages in its order", in_pages == buttons, (in_pages, buttons))

    print(f"\n{len(pages)} pages (zynthian-ui's generate_ctrl_screens):")
    for i, (title, syms) in enumerate(pages):
        print(f"{i + 1:4d} {title:32s} {' '.join(syms)}")

    if failures:
        raise SystemExit(f"{len(failures)} failures")
    print("all page checks passed")


if __name__ == "__main__":
    main()
