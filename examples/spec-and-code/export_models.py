"""Write build/models.schema.json: the models' own JSON Schema export (run from this directory)."""

import json
import sys
from pathlib import Path

from pydantic.json_schema import models_json_schema

sys.path.insert(0, "src")
from app.models import Method, Payment

_, schema = models_json_schema([(m, "validation") for m in (Payment, Method)])
Path("build/models.schema.json").write_text(json.dumps(schema, indent=1, sort_keys=True) + "\n")
