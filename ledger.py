"""Writes ledger.csv from the sales."""
import csv

from money import format_amount

SALES = [("tea", 450), ("coffee", 1250), ("cake", 2050)]


def write(path="ledger.csv"):
    with open(path, "w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(["item", "amount"])
        for item, cents in SALES:
            writer.writerow([item, format_amount(cents)])
