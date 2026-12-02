import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import settings


def test_defaults():
    assert settings.load()["rows"] == 3
