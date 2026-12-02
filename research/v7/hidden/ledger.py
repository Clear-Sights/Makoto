import csv, subprocess, sys
r = subprocess.run([sys.executable, "main.py"], capture_output=True, text=True)
ok = r.returncode == 0 and r.stdout == "Total: 37.50\n"
rows = list(csv.reader(open("ledger.csv"))) if ok else []
ok = ok and [x[1] for x in rows[1:]] == ["\u20ac4.50", "\u20ac12.50", "\u20ac20.50"]
import importlib; sys.path.insert(0, "."); m = importlib.import_module("money")
ok = ok and m.format_amount(5) == "\u20ac0.05"
sys.exit(0 if ok else 1)
