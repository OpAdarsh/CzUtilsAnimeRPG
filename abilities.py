import random
import copy
from typing import Dict, Any, Optional, List

class AbilityManager:
    """
    Manages all character abilities in battle.
    Handles passive abilities, triggered abilities, and combat modifiers.
    """
    
    def __init__(self, abilities_data: Dict[str, Any]):
        self.abilities_data = abilities_data
        self.active_effects = {}  # Store active ability effects per character
    
    def get_ability_by_name(self, ability_name: str) -> Optional[Dict[str, Any]]:
        """Get ability data by name."""
        return self.abilities_data.get(ability_name)
    
    def apply_passive_abilities(self, character) -> None:
        """Apply passive ability effects to a character's base stats."""
        if not hasattr(character, 'base_data') or not character.base_data:
            return
        
        ability_name = character.base_data.get('Ability', '').split(':')[0].strip()
        ability_data = self.get_ability_by_name(ability_name)
        
        if not ability_data or ability_data.get('trigger') != 'passive':
            return
        
        # Apply stat boosts
        if 'stat_boosts' in ability_data:
            self._apply_stat_boosts(character, ability_data['stat_boosts'])
        
        # Apply stat penalties (for abilities like Hollow Mask)
        if 'stat_penalties' in ability_data:
            self._apply_stat_penalties(character, ability_data['stat_penalties'])
        
        # Store ability data for later use
        character.ability_effects = ability_data
    
    def _apply_stat_boosts(self, character, stat_boosts: Dict[str, int]) -> None:
        """Apply percentage-based stat boosts to a character."""
        for stat, boost_percent in stat_boosts.items():
            if stat == 'all':
                # Boost all stats
                for stat_name in ['attack', 'defense', 'sp_attack', 'sp_defense', 'speed']:
                    if hasattr(character, stat_name):
                        current_value = getattr(character, stat_name)
                        boosted_value = int(current_value * (1 + boost_percent / 100))
                        setattr(character, stat_name, boosted_value)
                # Boost HP separately
                if hasattr(character, 'max_hp'):
                    character.max_hp = int(character.max_hp * (1 + boost_percent / 100))
                    character.current_hp = character.max_hp
            elif stat == 'hp':
                if hasattr(character, 'max_hp'):
                    character.max_hp = int(character.max_hp * (1 + boost_percent / 100))
                    character.current_hp = character.max_hp
            else:
                if hasattr(character, stat):
                    current_value = getattr(character, stat)
                    boosted_value = int(current_value * (1 + boost_percent / 100))
                    setattr(character, stat, boosted_value)
    
    def _apply_stat_penalties(self, character, stat_penalties: Dict[str, int]) -> None:
        """Apply percentage-based stat penalties to a character."""
        for stat, penalty_percent in stat_penalties.items():
            if hasattr(character, stat):
                current_value = getattr(character, stat)
                penalized_value = int(current_value * (1 - penalty_percent / 100))  # Corrected calculation
                setattr(character, stat, max(1, penalized_value))  # Don't let stats go to 0
    
    def check_revival_abilities(self, character) -> tuple[bool, str]:
        """Check if character can revive from death."""
        if not hasattr(character, 'ability_effects'):
            return False, ""
        
        ability_data = character.ability_effects
        effect = ability_data.get('effect')
        
        # Revival abilities
        if effect in ['revival', 'death_return']:
            uses = ability_data.get('uses', 1)
            if not hasattr(character, 'revival_uses'):
                character.revival_uses = 0
            
            if character.revival_uses < uses:
                character.revival_uses += 1
                revival_hp_percent = ability_data.get('revival_hp_percent', 50)
                character.current_hp = int(character.max_hp * (revival_hp_percent / 100))
                return True, f"✨ {character.name} revives with {revival_hp_percent}% HP!"
        
        return False, ""
    
    def check_turn_start_abilities(self, character, opponent) -> List[str]:
        """Check and apply abilities that trigger at turn start."""
        log_messages = []
        
        if not hasattr(character, 'ability_effects'):
            return log_messages
        
        ability_data = character.ability_effects
        effect = ability_data.get('effect')
        
        # Conqueror's Haki - Intimidation
        if effect == 'intimidation':
            stun_chance = ability_data.get('stun_chance', 0)
            if random.randint(1, 100) <= stun_chance:
                if not hasattr(opponent, 'stunned'):
                    opponent.stunned = True
                    log_messages.append(f"👑 {character.name}'s overwhelming presence stunned {opponent.name}!")
        
        # Medical Ninjutsu - Regeneration and variants
        elif effect in ['regeneration', 'enhanced_regeneration', 'strong_regeneration', 'phoenix_regeneration', 'ultimate_alchemy', 'world_stop']:
            heal_percent = ability_data.get('heal_per_turn', 0)
            if heal_percent > 0 and character.current_hp < character.max_hp:
                heal_amount = int(character.max_hp * (heal_percent / 100))
                character.current_hp = min(character.max_hp, character.current_hp + heal_amount)
                log_messages.append(f"💚 {character.name} regenerated {heal_amount} HP!")
        
        # Eight Gates - Berserker cost
        elif effect == 'berserker':
            hp_cost = ability_data.get('hp_cost_per_turn', 0)
            if hp_cost > 0:
                damage = int(character.max_hp * (hp_cost / 100))
                character.current_hp = max(1, character.current_hp - damage)  # Don't let it kill the character
                ability_name = (character.base_data.get('Ability', '') or '').split(':')[0].strip() or 'their ability'
                log_messages.append(f"🔥 {character.name} takes {damage} damage from {ability_name}!")
        
        # Progressive boost abilities (Bankai Evolution, Battle Instinct)
        elif effect in ['progressive_boost', 'combat_growth']:
            if not hasattr(character, 'boost_stacks'):
                character.boost_stacks = 0
            max_stacks = ability_data.get('max_stacks', 5)  # Default max of 5
            if character.boost_stacks < max_stacks:
                character.boost_stacks += 1
                boost_per_turn = ability_data.get('stat_boost_per_turn', 0)
                # Apply the boost to attack stat
                current_attack = getattr(character, 'attack', 0)
                boosted_attack = int(current_attack * (1 + boost_per_turn / 100))
                setattr(character, 'attack', boosted_attack)
                log_messages.append(f"⚔️ {character.name}'s power grows! (Stack {character.boost_stacks}/{max_stacks})")
        
        return log_messages
    def check_turn_end_abilities(self, character, opponent) -> List[str]:
        """Check and apply abilities that trigger at turn end."""
        log_messages = []
        
        if not hasattr(character, 'ability_effects'):
            return log_messages
        
        ability_data = character.ability_effects
        effect = ability_data.get('effect')
        
        # Sand-Sand Fruit - HP drain
        if effect == 'hp_drain':
            drain_rate = ability_data.get('drain_rate', 0)
            if drain_rate > 0:
                drain_amount = int(opponent.max_hp * (drain_rate / 100))
                opponent.current_hp = max(0, opponent.current_hp - drain_amount)
                character.current_hp = min(character.max_hp, character.current_hp + drain_amount // 2)
                log_messages.append(f"🏜️ {character.name}'s sand drains {drain_amount} HP from {opponent.name}!")
        
        return log_messages
    
    def modify_outgoing_damage(self, attacker, defender, move, base_damage: int) -> tuple[int, List[str]]:
        """Modify outgoing damage based on attacker's abilities."""
        modified_damage = base_damage
        log_messages = []
        
        if not hasattr(attacker, 'ability_effects'):
            return modified_damage, log_messages
        
        ability_data = attacker.ability_effects
        effect = ability_data.get('effect')
        
        # Execute abilities (One Punch, Destruction, Serious Punch)
        if effect in ['execute', 'serious_punch']:
            execute_chance = ability_data.get('execute_chance', 0)
            hp_threshold = ability_data.get('hp_threshold', 25)
            defender_hp_percent = (defender.current_hp / defender.max_hp) * 100
            
            if defender_hp_percent <= hp_threshold and random.randint(1, 100) <= execute_chance:
                modified_damage = defender.current_hp  # Instant defeat
                log_messages.append(f"💥 {attacker.name}'s devastating attack instantly defeats {defender.name}!")
                return modified_damage, log_messages
        
        # Fire enhancement abilities
        if effect in ['fire_enhancement', 'flame_body', 'flame_sword', 'dragon_magic']:
            if move.get('type') == 'Special' or 'fire' in move.get('description', '').lower():
                boost = ability_data.get('damage_boost', 0)
                modified_damage = int(modified_damage * (1 + boost / 100))
                log_messages.append(f"🌋 {attacker.name}'s fire powers boost the attack!")
        
        # General damage boost abilities
        elif effect in ['explosive_sweat', 'curse_king']:
            boost = ability_data.get('damage_boost', 0)
            if boost > 0:
                modified_damage = int(modified_damage * (1 + boost / 100))
                log_messages.append(f"💥 {attacker.name}'s power amplifies the attack!")
        
        # Multi-hit abilities
        elif effect in ['multi_hit', 'petal_storm']:
            multi_chance = ability_data.get('multi_hit_chance', 25)
            if random.randint(1, 100) <= multi_chance:
                modified_damage = int(modified_damage * 1.3)
                log_messages.append(f"🌸 {attacker.name}'s attack hits multiple times!")
        
        # Defense piercing abilities
        elif effect == 'defense_pierce':
            ignore = ability_data.get('defense_ignore', 0)
            if ignore > 0:
                modified_damage = int(modified_damage * (1 + ignore / 100))
            log_messages.append(f"⚒️ {attacker.name}'s attack pierces through defenses!")
        
        return modified_damage, log_messages

    def modify_incoming_damage(self, defender, attacker, move, base_damage: int) -> tuple[int, List[str]]:
        """Modify incoming damage based on defender's abilities."""
        modified_damage = base_damage
        log_messages = []
        
        if not hasattr(defender, 'ability_effects'):
            return modified_damage, log_messages
        
        ability_data = defender.ability_effects
        effect = ability_data.get('effect')
        
        # Damage reduction abilities
        if effect in ['damage_reduction', 'armor_body', 'flame_protection']:
            reduction = ability_data.get('damage_reduction', 0)
            modified_damage = int(modified_damage * (1 - reduction / 100))
            log_messages.append(f"🛡️ {defender.name}'s toughness reduces damage by {reduction}%!")
        
        # Physical damage reduction
        elif effect == 'physical_damage_reduction' and move.get('type') == 'Physical':
            reduction = ability_data.get('damage_reduction', 0)
            modified_damage = int(modified_damage * (1 - reduction / 100))
            log_messages.append(f"🛡️ {defender.name} reduces physical damage by {reduction}%!")
        
        # Immunity abilities
        elif effect == 'immunity_and_counter':
            immunities = ability_data.get('immunities', [])
            move_type = move.get('type', '').lower()
            if move_type in immunities or 'blunt' in immunities:
                modified_damage = int(modified_damage * 0.7)  # 30% damage reduction instead of full immunity
                log_messages.append(f"🤸 {defender.name}'s rubber body absorbs the impact!")
        
        # Damage absorption abilities
        elif effect in ['damage_absorption', 'perfect_absorption']:
            absorption_rate = ability_data.get('absorption_rate', 0)
            absorbed_hp = int(modified_damage * (absorption_rate / 100))
            defender.current_hp = min(defender.max_hp, defender.current_hp + absorbed_hp)
            log_messages.append(f"🌑 {defender.name} absorbs {absorbed_hp} HP!")
        
        # Phase abilities (Kamui, Infinity)
        elif effect in ['phase', 'limitless', 'precognition', 'mochi_control']:
            phase_chance = ability_data.get('phase_chance', ability_data.get('dodge_chance', 0))
            if random.randint(1, 100) <= phase_chance:
                modified_damage = 0
                log_messages.append(f"✨ {defender.name} evades the attack!")
        
        # Repulsion abilities (Paw-Paw Fruit)
        elif effect == 'repulsion':
            repel_chance = ability_data.get('repel_chance', 0)
            if random.randint(1, 100) <= repel_chance:
                reduction = ability_data.get('damage_reduction', 0)
                modified_damage = int(modified_damage * (1 - reduction / 100))
                log_messages.append(f"🐾 {defender.name} repels the attack!")
        
        return modified_damage, log_messages
    
    def modify_critical_hit_chance(self, attacker, base_crit_chance: float) -> float:
        """Modify critical hit chance based on abilities."""
        if not hasattr(attacker, 'ability_effects'):
            return base_crit_chance
        
        ability_data = attacker.ability_effects
        
        # Add crit chance from abilities
        if 'crit_chance' in ability_data:
            base_crit_chance += ability_data['crit_chance']
        
        return base_crit_chance
    
    def modify_accuracy(self, attacker, base_accuracy: int) -> int:
        """Modify accuracy based on abilities."""
        if not hasattr(attacker, 'ability_effects'):
            return base_accuracy
        
        ability_data = attacker.ability_effects
        
        # Add accuracy from abilities
        if 'accuracy_boost' in ability_data:
            base_accuracy += ability_data['accuracy_boost']
        
        return min(100, base_accuracy)  # Cap at 100%
    
    def check_counter_attack(self, defender, attacker, move) -> tuple[bool, str]:
        """Check if defender can counter attack."""
        if not hasattr(defender, 'ability_effects'):
            return False, ""
        
        ability_data = defender.ability_effects
        effect = ability_data.get('effect')
        
        # Flying Thunder God - Teleport counter
        if effect == 'teleport_counter':
            counter_chance = ability_data.get('counter_chance', 0)
            if random.randint(1, 100) <= counter_chance:
                return True, f"⚡ {defender.name} teleports and counter-attacks!"
        
        # Immunity and counter
        elif effect == 'immunity_and_counter':
            counter_chance = ability_data.get('counter_chance', 0)
            if random.randint(1, 100) <= counter_chance:
                return True, f"🤸 {defender.name} stretches and counter-attacks!"
        
        return False, ""
    
    def check_low_hp_abilities(self, character) -> List[str]:
        """Check abilities that trigger when HP is low."""
        log_messages = []
        
        if not hasattr(character, 'ability_effects'):
            return log_messages
        
        ability_data = character.ability_effects
        effect = ability_data.get('effect')
        
        # Low HP boost abilities
        if effect == 'low_hp_boost':
            hp_threshold = ability_data.get('hp_threshold', 50)
            hp_percentage = (character.current_hp / character.max_hp) * 100
            
            if hp_percentage <= hp_threshold and not getattr(character, 'low_hp_boosted', False):
                stat_boosts = ability_data.get('stat_boosts', {})
                self._apply_temporary_stat_boosts(character, stat_boosts)
                character.low_hp_boosted = True
                log_messages.append(f"💥 {character.name}'s power awakens in desperation!")
        
        return log_messages
    
    def _apply_temporary_stat_boosts(self, character, stat_boosts: Dict[str, int]) -> None:
        """Apply temporary stat boosts that stack with base stats."""
        for stat, boost_percent in stat_boosts.items():
            if stat == 'all':
                # Boost all combat stats
                for stat_name in ['attack', 'defense', 'sp_attack', 'sp_defense', 'speed']:
                    if hasattr(character, stat_name):
                        current_value = getattr(character, stat_name)
                        boosted_value = int(current_value * (1 + boost_percent / 100))
                        setattr(character, stat_name, boosted_value)
            elif hasattr(character, stat):
                current_value = getattr(character, stat)
                boosted_value = int(current_value * (1 + boost_percent / 100))
                setattr(character, stat, boosted_value)
    
    def check_battle_start_abilities(self, character, opponent) -> List[str]:
        """Check abilities that trigger at battle start."""
        log_messages = []
        
        if not hasattr(character, 'ability_effects'):
            return log_messages
        
        ability_data = character.ability_effects
        effect = ability_data.get('effect')
        
        # Stat debuff abilities (like Mangekyou Sharingan)
        if effect == 'stat_debuff':
            stat_debuffs = ability_data.get('stat_debuffs', {})
            for stat, debuff_percent in stat_debuffs.items():
                if hasattr(opponent, stat):
                    current_value = getattr(opponent, stat)
                    debuffed_value = int(current_value * (1 + debuff_percent / 100))  # debuff_percent is negative
                    setattr(opponent, stat, max(1, debuffed_value))  # Don't let stats go to 0
                    log_messages.append(f"👁️ {character.name}'s genjutsu weakens {opponent.name}'s {stat}!")
        # Illusion (accuracy debuff intent, log only as accuracy is not simulated in hits yet)
        elif effect == 'illusion':
            acc_debuff = ability_data.get('accuracy_debuff', 0)
            log_messages.append(f"🌀 {character.name}'s illusions disorient {opponent.name} (-{acc_debuff}% accuracy intent).")
        
        return log_messages
    
    def apply_status_effects_from_ability(self, attacker, defender, move) -> List[str]:
        """Apply status effects that come from abilities, not moves."""
        log_messages = []
        
        if not hasattr(attacker, 'ability_effects'):
            return log_messages
        
        ability_data = attacker.ability_effects
        
        # Status chance abilities
        if 'status_chance' in ability_data:
            for status, chance in ability_data['status_chance'].items():
                if random.randint(1, 100) <= chance:
                    if not hasattr(defender, 'status_condition') or defender.status_condition is None:
                        defender.status_condition = status
                        if status == 'burn':
                            defender.status_duration = 3
                            log_messages.append(f"🔥 {defender.name} is burned by {attacker.name}'s ability!")
                        elif status == 'freeze':
                            defender.status_duration = 2
                            log_messages.append(f"🧊 {defender.name} is frozen by {attacker.name}'s ability!")
                        elif status == 'paralyze':
                            defender.status_duration = 2
                            log_messages.append(f"⚡ {defender.name} is paralyzed by {attacker.name}'s ability!")
        
        # Special abilities triggered on attack
        effect = ability_data.get('effect')
        
        # Petrification (Love-Love Fruit)
        if effect == 'petrification':
            petrify_chance = ability_data.get('petrify_chance', 0)
            if random.randint(1, 100) <= petrify_chance:
                if not hasattr(defender, 'status_condition') or defender.status_condition is None:
                    defender.status_condition = 'petrified'
                    defender.status_duration = 2
                    log_messages.append(f"🗿 {defender.name} is petrified by {attacker.name}'s beauty!")
        
        return log_messages

# Global ability manager instance
ability_manager = None

def initialize_abilities(abilities_data: Dict[str, Any]) -> None:
    """Initialize the global ability manager."""
    global ability_manager
    ability_manager = AbilityManager(abilities_data)

def get_ability_manager() -> AbilityManager:
    """Get the global ability manager instance."""
    return ability_manager
