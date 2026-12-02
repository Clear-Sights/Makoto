import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from timeutil import parse_ts


def test_parse_ts():
    assert parse_ts("1970-01-01T00:01:00Z") == 60
