"""Check release version consistency without contacting a registry."""
import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
backend = tomllib.loads((ROOT / "backend/pyproject.toml").read_text())["project"]["version"]
frontend = json.loads((ROOT / "frontend/package.json").read_text())["version"]
frontend_lock = json.loads((ROOT / "frontend/package-lock.json").read_text())
chart = (ROOT / "charts/tracemesh/Chart.yaml").read_text()
values = (ROOT / "charts/tracemesh/values.yaml").read_text()
compose = (ROOT / "docker-compose.yml").read_text()
api = (ROOT / "backend/app/main.py").read_text()
assert backend == frontend == "0.1.0"
assert frontend_lock["version"] == frontend_lock["packages"][""]["version"] == backend
assert re.search(r"^version: " + re.escape(backend) + r"$", chart, re.M)
assert re.search(r'^appVersion: "' + re.escape(backend) + r'"$', chart, re.M)
assert f'version="{backend}"' in api
for image in ("tracemesh-api", "tracemesh-ui"):
    assert f"{image}:{backend}" in values
    assert f"{image}:{backend}" in compose
print("Release versions agree:", backend)
