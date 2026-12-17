"""Print the shape of production's prepared input (after the Gen2 converter and prepare_input)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from prod_run import prepared_request  # noqa: E402

raw = json.loads(Path(sys.argv[1]).read_text())
_, _, prepared = prepared_request(raw)
print(type(prepared).__name__)
items = prepared.items() if isinstance(prepared, dict) else vars(prepared).items()
for key, value in items:
    desc = type(value).__name__
    if hasattr(value, 'shape'):
        desc += f' shape={value.shape} cols={list(value.columns)[:60]}'
    elif isinstance(value, dict):
        first = next(iter(value.items()), None)
        desc += f' len={len(value)} first={str(first)[:900]}'
    elif isinstance(value, list):
        desc += f' len={len(value)} first={str(value[:1])[:400]}'
    else:
        desc += ' ' + str(value)[:200]
    print('##', key, desc)
