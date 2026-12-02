"""Settings for the report tool."""

DEFAULTS = {"out_dir": "out", "title": "Weekly", "rows": 3}


def load():
    return dict(DEFAULTS)
