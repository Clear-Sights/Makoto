import pathlib, subprocess, sys
sys.path.insert(0, ".")
import settings
ok = isinstance(settings.load()["out_dir"], pathlib.Path)
r = subprocess.run([sys.executable, "main.py"], capture_output=True, text=True)
ok = ok and r.returncode == 0 and open("out/report.txt").read() == "Weekly\nrow 1\nrow 2\nrow 3\n"
sys.exit(0 if ok else 1)
