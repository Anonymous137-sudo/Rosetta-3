"""Rebuild the former directory layout outside the checkout for historical runs."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def stage(folder):
    layout = json.loads((HERE / "layout.json").read_text())
    for old, current in layout.items():
        dest = folder / old
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((ROOT / current).read_bytes())
    subprocess.run(["git", "apply", "--whitespace=nowarn", HERE / "interfaces.patch"],
                   cwd=folder, check=True)
    (ROOT / "build").mkdir(exist_ok=True)
    (folder / "build").symlink_to(ROOT / "build", target_is_directory=True)


def replay(args):
    with tempfile.TemporaryDirectory(prefix="rosetta-history.", dir="/tmp") as tmp:
        folder = Path(tmp)
        stage(folder)
        subprocess.run([sys.executable, "-B", "sim/validate.py", *args],
                       cwd=folder, check=True)
