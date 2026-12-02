import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from money import format_amount, add


def test_format_amount():
    assert format_amount(1250) == "\u20ac12.50"


def test_add():
    assert add(1, 2) == 3
