import random
from typing import Tuple, List

from abilities import get_ability_manager
from utils.battle_log_formatter import BattleLogFormatter as LogFormatter
from views.effects_logic import apply_attack_effect, STAT_STAGE_MULTIPLIERS


def _trainer_name(member) -> str:
    return member.display_name if hasattr(member, 'display_name') else str(member)


def _parse_strike(strike_field) -> int:
    """Parse a strike field like '2-5' and return number of hits (>=1)."""
    if isinstance(strike_field, str):
        try:
            min_hits, max_hits = map(int, strike_field.split('-'))
            return max(1, random.randint(min_hits, max_hits))
        except (ValueError, TypeError):
            return 1
    return 1


def execute_move(attacker, defender, move: dict, turn_log: List[str]) -> Tuple[bool, int, int, bool]:
    """
    Executes a move from the attacker's active character against the defender's active character.

    - Handles PP deduction and logs PP depletion when applicable
    - Computes multi-hit, crits, damage with stat stages
    - Applies ability-based outgoing/incoming damage modifiers correctly
    - Applies post-hit move effects (buff/debuff/status/heal), but NOT recoil
    - Appends appropriate log entries

    Returns: (defender_fainted, total_damage, hit_count, final_crit_flag)
    """
    att_char = attacker.active_character
    def_char = defender.active_character
    trainer_name = _trainer_name(attacker.member)

    # PP check and deduction (Struggle bypasses PP requirement)
    if move.get('name') != 'Struggle':
        current_pp = att_char.pp.get(move['name'], 0)
        if current_pp <= 0:
            turn_log.append(LogFormatter.format_pp_depletion(trainer_name, att_char.name, move['name']))
            return False, 0, 0, False
        att_char.pp[move['name']] = current_pp - 1

    # Determine number of hits
    num_hits = _parse_strike(move.get('strike'))

    total_damage = 0
    hit_count = 0
    final_crit_status = False

    for _ in range(num_hits):
        if def_char.current_hp <= 0:
            break

        hit_count += 1

        # Critical hit logic (with ability modification)
        is_high_crit = move.get('effect', {}).get('type') == 'crit'
        base_crit_chance = 25.0 if is_high_crit else 6.25
        ability_mgr = get_ability_manager()
        if ability_mgr:
            base_crit_chance = ability_mgr.modify_critical_hit_chance(att_char, base_crit_chance)

        is_crit = (random.random() * 100) <= base_crit_chance
        if is_crit:
            final_crit_status = True

        # Physical vs Special
        is_physical = move.get('type', 'Physical').lower() == 'physical'
        att_stat_key = 'attack' if is_physical else 'sp_attack'
        def_stat_key = 'defense' if is_physical else 'sp_defense'

        # Stat stage multipliers (with ignore_buffs support)
        att_stage = att_char.stat_stages.get(att_stat_key, 0)
        def_stage = def_char.stat_stages.get(def_stat_key, 0)
        if move.get('effect', {}).get('ignore_buffs') and def_stage > 0:
            def_stage = 0

        attack_multiplier = STAT_STAGE_MULTIPLIERS.get(att_stage, 1.0)
        defense_multiplier = STAT_STAGE_MULTIPLIERS.get(def_stage, 1.0)
        attack_stat = (att_char.attack if is_physical else att_char.sp_attack) * attack_multiplier
        defense_stat = (def_char.defense if is_physical else def_char.sp_defense) * defense_multiplier

        # Base damage formula with random factor
        base_dmg = ((((2 * att_char.level / 5) + 2) * move.get('power', 40) * (attack_stat / (defense_stat or 1))) / 50) + 2
        dmg = int(base_dmg * (1.5 if is_crit else 1.0) * random.uniform(0.85, 1.0))
        dmg = max(1, dmg)

        # Ability-based damage modifications
        if ability_mgr:
            # Correctly pass characters, not player wrappers
            dmg, out_logs = ability_mgr.modify_outgoing_damage(att_char, def_char, move, dmg)
            if out_logs:
                turn_log.extend(out_logs)

            dmg, in_logs = ability_mgr.modify_incoming_damage(def_char, att_char, move, dmg)
            if in_logs:
                turn_log.extend(in_logs)

        # Apply damage
        def_char.current_hp = max(0, def_char.current_hp - dmg)
        total_damage += dmg

    # Attack summary log
    turn_log.append(LogFormatter.format_attack(trainer_name, att_char.name, move['name'], total_damage, hit_count, final_crit_status))

    # Apply post-hit effects (heals always; other effects only if defender survives)
    effect_type = move.get('effect', {}).get('type')
    if effect_type == 'heal':
        heal_log = apply_attack_effect(attacker, defender, move)
        if heal_log:
            turn_log.append(heal_log)
    elif def_char.current_hp > 0:
        effect_log = apply_attack_effect(attacker, defender, move)
        if effect_log:
            turn_log.append(effect_log)

    return def_char.current_hp <= 0, total_damage, hit_count, final_crit_status
