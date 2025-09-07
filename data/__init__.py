import json
from pathlib import Path

# Use pathlib to create an absolute path to the data directory.
# This makes file loading reliable, no matter where the bot script is run from.
DATA_DIR = Path(__file__).parent

def load_json_data(filename: str) -> dict:
    """Loads a JSON file from the data directory, with error handling."""
    file_path = DATA_DIR / filename
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        print(f"ERROR: Data file not found: {filename}. A critical feature might fail.")
        return {}
    except json.JSONDecodeError:
        print(f"ERROR: Invalid JSON in {filename}. Please validate the file.")
        return {}

# Load all game data into constants when this package is imported by main.py
CHARACTERS = load_json_data('characters.json')
ITEMS = load_json_data('items.json')
ABILITIES = load_json_data('abilities.json')
ATTACKS = load_json_data('attacks.json')
RANKS = load_json_data('ranks.json')

print("✅ All game data files loaded into memory.")

