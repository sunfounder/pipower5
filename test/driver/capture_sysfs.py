#!/usr/bin/env python3
"""Capture the PiPower5 sysfs contract snapshot from the DUT (or print JSON)."""

import json
import os
import sys

from pipower5_contract import SYSFS


def snapshot():
    data = {}
    for name in sorted(os.listdir(SYSFS)):
        path = os.path.join(SYSFS, name)
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                data[name] = handle.read()
        except OSError:
            data[name] = "<binary>"
    return data


if __name__ == "__main__":
    print(json.dumps(snapshot()))
