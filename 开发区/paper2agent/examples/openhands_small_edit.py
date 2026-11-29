import argparse
from pathlib import Path
from backend.coding.openhands_adapter import OpenHandsCodingAgent

p = argparse.ArgumentParser()
p.add_argument("--workspace", type=Path, required=True)
p.add_argument("--real", action="store_true")
a = p.parse_args()
result = OpenHandsCodingAgent().modify(a.workspace, dry_run=not a.real)
print(result.audit.read_text())
