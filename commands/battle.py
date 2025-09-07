import discord
from discord.ext import commands
import aiosqlite
import random
import asyncio
from db_manager import DATABASE_PATH, get_player_team
from utils.embeds import create_error_embed, create_success_embed, create_battle_embed, create_matchup_embed
from utils.helpers import get_character_by_id, calculate_character_stats
from commands.team import get_battle_moveset
# --- Import the full battle effects engine ---
from views.effects_logic import apply_attack_effect, process_end_of_turn_status, check_can_attack, STAT_STAGE_MULTIPLIERS

# A fail-safe move if a character runs out of PP
STRUGGLE_MOVE = {"name": "Struggle", "type": "Physical", "power": 50, "accuracy": 100, "pp": 1, "effect": {"type": "recoil", "amount": 25, "chance": 100}}

class BattlePlayer:
    """Represents a player within a battle instance."""
    def __init__(self, member, team, characters_data, abilities_data):
        self.member = member
        self.team = [BattleCharacter(c, self, characters_data, abilities_data) for c in team]
        self.active_character_index = 0
        self.selected_move = None
        self.dm_message = None # To keep track of the DM message

    @property
    def active_character(self):
        return self.team[self.active_character_index]

    @property
    def is_defeated(self):
        return all(char.current_hp <= 0 for char in self.team)

class BattleCharacter:
    """Represents a character within a battle, holding its state."""
    def __init__(self, char_data, owner, characters_data, abilities_data):
        self.owner = owner
        self.base_data = get_character_by_id(char_data['character_id'], characters_data)
        
        self.pc_id = char_data['id']
        self.level = char_data['level']
        self.iv_data = {key: char_data[key] for key in char_data.keys() if key.endswith('_iv')}
        self.equipped_item_id = char_data['equipped_item_id'] if 'equipped_item_id' in char_data.keys() else None

        self.ability_data = abilities_data.get(self.base_data.get('Ability'))
        
        # --- In-battle state tracking ---
        self.stat_stages = {'attack': 0, 'defense': 0, 'sp_attack': 0, 'sp_defense': 0, 'speed': 0}
        self.status_condition = None
        self.status_duration = 0
        self.pp = {}

        stats = calculate_character_stats(self.base_data, self.level, self.iv_data, self.equipped_item_id)
        self.max_hp = self.current_hp = stats['hp']
        self.attack, self.defense = stats['atk'], stats['def']
        self.sp_attack, self.sp_defense, self.speed = stats['sp_atk'], stats['sp_def'], stats['spd']
        
    @property
    def name(self):
        return self.base_data.get('name', 'Unknown')

# --- BATTLE UI VIEWS ---

class ChallengeView(discord.ui.View):
    """View for the initial battle challenge."""
    def __init__(self, challenger, opponent):
        super().__init__(timeout=60.0)
        self.challenger = challenger
        self.opponent = opponent
        self.accepted = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.opponent.id:
            await interaction.response.send_message("This challenge is not for you.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Accept", style=discord.ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.accepted = True
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(content=f"Challenge accepted! The battle will begin shortly.", view=self)
        self.stop()

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.danger)
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.accepted = False
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(content="Challenge declined.", view=self)
        self.stop()

class StartCharacterView(discord.ui.View):
    """A view sent in DMs to select the starting character."""
    def __init__(self, player):
        super().__init__(timeout=45.0)
        self.chosen_index = None
        self.player = player
        for i, char in enumerate(player.team):
            button = discord.ui.Button(label=f"Start with {char.name}", style=discord.ButtonStyle.green, custom_id=str(i))
            async def callback(interaction: discord.Interaction, index=i):
                self.chosen_index = index
                for child in self.children:
                    child.disabled = True
                await interaction.response.edit_message(content=f"You will start with **{self.player.team[index].name}**.", view=self)
                self.stop()
            button.callback = callback
            self.add_item(button)

    async def on_timeout(self):
        self.chosen_index = 0

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.player.member.id:
            await interaction.response.send_message("You cannot control this menu.", ephemeral=True)
            return False
        return True

class AttackSelectionView(discord.ui.View):
    """View sent to players in DMs to choose their attack."""
    def __init__(self, moves, player):
        super().__init__(timeout=45.0)
        self.chosen_attack = None
        self.player = player
        type_emoji = {'Physical': '⚔️', 'Special': '✨'}
        for attack in moves:
            pp_status = f"{player.active_character.pp.get(attack['name'], 0)}/{attack.get('pp', 8)}"
            button = discord.ui.Button(label=f"{attack['name']} ({pp_status})", style=discord.ButtonStyle.primary, custom_id=attack['name'], emoji=type_emoji.get(attack.get('type'), '❓'))
            if player.active_character.pp.get(attack['name'], 0) <= 0:
                button.disabled = True
            
            async def callback(interaction: discord.Interaction, atk=attack):
                self.chosen_attack = atk
                for child in self.children:
                    child.disabled = True
                await interaction.response.edit_message(content=f"You chose **{atk['name']}**! Waiting for opponent...", view=self)
                self.stop()
            button.callback = callback
            self.add_item(button)
    
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.player.member.id:
            await interaction.response.send_message("This is not your battle!", ephemeral=True)
            return False
        return True

class SwitchCharacterView(discord.ui.View):
    """View to select a new character when one is defeated."""
    def __init__(self, player):
        super().__init__(timeout=45.0)
        self.chosen_index = None
        self.player = player
        for i, char in enumerate(player.team):
            if char.current_hp > 0:
                button = discord.ui.Button(label=char.name, style=discord.ButtonStyle.secondary, custom_id=str(i))
                async def callback(interaction: discord.Interaction, index=i):
                    self.chosen_index = index
                    for child in self.children:
                        child.disabled = True
                    await interaction.response.edit_message(content=f"Sending out **{self.player.team[index].name}**.", view=self)
                    self.stop()
                button.callback = callback
                self.add_item(button)
    
    async def on_timeout(self):
        self.chosen_index = next((i for i, char in enumerate(self.player.team) if char.current_hp > 0), 0)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.player.member.id:
            await interaction.response.send_message("You cannot control this switch menu.", ephemeral=True)
            return False
        return True

# --- MAIN BATTLE COG ---

class BattleCog(commands.Cog):
    def __init__(self, bot, characters_data, attacks_data, abilities_data):
        self.bot = bot
        self.characters = characters_data
        self.attacks = attacks_data
        self.abilities = abilities_data
        self.active_battles = set()

    async def _handle_attack(self, attacker, defender, log):
        """Handles a single attack with the new balanced formula and effects."""
        move, att_char, def_char = attacker.selected_move, attacker.active_character, defender.active_character

        if att_char.pp.get(move['name'], 0) > 0:
            att_char.pp[move['name']] -= 1
        else:
            log.append(f"🔴 {att_char.name} has no PP left for {move['name']}!")
            return False, 0 # Fainted status, damage dealt

        effect_data = move.get("effect", {})
        
        strike_data = move.get("strike")
        num_hits = 1
        if isinstance(strike_data, str):
            try:
                min_hits, max_hits = map(int, strike_data.split('-'))
                num_hits = random.randint(min_hits, max_hits)
            except (ValueError, TypeError):
                num_hits = 1
        
        total_damage = 0
        hit_count = 0
        final_crit_status = False

        for i in range(num_hits):
            if def_char.current_hp <= 0:
                break
            hit_count += 1
            
            is_high_crit = effect_data.get("type") == "crit"
            crit_chance = 25.0 if is_high_crit else 6.25
            is_crit = random.randint(1, 100) <= crit_chance
            if is_crit: final_crit_status = True

            is_physical = move.get('type', 'Physical').lower() == 'physical'
            
            att_stat_key = 'attack' if is_physical else 'sp_attack'
            def_stat_key = 'defense' if is_physical else 'sp_defense'
            
            att_stage = att_char.stat_stages.get(att_stat_key, 0)
            def_stage = def_char.stat_stages.get(def_stat_key, 0)

            if effect_data.get("ignore_buff") and def_stage > 0:
                def_stage = 0

            attack_multiplier = STAT_STAGE_MULTIPLIERS.get(att_stage, 1.0)
            defense_multiplier = STAT_STAGE_MULTIPLIERS.get(def_stage, 1.0)

            attack_stat = (att_char.attack if is_physical else att_char.sp_attack) * attack_multiplier
            defense_stat = (def_char.defense if is_physical else def_char.sp_defense) * defense_multiplier
            
            base_dmg = ((((2 * att_char.level / 5) + 2) * move.get('power', 40) * (attack_stat / defense_stat)) / 50) + 2
            
            crit_multiplier = 1.5 if is_crit else 1.0
            random_variance = random.uniform(0.85, 1.0)
            
            dmg = int(base_dmg * crit_multiplier * random_variance)
            dmg = max(1, dmg)
            
            def_char.current_hp = max(0, def_char.current_hp - dmg)
            total_damage += dmg
        
        log_message = f"⚔️ {att_char.name}'s {move['name']} dealt {total_damage} damage!"
        if num_hits > 1: log_message += f" (Hit {hit_count} times!)"
        if final_crit_status: log_message += " 💥 Critical Hit!"
        log.append(log_message)
        
        if def_char.current_hp > 0:
            effect_log = apply_attack_effect(att_char, def_char, move)
            if effect_log:
                log.append(effect_log)
        
        return def_char.current_hp <= 0, total_damage

    async def _handle_faint_and_switch(self, defeated_player, battle_msg, p1, p2, log):
        """Handles the logic when a character faints, prompting in DMs."""
        log.append(f"☠️ {defeated_player.active_character.name} was defeated!")
        await battle_msg.edit(embed=create_battle_embed(p1, p2, log))
        if defeated_player.is_defeated: return

        switch_view = SwitchCharacterView(defeated_player)
        try:
            # Clean up old DM message if it exists
            if defeated_player.dm_message:
                try: await defeated_player.dm_message.delete()
                except (discord.NotFound, discord.Forbidden): pass

            defeated_player.dm_message = await defeated_player.member.send("Your character was defeated! Choose your next character:", view=switch_view)
            await switch_view.wait()
            defeated_player.active_character_index = switch_view.chosen_index
            
            if defeated_player.dm_message:
                try: await defeated_player.dm_message.delete()
                except (discord.NotFound, discord.Forbidden): pass
            defeated_player.dm_message = None

        except discord.Forbidden:
            raise asyncio.CancelledError(f"{defeated_player.member.display_name} has DMs disabled, battle cancelled.")
        
        log.append(f"➡️ {defeated_player.member.display_name} sent out {defeated_player.active_character.name}!")

    @commands.command(name='battle', aliases=['fight'])
    @commands.cooldown(1, 60, commands.BucketType.user)
    async def pvp_battle(self, ctx, opponent: discord.Member):
        challenger = ctx.author
        if opponent.id == challenger.id or opponent.bot:
            return await ctx.send(embed=create_error_embed("Invalid Opponent", "You cannot battle yourself or a bot."))
        if challenger.id in self.active_battles or opponent.id in self.active_battles:
            return await ctx.send(embed=create_error_embed("Battle in Progress", "One of you is already in a battle."))
        
        challenger_team = await get_player_team(challenger.id)
        opponent_team = await get_player_team(opponent.id)

        if not challenger_team: return await ctx.send(embed=create_error_embed("No Team", "You need a valid team to battle."))
        if not opponent_team: return await ctx.send(embed=create_error_embed("Opponent Has No Team", f"{opponent.display_name} has no valid team."))

        p1 = BattlePlayer(challenger, challenger_team, self.characters, self.abilities)
        p2 = BattlePlayer(opponent, opponent_team, self.characters, self.abilities)

        await ctx.send(embed=create_matchup_embed(p1, p2))
        view = ChallengeView(challenger, opponent)
        challenge_msg = await ctx.send(embed=discord.Embed(title="⚔️ Battle Challenge!", description=f"{opponent.mention}, you have been challenged by {challenger.mention}!", color=0xff6b6b), view=view)
        await view.wait()
        
        if view.accepted is not True:
            return await challenge_msg.edit(embed=create_error_embed("Challenge Declined", f"{opponent.display_name} declined."), view=None)
        
        self.active_battles.add(challenger.id); self.active_battles.add(opponent.id)
        try:
            p1_start_view = StartCharacterView(p1)
            p2_start_view = StartCharacterView(p2)
            try:
                p1.dm_message = await p1.member.send("Choose your starting character!", view=p1_start_view)
                p2.dm_message = await p2.member.send("Choose your starting character!", view=p2_start_view)
                await asyncio.gather(p1_start_view.wait(), p2_start_view.wait())
            except discord.Forbidden:
                raise asyncio.CancelledError("A player has DMs disabled, so the battle cannot proceed.")

            p1.active_character_index = p1_start_view.chosen_index
            p2.active_character_index = p2_start_view.chosen_index
            
            # Clean up DM messages after selection
            try: await p1.dm_message.delete(); p1.dm_message = None
            except (discord.NotFound, discord.Forbidden): pass
            try: await p2.dm_message.delete(); p2.dm_message = None
            except (discord.NotFound, discord.Forbidden): pass

            log = [f"➡️ {p1.member.display_name} sent out {p1.active_character.name}!", f"➡️ {p2.member.display_name} sent out {p2.active_character.name}!"]
            battle_msg = await ctx.send(embed=create_battle_embed(p1, p2, log))

            while not p1.is_defeated and not p2.is_defeated:
                p1_moves = await get_battle_moveset(p1.active_character.pc_id, p1.active_character.base_data, p1.active_character.level, self.attacks)
                p2_moves = await get_battle_moveset(p2.active_character.pc_id, p2.active_character.base_data, p2.active_character.level, self.attacks)
                
                for move in p1_moves:
                    if move['name'] not in p1.active_character.pp: p1.active_character.pp[move['name']] = move.get('pp', 5)
                for move in p2_moves:
                    if move['name'] not in p2.active_character.pp: p2.active_character.pp[move['name']] = move.get('pp', 5)

                p1_has_moves = any(p1.active_character.pp.get(m['name'], 0) > 0 for m in p1_moves)
                p2_has_moves = any(p2.active_character.pp.get(m['name'], 0) > 0 for m in p2_moves)

                p1_view, p2_view = AttackSelectionView(p1_moves, p1), AttackSelectionView(p2_moves, p2)
                
                try:
                    await battle_msg.edit(content=f"Waiting for both players to choose their moves in DMs...")
                    p1.dm_message = await p1.member.send(f"Your turn against **{p2.member.display_name}**!", view=p1_view)
                    p2.dm_message = await p2.member.send(f"Your turn against **{p1.member.display_name}**!", view=p2_view)
                    await asyncio.gather(p1_view.wait(), p2_view.wait())
                except discord.Forbidden:
                    raise asyncio.CancelledError("A player has DMs disabled, so the battle cannot proceed.")
                
                p1.selected_move = p1_view.chosen_attack or (p1_moves[0] if p1_has_moves else STRUGGLE_MOVE)
                p2.selected_move = p2_view.chosen_attack or (p2_moves[0] if p2_has_moves else STRUGGLE_MOVE)

                if not p1_view.chosen_attack and p1_has_moves: log.append(f"⚠️ {p1.member.display_name} timed out and will use {p1.selected_move['name']}.")
                if not p2_view.chosen_attack and p2_has_moves: log.append(f"⚠️ {p2.member.display_name} timed out and will use {p2.selected_move['name']}.")

                try: await p1.dm_message.delete(); p1.dm_message = None
                except (discord.NotFound, discord.Forbidden): pass
                try: await p2.dm_message.delete(); p2.dm_message = None
                except (discord.NotFound, discord.Forbidden): pass

                await battle_msg.edit(content="Processing turn...", view=None)
                
                order = sorted([p1, p2], key=lambda p: (p.selected_move.get("priority", 0), p.active_character.speed * STAT_STAGE_MULTIPLIERS.get(p.active_character.stat_stages.get('speed', 0), 1.0)), reverse=True)
                
                for attacker, defender in [(order[0], order[1]), (order[1], order[0])]:
                    if p1.is_defeated or p2.is_defeated: break
                    if attacker.active_character.current_hp <= 0: continue
                    
                    can_attack, status_log = check_can_attack(attacker.active_character)
                    if not can_attack:
                        log.append(status_log)
                        await battle_msg.edit(embed=create_battle_embed(p1, p2, log)); await asyncio.sleep(2.5)
                    else:
                        fainted, damage_dealt = await self._handle_attack(attacker, defender, log)
                        # Handle Recoil
                        if attacker.selected_move.get("effect", {}).get("type") == "recoil":
                            recoil_dmg = int(damage_dealt * (attacker.selected_move["effect"]["amount"] / 100))
                            attacker.active_character.current_hp = max(0, attacker.active_character.current_hp - recoil_dmg)
                            log.append(f"🔻 {attacker.active_character.name} took {recoil_dmg} recoil damage!")
                            if attacker.active_character.current_hp <= 0:
                                await battle_msg.edit(embed=create_battle_embed(p1, p2, log)); await asyncio.sleep(2.5)
                                await self._handle_faint_and_switch(attacker, battle_msg, p1, p2, log)
                        
                        await battle_msg.edit(embed=create_battle_embed(p1, p2, log)); await asyncio.sleep(2.5)
                        if fainted:
                            await self._handle_faint_and_switch(defender, battle_msg, p1, p2, log)
                            await battle_msg.edit(embed=create_battle_embed(p1, p2, log), view=None); await asyncio.sleep(2)
                            break
                
                if p1.is_defeated or p2.is_defeated: break

                end_of_turn_logs = []
                for p in [p1, p2]:
                    if p.active_character.current_hp > 0:
                        eot_log = process_end_of_turn_status(p.active_character)
                        if eot_log:
                            end_of_turn_logs.append(eot_log)
                        if p.active_character.current_hp <= 0:
                            await battle_msg.edit(embed=create_battle_embed(p1, p2, log)); await asyncio.sleep(2.5)
                            await self._handle_faint_and_switch(p, battle_msg, p1, p2, log)

                if end_of_turn_logs:
                    log.extend(end_of_turn_logs)
                    await battle_msg.edit(embed=create_battle_embed(p1, p2, log)); await asyncio.sleep(2.5)
            
            winner = p1 if p2.is_defeated else p2
            await ctx.send(embed=discord.Embed(title="🏆 Battle Over!", description=f"**{winner.member.display_name} is victorious!**", color=0x00ff00))
        
        except Exception as e:
            print(f"Error in pvp_battle: {e}")
            await ctx.send(embed=create_error_embed("Battle Error", str(e) or "An unexpected error occurred and the battle has been cancelled."))
        finally:
            self.active_battles.discard(challenger.id); self.active_battles.discard(opponent.id)

async def setup(bot):
    from data import CHARACTERS, ATTACKS, ABILITIES
    await bot.add_cog(BattleCog(bot, CHARACTERS, ATTACKS, ABILITIES))
