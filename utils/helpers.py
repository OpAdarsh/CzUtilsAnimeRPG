import json
from datetime import datetime, timedelta
from utils.constants import PULL_RATES, IV_TIERS
from data import ITEMS

# Pre-process items for faster lookups by ID, making it globally accessible
ITEMS_BY_ID = {item['id']: item for category in ITEMS.values() for item in category.values()}

# --- FORMATTING HELPERS ---

def format_number(number):
    """Format large numbers with commas."""
    return f"{number:,}"

def format_time(seconds):
    """Format seconds into human readable time."""
    if seconds < 60:
        return f"{int(seconds)}s"
    elif seconds < 3600:
        minutes = int(seconds // 60)
        remaining_seconds = int(seconds % 60)
        return f"{minutes}m {remaining_seconds}s"
    else:
        hours = int(seconds // 3600)
        remaining_minutes = int((seconds % 3600) // 60)
        return f"{hours}h {remaining_minutes}m"

# --- DATA RETRIEVAL HELPERS ---

def get_rarity_color(rarity):
    """Get a consistent Discord color for a given character rarity."""
    colors = {
        'Common': 0x95a5a6,
        'Rare': 0x2ecc71,
        'Epic': 0x9b59b6,
        'Legendary': 0xf1c40f,
        'Mythic': 0xe74c3c,
        'Divine': 0x3498db
    }
    return colors.get(rarity, 0x95a5a6)

def get_character_rarity_rates():
    """Get character pull rates from the constants file."""
    return PULL_RATES

def get_character_by_id(character_id, characters_dict):
    """Get a character's data by its ID from the main characters dictionary."""
    for name, data in characters_dict.items():
        if data.get('id') == character_id:
            char_data = data.copy()
            char_data['name'] = name  # Add the name for easy access
            return char_data
    return None

def get_character_by_name(name, characters_dict):
    """Get character data by name (case-insensitive, partial match)."""
    name_lower = name.lower()
    for char_name, char_data in characters_dict.items():
        if name_lower in char_name.lower():
            char_data_with_name = char_data.copy()
            char_data_with_name['name'] = char_name
            return char_data_with_name
    return None

def get_player_rank(points, ranks_data):
    """Get player rank information based on points using the pre-loaded ranks data."""
    ranks = ranks_data.get('ranks', [])
    if not ranks:
        return {'name': 'Rookie', 'icon': '🛡️', 'min_points': 0, 'max_points': 99, 'battle_reward_min': 20, 'battle_reward_max': 30}
    for rank in ranks:
        if rank['min_points'] <= points <= rank['max_points']:
            return rank
    return ranks[-1] if ranks else None

# --- CALCULATION HELPERS ---

def calculate_character_stats(character, level, individual_ivs=None, equipped_item_id=None):
    """
    Calculate character stats, including a temporary boost from one equipped item.
    """
    if individual_ivs is None: individual_ivs = {}
    
    # Create a temporary boosts dictionary based on the equipped item
    boosts = {}
    if equipped_item_id:
        item = ITEMS_BY_ID.get(equipped_item_id)
        if item and item.get('category') == 'stat_boosters':
            stat_to_boost = item.get('stat', '').lower().replace('.', '').replace('sp_atk', 'spatk').replace('sp_def', 'spdef')
            boost_value = item.get('value', 0)
            boost_column = f"{stat_to_boost}_boost"
            boosts[boost_column] = boost_value

    stat_map = {
        'hp': ('HP', 'hp_iv'), 'atk': ('ATK', 'attack_iv'),
        'def': ('DEF', 'defense_iv'), 'sp_atk': ('SP_ATK', 'sp_attack_iv'),
        'sp_def': ('SP_DEF', 'sp_defense_iv'), 'spd': ('SPD', 'speed_iv')
    }
    
    final_stats = {}
    for stat_key, (base_key, iv_key) in stat_map.items():
        base = character.get(base_key, 100)
        iv = individual_ivs.get(iv_key, 0)
        
        boost_column_name = f"{stat_key.replace('_', '')}_boost"
        boost_value = boosts.get(boost_column_name, 0)

        if stat_key == 'hp':
            stat_value = int(((2 * base + iv) * level) / 100) + level + 10
        else:
            stat_value = int(((2 * base + iv) * level) / 100) + 5
        
        final_stats[stat_key] = int(stat_value * (1 + boost_value / 100))

    return final_stats

def calculate_xp_needed(level):
    """Calculate XP needed for the next level."""
    return level * 100 + 50

# --- IV GENERATION HELPERS ---

def iv_percentage_from_ivs(ivs: dict) -> float:
    """Compute IV percentage from a dict with 6 IV values (hp_iv..speed_iv)."""
    total_points = (
        ivs.get('hp_iv', 0) + ivs.get('attack_iv', 0) + ivs.get('defense_iv', 0) +
        ivs.get('sp_attack_iv', 0) + ivs.get('sp_defense_iv', 0) + ivs.get('speed_iv', 0)
    )
    return (total_points / 186.0) * 100.0


def generate_ivs_from_percentage(iv_percentage: float) -> dict:
    """Generate an IV spread matching a target percentage (approximate)."""
    total_points = 186
    target_points = int((iv_percentage / 100.0) * total_points)
    ivs = [0] * 6
    points_left = target_points
    from random import randint
    while points_left > 0:
        idx = randint(0, 5)
        if ivs[idx] < 31:
            ivs[idx] += 1
            points_left -= 1
    return {
        'hp_iv': ivs[0], 'attack_iv': ivs[1], 'defense_iv': ivs[2],
        'sp_attack_iv': ivs[3], 'sp_defense_iv': ivs[4], 'speed_iv': ivs[5]
    }


def generate_ivs_in_range(min_percent: float, max_percent: float):
    """Generate an IV spread with percentage chosen uniformly in [min_percent, max_percent].
    Returns (iv_dict, iv_percentage).
    """
    import random as _random
    target_percentage = _random.uniform(min_percent, max_percent)
    ivs = generate_ivs_from_percentage(target_percentage)
    return ivs, iv_percentage_from_ivs(ivs)


def generate_ivs_weighted():
    """Generate an IV spread based on IV_TIERS weighted chances. Returns (iv_dict, iv_percentage)."""
    import random as _random
    rand = _random.random() * 100
    cumulative = 0.0
    min_p = None
    max_p = None
    for tier in IV_TIERS:
        cumulative += float(tier.get('chance', 0))
        if rand <= cumulative:
            min_p, max_p = tier['range']
            break
    if min_p is None or max_p is None:
        min_p, max_p = (10.0, 48.99)
    return generate_ivs_in_range(min_p, max_p)

