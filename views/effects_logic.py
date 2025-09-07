import random

# Stat stages determine the multiplier for in-battle stat changes.
# A stage of +1 is a 20% boost, +2 is 50%, up to +100% at +4.
STAT_STAGE_MULTIPLIERS = {
    -4: 0.25, -3: 0.33, -2: 0.5, -1: 0.8,
    0: 1.0,
    1: 1.2, 2: 1.5, 3: 1.7, 4: 2.0
}

# Maps status conditions to ability keywords that grant immunity.
# The keys in the ability string will be checked (case-insensitive).
IMMUNITY_MAP = {
    'burn': ['magma', 'flame', 'fire'],
    'freeze': ['ice'],
    'paralyze': ['lightning', 'gum-gum'],
    'sleep': [], # No immunities for sleep have been defined yet
    'poison': ['cyborg', 'steel'] # Example immunities for poison
}

def apply_attack_effect(attacker, defender, move):
    """
    Applies the special effect of a move after it hits.
    Handles buffs, debuffs, status, healing, and recoil.
    Returns a log message string if an effect was applied, otherwise None.
    """
    effect_data = move.get("effect")
    if not effect_data:
        return None

    effect_type = effect_data.get("type")
    # Safely ignore moves with no intended effect
    if effect_type is None or effect_type == "none":
        return None

    # Check if the effect triggers based on its chance
    if random.randint(1, 100) > effect_data.get("chance", 100):
        return None

    # --- Buffs and Debuffs ---
    if effect_type in ["buff", "debuff"]:
        target = attacker if effect_type == "buff" else defender
        stats_to_change = effect_data.get("stat")
        if not isinstance(stats_to_change, list):
            stats_to_change = [stats_to_change] # Allow for single or multiple stat changes

        stages = effect_data.get("stages", 0)
        log_messages = []
        
        for stat in stats_to_change:
            # Ignore non-standard stats like 'hp' for stage changes
            if stat in target.stat_stages:
                original_stage = target.stat_stages[stat]
                target.stat_stages[stat] = max(-4, min(4, original_stage + stages))
                
                if target.stat_stages[stat] != original_stage:
                    change = "rose" if stages > 0 else "fell"
                    log_messages.append(f"{target.name}'s {stat.replace('_', ' ')} {change}!")
        
        return "✨ " + " ".join(log_messages) if log_messages else None
    
    # --- Status Conditions ---
    elif effect_type == "status":
        status = effect_data.get("status")
        ability_text = defender.base_data.get("Ability", "").lower()
        is_immune = any(keyword in ability_text for keyword in IMMUNITY_MAP.get(status, []))

        if defender.status_condition is None and not is_immune:
            defender.status_condition = status
            if status in ['burn', 'paralyze', 'poison']:
                defender.status_duration = 2
            elif status == 'freeze':
                defender.status_duration = random.randint(1, 2)
            elif status == 'sleep':
                defender.status_duration = random.randint(1, 3)
            return f"❗ {defender.name} was afflicted with {status}!"

    # --- Healing ---
    elif effect_type == "heal":
        heal_amount = int(attacker.max_hp * (effect_data.get("amount", 0) / 100))
        if attacker.current_hp < attacker.max_hp:
            attacker.current_hp = min(attacker.max_hp, attacker.current_hp + heal_amount)
            return f"💚 {attacker.name} healed for {heal_amount} HP!"

    return None

def check_can_attack(character):
    """
    Checks if a character can attack based on their status condition.
    Returns (can_attack: bool, log_message: str).
    """
    if character.status_condition == 'freeze':
        character.status_duration -= 1
        if character.status_duration < 0:
            character.status_condition = None
            return True, f"🧊 {character.name} broke free from the ice!"
        return False, f"🧊 {character.name} is frozen solid!"
    
    if character.status_condition == 'sleep':
        character.status_duration -= 1
        if character.status_duration < 0:
            character.status_condition = None
            return True, f"💤 {character.name} woke up!"
        return False, f"💤 {character.name} is fast asleep."

    if character.status_condition == 'paralyze':
        if random.randint(1, 100) <= 25:
            return False, f"⚡ {character.name} is fully paralyzed and can't move!"

    return True, ""

def process_end_of_turn_status(character):
    """
    Applies end-of-turn effects like burn or poison damage.
    Returns a log message if an effect was applied.
    """
    if character.current_hp <= 0:
        return None

    if character.status_condition == 'burn':
        damage = int(character.max_hp * 0.0625) # Standard 1/16th burn damage
        character.current_hp = max(0, character.current_hp - damage)
        log_msg = f"🔥 {character.name} took {damage} damage from its burn!"
        character.status_duration -= 1
        if character.status_duration < 0:
            character.status_condition = None
        return log_msg
    
    if character.status_condition == 'poison':
        damage = int(character.max_hp * 0.0625) # Same damage as burn for now
        character.current_hp = max(0, character.current_hp - damage)
        log_msg = f"🤢 {character.name} took {damage} damage from poison!"
        character.status_duration -= 1
        if character.status_duration < 0:
            character.status_condition = None
        return log_msg
        
    return None
