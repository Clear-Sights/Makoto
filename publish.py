"""Writes the report where the settings say."""
import os

import render
import settings


def publish():
    conf = settings.load()
    os.makedirs(conf["out_dir"], exist_ok=True)
    target = conf["out_dir"] + "/report.txt"
    with open(target, "w") as out:
        out.write(render.render(conf["title"], conf["rows"]))
    return target
