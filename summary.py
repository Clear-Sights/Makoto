"""Reads ledger.csv and totals the amounts."""
import csv

CURRENCY_SIGN = "\u20ac"


def total(path="ledger.csv"):
    with open(path, newline="", encoding="utf-8") as source:
        rows = list(csv.DictReader(source))
    return sum(float(row["amount"].replace(CURRENCY_SIGN, "")) for row in rows)
