"""Write planner documents without coupling to a platform database."""
from __future__ import annotations

import json
from pathlib import Path

from .schemas import validate_environment, validate_plan


def export_json(document, path, *, kind):
    if kind=="environment": validate_environment(document)
    elif kind=="plan": validate_plan(document)
    else: raise ValueError("kind must be environment or plan")
    target=Path(path); target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(document,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    return target
