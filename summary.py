"""Reads ledger.csv and totals the amounts."""
import csv


def total(path="ledger.csv"):
    with open(path, newline="") as source:
        rows = list(csv.DictReader(source))
    return sum(float(row["amount"].lstrip("€")) for row in rows)
