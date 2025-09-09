import json
from pathlib import Path

HERE = Path(__file__).parent


def _load_json(filename: str):
    path = HERE / filename
    try:
        with path.open('r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        # Provide safe defaults if file missing or malformed
        if filename == 'ranks.json':
            return {"ranks": []}
        return {}


# Expose JSON content as module-level variables
CHARACTERS = _load_json('characters.json')
ITEMS = _load_json('items.json')
ATTACKS = _load_json('attacks.json')
ABILITIES = _load_json('abilities.json')
RANKS = _load_json('ranks.json')

__all__ = ['CHARACTERS', 'ITEMS', 'ATTACKS', 'ABILITIES', 'RANKS']
