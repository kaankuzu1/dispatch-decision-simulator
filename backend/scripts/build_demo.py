"""Add the engine to a built demo page, so it runs without a server.

    cd frontend && npm run build:demo
    cd backend && uv run python -m scripts.build_demo

Writes engine.zip (this package and SimPy, both plain Python) and start.json (the
answers for the first view) to frontend/dist-demo.
"""

from __future__ import annotations

import json
import zipfile
from importlib.metadata import files
from pathlib import Path

from dispatchsim import demo

PACKAGE = Path(demo.__file__).parent
OUT = PACKAGE.parents[1] / "frontend" / "dist-demo"
SERVER_ONLY = {"api.py", "db.py", "routing.py", "__main__.py"}


def main() -> None:
    if not (OUT / "index.html").exists():
        raise SystemExit("Build the page first: cd frontend && npm run build:demo")
    with zipfile.ZipFile(OUT / "engine.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(PACKAGE.rglob("*")):
            if path.suffix in {".py", ".json"} and path.name not in SERVER_ONLY:
                archive.write(path, path.relative_to(PACKAGE.parent))
        for path in files("simpy") or []:
            if path.suffix == ".py" or "licen" in path.name.lower():
                archive.write(path.locate(), str(path))
    (OUT / "start.json").write_text(json.dumps(demo.start(), separators=(",", ":")))
    for name in ("engine.zip", "start.json"):
        print(f"{name}: {(OUT / name).stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
