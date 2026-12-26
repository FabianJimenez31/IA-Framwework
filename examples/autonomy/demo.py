"""Print an offline five-task manifest pinned to the current IA-Framework checkout."""

import json
import subprocess
import time

now = int(time.time())
manifest = {
    "id": f"demo-{now}",
    "version": 1,
    "profile": "fake",
    "source_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
    "spec": "013-autonomous-execution",
    "deadline": now + 1800,
    "max_parallel": 2,
    "cost_limit": 10000,
    "tasks": [],
}
for name, dependencies in [
    ("api", []),
    ("ui", []),
    ("integration", ["api", "ui"]),
    ("notes", ["api"]),
    ("release", ["integration", "notes"]),
]:
    path = f"demo/{name}.txt"
    goal = "Fixture for " + name
    manifest["tasks"].append(
        {
            "id": name,
            "goal": goal,
            "depends_on": dependencies,
            "inputs": [f"demo/{parent}.txt" for parent in dependencies],
            "claims": [path],
            "max_attempts": 2,
            "timeout": 60,
            "cost_limit": 1000,
            "idempotent": True,
            "checks": [{"kind": "equals", "path": path, "value": goal + "\n"}],
        }
    )
print(json.dumps(manifest, indent=2))
