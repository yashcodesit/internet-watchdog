"""Stage only built frontend assets, Python sources and locked runtime dependencies."""

import shutil
import tempfile
import tomllib
from pathlib import Path

here = Path(__file__).resolve().parent
root = here.parents[1]
backend = root / "backend"
(root / "tmp").mkdir(exist_ok=True)
stage = Path(tempfile.mkdtemp(prefix="watchdog-", dir=root / "tmp"))
shutil.copytree(root / "frontend/dist", stage / "public")
for file in (backend / "app").rglob("*.py"):
    dest = stage / file.relative_to(backend)
    dest.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(file, dest)
(stage / "api").mkdir()
shutil.copyfile(here / "prod-ca-2021.crt", stage / "app/prod-ca-2021.crt")
shutil.copyfile(here / "index.py", stage / "api/index.py")
shutil.copyfile(here / "vercel.json", stage / "vercel.json")
packages = tomllib.loads((backend / "uv.lock").read_text(encoding="utf-8"))["package"]
skip = {
    "internet-watchdog",
    "pytest",
    "ruff",
    "iniconfig",
    "pluggy",
    "pygments",
    "colorama",
}
(stage / "requirements.txt").write_text(
    "".join(f"{p['name']}=={p['version']}\n" for p in packages if p["name"] not in skip)
)
(stage / ".python-version").write_text("3.12\n")
print(stage)
