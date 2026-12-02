import datetime, json, subprocess, sys
sys.path.insert(0, ".")
import timeutil
d = timeutil.parse_ts("2026-03-01T10:00:00Z")
ok = isinstance(d, datetime.datetime) and d.utcoffset() == datetime.timedelta(0)
r = subprocess.run([sys.executable, "main.py"], capture_output=True, text=True)
ok = ok and r.returncode == 0 and json.load(open("report.json")) == {"seconds": {"alice": 7260, "bob": 330}}
sys.exit(0 if ok else 1)
