"""Writes report.json."""
import json

import sessions


def write(path="report.json"):
    with open(path, "w") as out:
        json.dump({"seconds": sessions.durations()}, out, sort_keys=True)
