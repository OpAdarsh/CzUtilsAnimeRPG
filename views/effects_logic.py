import random
from utils.battle_log_formatter import BattleLogFormatter as LogFormatter

# Stat stages determine the multiplier for in-battle stat changes.
# A stage of +1 is a 20% boost, +2 is 50%, up to +100% at +4.
STAT_STAGE_MULTIPLIERS = {
    -4: 0.25, -3: 0.33, -2: 0.5, -1: 0.8,
    0: 1.0,
    1: 1.2, 2: 1.5, 3: 1.7, 4: 2.0
}

# Maps status conditions to ability keywords that grant immunity.
IMMUNITY_MAP = {
    'burn': ['magma', 'flame', 'fire'],
    'freeze': ['ice'],
    'paralyze': ['lightning', 'gum-gum'],
    'sleep': [], 
    'poison': ['cyborg', 'steel']
}

def apply_attack_effect(attacker, defender, move):
    """
    Applies the special effect of a move after it hits.
    Handles buffs, debuffs, status, healing, and recoil.
    Returns a log message string if an effect was applied, otherwise None.
    """
    effect_data = move.get("effect")
    if not effect_data or effect_data.get("type") in [None, "none"]:
        return None

    if random.randint(1, 100) > effect_data.get("chance", 100):
        return None

    effect_type = effect_data.get("type")
    attacker_char, defender_char = attacker.active_character, defender.active_character
    attacker_name = attacker.member.display_name if hasattr(attacker.member, 'display_name') else str(attacker.member)
    defender_name = defender.member.display_name if hasattr(defender.member, 'display_name') else str(defender.member)

    if effect_type in ["buff", "debuff"]:
        target_char = attacker_char if effect_type == "buff" else defender_char
        target_name = attacker_name if effect_type == "buff" else defender_name
        stats_to_change = effect_data.get("stat", [])
        if not isinstance(stats_to_change, list):
            stats_to_change = [stats_to_change]

        stages = effect_data.get("stages", 0)
        log_messages = []
        
        for stat in stats_to_change:
            if stat in target_char.stat_stages:
                original_stage = target_char.stat_stages[stat]
                target_char.stat_stages[stat] = max(-4, min(4, original_stage + stages))
                if target_char.stat_stages[stat] != original_stage:
                    log_messages.append(LogFormatter.format_stat_change(target_name, target_char.name, stat, stages, is_buff=(stages > 0)))
        
        return " ".join(log_messages) if log_messages else None
    
    elif effect_type == "status":
        status = effect_data.get("status")
        ability_text = defender_char.base_data.get("Ability", "").lower()
        is_immune = any(keyword in ability_text for keyword in IMMUNITY_MAP.get(status, []))

        if defender_char.status_condition is None and not is_immune:
            defender_char.status_condition = status
            if status in ['burn', 'paralyze', 'poison']: defender_char.status_duration = 2
            elif status == 'freeze': defender_char.status_duration = random.randint(1, 2)
            elif status == 'sleep': defender_char.status_duration = random.randint(1, 3)
            return LogFormatter.format_status_inflicted(defender_name, defender_char.name, status)

    elif effect_type == "heal":
        heal_amount = int(attacker_char.max_hp * (effect_data.get("amount", 0) / 100))
        if attacker_char.current_hp < attacker_char.max_hp:
            attacker_char.current_hp = min(attacker_char.max_hp, attacker_char.current_hp + heal_amount)
            return LogFormatter.format_healing(attacker_name, attacker_char.name, heal_amount)

    return None

def check_can_attack(player):
    """
    Checks if a character can attack based on their status condition.
    Returns (can_attack: bool, log_message: str).
    """
    character = player.active_character
    trainer_name = player.member.display_name if hasattr(player.member, 'display_name') else str(player.member)

    if character.status_condition == 'freeze':
        character.status_duration -= 1
        if character.status_duration < 0:
            character.status_condition = None
            return True, LogFormatter.format_status_recovery(trainer_name, character.name, "freeze")
        return False, f"🧊 {trainer_name}'s {character.name} is frozen solid!"
    
    if character.status_condition == 'sleep':
        character.status_duration -= 1
        if character.status_duration < 0:
            character.status_condition = None
            return True, f"💤 {trainer_name}'s {character.name} woke up!"
        return False, f"💤 {trainer_name}'s {character.name} is fast asleep."

    if character.status_condition == 'paralyze':
        if random.randint(1, 100) <= 25:
            return False, f"⚡ {trainer_name}'s {character.name} is fully paralyzed and can't move!"

    return True, ""

def process_end_of_turn_status(player):
    """
    Applies end-of-turn effects like burn or poison damage.
    Returns a log message if an effect was applied.
    """
    character = player.active_character
    trainer_name = player.member.display_name if hasattr(player.member, 'display_name') else str(player.member)

    if character.current_hp <= 0:
        return None

    log_msg = None
    if character.status_condition == 'burn':
        damage = int(character.max_hp * 0.0625)
        character.current_hp = max(0, character.current_hp - damage)
        log_msg = LogFormatter.format_status_damage(trainer_name, character.name, "burn", damage)
    
    if character.status_condition == 'poison':
        damage = int(character.max_hp * 0.0625)
        character.current_hp = max(0, character.current_hp - damage)
        log_msg = LogFormatter.format_status_damage(trainer_name, character.name, "poison", damage)
        
    if character.status_condition in ['burn', 'poison']:
        character.status_duration -= 1
        if character.status_duration < 0:
            character.status_condition = None

    return log_msg
