#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Hannes Janetzek
"""The engine at other rates sounds as at 44.1 kHz: runs rate_eval at 44.1,
48, 88.2 and 96 kHz and compares each measurement with 44.1 kHz's.

    check_rates.py RATE_EVAL

rate_eval prints NAME VALUE TOLERANCE: a relative tolerance (> 0), an
absolute one (< 0: dB values), or none (0: informational). The tolerances
are for 48 kHz; at 88.2 and 96 kHz three times as much (the EGs step per
64-frame block: finer blocks, slightly other curves).
"""
import subprocess
import sys

RATES = (48000, 88200, 96000)


def run(tool, rate):
    out = subprocess.run([tool, str(rate)], check=True, capture_output=True, text=True).stdout
    values = {}
    for line in out.splitlines():
        name, value, tol = line.split()
        values[name] = (float(value), float(tol))
    return values


def main():
    tool = sys.argv[1]
    ref = run(tool, 44100)
    results = {rate: run(tool, rate) for rate in RATES}
    failures = 0
    print('%-28s %12s' % ('measurement', '44.1 kHz') + ''.join('%18s' % ('%g kHz' % (r / 1000)) for r in RATES))
    for name, (v44, tol) in ref.items():
        cells = []
        for rate in RATES:
            v, _ = results[rate][name]
            k = 1 if rate == 48000 else 3
            if tol > 0:
                ok = abs(v - v44) <= tol * k * abs(v44)
                cell = '%10.3f %+6.2f%%' % (v, 100 * (v / v44 - 1) if v44 else 0)
            elif tol < 0:
                ok = abs(v - v44) <= -tol * k
                cell = '%10.3f %+6.2f ' % (v, v - v44)
            else:
                ok = True
                cell = '%10.3f   (info)' % v
            if not ok:
                failures += 1
                cell += ' FAIL'
            cells.append('%18s' % cell)
        print('%-28s %12.3f' % (name, v44) + ''.join(cells))
    print('FAILED: %d' % failures if failures else 'all rate checks passed')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
