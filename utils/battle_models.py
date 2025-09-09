import random
import discord

from utils.helpers import get_character_by_id, calculate_character_stats
from abilities import get_ability_manager

class BattleCharacter:
    """Represents a character within a battle, holding its dynamic state."""
    def __init__(self, char_data, owner, is_ai=False, characters_data=None, abilities_data=None):
        self.owner = owner
        self.characters_data = characters_data
        self.stat_stages = {'attack': 0, 'defense': 0, 'sp_attack': 0, 'sp_defense': 0, 'speed': 0}
        self.status_condition = None
        self.status_duration = 0
        self.pp = {}
        
        if is_ai:
            # AI characters are generated from base data, not from the database
            self.pc_id = f"ai_{char_data['id']}_{random.randint(1000, 9999)}"
            self.char_id = char_data['id']
            self.level = char_data['level']
            self.base_data = get_character_by_id(self.char_id, self.characters_data)
            self.iv_data = char_data['ivs']
            self.equipped_item_id = char_data.get('equipped_item', {}).get('id')
        else:
            # Player characters are loaded from database rows
            self.pc_id = char_data['id']
            self.char_id = char_data['character_id']
            self.level = char_data['level']
            self.base_data = get_character_by_id(self.char_id, self.characters_data)
            self.iv_data = {key: char_data[key] for key in char_data.keys() if key.endswith('_iv')}
            self.equipped_item_id = char_data['equipped_item_id'] if 'equipped_item_id' in char_data.keys() else None

        self.ability_data = abilities_data.get(self.base_data.get('Ability')) if abilities_data else None
        
        # Calculate final stats including IVs, level, and items
        stats = calculate_character_stats(self.base_data, self.level, self.iv_data, self.equipped_item_id)
        self.max_hp = self.current_hp = stats['hp']
        self.attack, self.defense = stats['atk'], stats['def']
        self.sp_attack, self.sp_defense, self.speed = stats['sp_atk'], stats['sp_def'], stats['spd']
        
        # Apply any passive abilities that modify base stats at the start of a battle
        ability_mgr = get_ability_manager()
        if ability_mgr:
            ability_mgr.apply_passive_abilities(self)

    @property
    def name(self):
        """Returns the character's name from its base data."""
        return self.base_data.get('name', 'Unknown')

class BattlePlayer:
    """Represents a human player within a battle instance."""
    def __init__(self, member: discord.Member, team_data: list, characters_data: dict, abilities_data: dict):
        self.member = member
        self.team = [BattleCharacter(c, self, characters_data=characters_data, abilities_data=abilities_data) for c in team_data]
        self.active_character_index = 0
        self.selected_move = None
        self.dm_message = None

    @property
    def active_character(self) -> BattleCharacter:
        """Returns the currently active character for the player."""
        return self.team[self.active_character_index]

    @property
    def is_defeated(self) -> bool:
        """Checks if all characters on the player's team have been defeated."""
        return all(char.current_hp <= 0 for char in self.team)

class AIPlayer(BattlePlayer):
    """Represents an AI opponent, inheriting from BattlePlayer but with a simplified member attribute."""
    def __init__(self, team_data: list, characters_data: dict, abilities_data: dict):
        # The AI doesn't have a real Discord member, so we create a mock one.
        class MockMember:
            display_name = "CzUtils AI"
            id = 0

        super().__init__(MockMember(), team_data, characters_data, abilities_data)
        # AI characters need the is_ai flag to be handled correctly by BattleCharacter
        self.team = [BattleCharacter(c, self, is_ai=True, characters_data=characters_data, abilities_data=abilities_data) for c in team_data]
