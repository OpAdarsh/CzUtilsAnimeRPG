import discord
from discord.ext import commands
import asyncio

# --- Refactored Imports ---
from db_manager import get_player_team
from utils.embeds import create_error_embed, create_battle_embed, create_matchup_embed
from utils.battle_log_formatter import BattleLogFormatter as LogFormatter
from commands.team import get_battle_moveset
from views.effects_logic import process_end_of_turn_status, check_can_attack, STAT_STAGE_MULTIPLIERS
from abilities import get_ability_manager, initialize_abilities
from utils.battle_engine import execute_move
from utils.battle_models import BattlePlayer # Import shared models
from views.battle_views import AttackSelectionView, SwitchCharacterView, StartCharacterView # Import shared views

# --- Constants ---
STRUGGLE_MOVE = {"name": "Struggle", "type": "Physical", "power": 50, "accuracy": 100, "pp": 1, "effect": {"type": "recoil", "amount": 25, "chance": 100}}
MAX_CONCURRENT_BATTLES = 10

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

class BattleCog(commands.Cog):
    def __init__(self, bot, characters_data, attacks_data, abilities_data):
        self.bot = bot
        self.characters = characters_data
        self.attacks = attacks_data
        self.abilities = abilities_data
        self.active_battles = set()
        self.battle_lock = asyncio.Lock()
        initialize_abilities(abilities_data)

    async def _handle_faint(self, player, opponent, battle_msg, turn_log):
        """Handles the logic for a character fainting, including switching."""
        fainted_char = player.active_character
        if fainted_char.current_hp > 0:
            return False

        ability_mgr = get_ability_manager()
        if ability_mgr:
            can_revive, revival_msg = ability_mgr.check_revival_abilities(fainted_char)
            if can_revive:
                turn_log.append(revival_msg)
                return False # Not truly fainted

        trainer_name = player.member.display_name
        turn_log.append(LogFormatter.format_faint(trainer_name, fainted_char.name))
        
        if player.is_defeated:
            return True # The entire team is defeated

        switch_view = SwitchCharacterView(player)
        try:
            if player.dm_message: await player.dm_message.delete()
            player.dm_message = await player.member.send("Your character fainted! Choose your next character:", view=switch_view)
            await switch_view.wait()
            player.active_character_index = switch_view.chosen_index
            player.selected_move = None # Clear stale move selection
            if player.dm_message: await player.dm_message.delete(); player.dm_message = None
        except discord.Forbidden:
            raise asyncio.CancelledError(f"{player.member.display_name} has DMs disabled, battle cancelled.")
        
        turn_log.append(LogFormatter.format_send_out(trainer_name, player.active_character.name))
        return False # Fainted, but switched successfully

    @commands.command(name='battle', aliases=['fight'])
    @commands.cooldown(1, 15, commands.BucketType.user)
    async def pvp_battle(self, ctx, opponent: discord.Member):
        challenger = ctx.author
        if opponent.id == challenger.id or opponent.bot:
            return await ctx.send(embed=create_error_embed("Invalid Opponent", "You cannot battle yourself or a bot."))

        async with self.battle_lock:
            if len(self.active_battles) >= MAX_CONCURRENT_BATTLES * 2:
                return await ctx.send(embed=create_error_embed("Arenas Full", "All battle arenas are busy. Please try again soon."))
            if challenger.id in self.active_battles or opponent.id in self.active_battles:
                return await ctx.send(embed=create_error_embed("Battle in Progress", "One of you is already in a battle."))
            
            challenger_team_db = await get_player_team(challenger.id)
            opponent_team_db = await get_player_team(opponent.id)

            if not challenger_team_db: return await ctx.send(embed=create_error_embed("No Team", "You need a team to battle."))
            if not opponent_team_db: return await ctx.send(embed=create_error_embed("Opponent Has No Team", f"{opponent.display_name} does not have a team."))
            
            self.active_battles.add(challenger.id); self.active_battles.add(opponent.id)

        try:
            p1 = BattlePlayer(challenger, challenger_team_db, self.characters, self.abilities)
            p2 = BattlePlayer(opponent, opponent_team_db, self.characters, self.abilities)

            await ctx.send(embed=create_matchup_embed(p1, p2))
            view = ChallengeView(challenger, opponent)
            challenge_msg = await ctx.send(f"{opponent.mention}, you have been challenged by {challenger.mention}!", view=view)
            await view.wait()
            
            if view.accepted is not True:
                return await challenge_msg.edit(content="Challenge was not accepted.", view=None)

            p1_start_view = StartCharacterView(p1); p2_start_view = StartCharacterView(p2)
            try:
                p1.dm_message = await p1.member.send("Choose your starting character!", view=p1_start_view)
                p2.dm_message = await p2.member.send("Choose your starting character!", view=p2_start_view)
                await asyncio.gather(p1_start_view.wait(), p2_start_view.wait())
            except discord.Forbidden:
                raise asyncio.CancelledError("A player has DMs disabled.")

            p1.active_character_index = p1_start_view.chosen_index
            p2.active_character_index = p2_start_view.chosen_index
            
            if p1.dm_message: await p1.dm_message.delete(); p1.dm_message = None
            if p2.dm_message: await p2.dm_message.delete(); p2.dm_message = None
            
            log = LogFormatter.format_battle_start(p1.member.display_name, p1.active_character.name, p2.member.display_name, p2.active_character.name)
            battle_msg = await ctx.send(embed=create_battle_embed(p1, p2, log))

            while not p1.is_defeated and not p2.is_defeated:
                turn_log = []
                ability_mgr = get_ability_manager()
                if ability_mgr:
                    start_logs = ability_mgr.check_turn_start_abilities(p1.active_character, p2.active_character) + ability_mgr.check_turn_start_abilities(p2.active_character, p1.active_character)
                    if start_logs: log.extend(start_logs); await battle_msg.edit(embed=create_battle_embed(p1, p2, log))

                p1_moves = await get_battle_moveset(p1.active_character.pc_id, p1.active_character.base_data, p1.active_character.level, self.attacks)
                p2_moves = await get_battle_moveset(p2.active_character.pc_id, p2.active_character.base_data, p2.active_character.level, self.attacks)
                for m in p1_moves: p1.active_character.pp.setdefault(m['name'], m.get('pp', 5))
                for m in p2_moves: p2.active_character.pp.setdefault(m['name'], m.get('pp', 5))
                
                p1_view = AttackSelectionView(p1_moves, p1); p2_view = AttackSelectionView(p2_moves, p2)
                try:
                    await battle_msg.edit(content="Waiting for players to choose their moves in DMs...")
                    p1.dm_message = await p1.member.send(f"Your turn vs **{p2.member.display_name}**!", view=p1_view)
                    p2.dm_message = await p2.member.send(f"Your turn vs **{p1.member.display_name}**!", view=p2_view)
                    await asyncio.gather(p1_view.wait(), p2_view.wait())
                except discord.Forbidden: raise asyncio.CancelledError("A player has DMs disabled.")

                p1.selected_move = p1_view.chosen_attack or (next((m for m in p1_moves if p1.active_character.pp.get(m['name'], 0) > 0), None) or STRUGGLE_MOVE)
                p2.selected_move = p2_view.chosen_attack or (next((m for m in p2_moves if p2.active_character.pp.get(m['name'], 0) > 0), None) or STRUGGLE_MOVE)
                if p1.dm_message: await p1.dm_message.delete(); p1.dm_message = None
                if p2.dm_message: await p2.dm_message.delete(); p2.dm_message = None
                
                order = sorted([p1, p2], key=lambda p: (p.selected_move.get("priority", 0), p.active_character.speed * STAT_STAGE_MULTIPLIERS.get(p.active_character.stat_stages.get('speed', 0), 1.0)), reverse=True)
                
                for attacker, defender in [(order[0], order[1]), (order[1], order[0])]:
                    if p1.is_defeated or p2.is_defeated: break
                    if attacker.active_character.current_hp <= 0: continue
                    
                    can_attack, status_log = check_can_attack(attacker)
                    if not can_attack: log.append(status_log)
                    else:
                        _, damage_dealt, _, _ = execute_move(attacker, defender, log)
                        if attacker.selected_move.get("effect", {}).get("type") == "recoil":
                            recoil_dmg = int(damage_dealt * (attacker.selected_move["effect"]["amount"] / 100))
                            attacker.active_character.current_hp = max(0, attacker.active_character.current_hp - recoil_dmg)
                            log.append(LogFormatter.format_status_damage(attacker.member.display_name, attacker.active_character.name, "recoil", recoil_dmg))

                    await battle_msg.edit(embed=create_battle_embed(p1, p2, log), content=None)
                    
                    if await self._handle_faint(defender, attacker, battle_msg, log): break
                    if await self._handle_faint(attacker, defender, battle_msg, log): break
                
                if p1.is_defeated or p2.is_defeated: break

                eot_logs = [l for p in [p1, p2] if p.active_character.current_hp > 0 and (l := process_end_of_turn_status(p))]
                if ability_mgr: eot_logs.extend(ability_mgr.check_turn_end_abilities(p1.active_character, p2.active_character) + ability_mgr.check_turn_end_abilities(p2.active_character, p1.active_character))
                if eot_logs: log.extend(eot_logs); await battle_msg.edit(embed=create_battle_embed(p1, p2, log))
                
                if await self._handle_faint(p1, p2, battle_msg, log): break
                if await self._handle_faint(p2, p1, battle_msg, log): break

            winner = p1 if p2.is_defeated else p2
            loser = p2 if p1.is_defeated else p1
            log.append(LogFormatter.format_victory(winner.member.display_name))
            await battle_msg.edit(embed=create_battle_embed(p1, p2, log), content=None)
            await ctx.send(embed=discord.Embed(title="🏆 Battle Over!", description=f"**{winner.member.display_name} is victorious!**", color=0x00ff00))
            
            # Dispatch event for tournament cog
            self.bot.dispatch("tournament_match_complete", ctx, winner.member, loser.member)
        
        except asyncio.CancelledError as e: await ctx.send(embed=create_error_embed("Battle Cancelled", str(e)))
        except Exception as e: print(f"Error in pvp_battle: {e}"); await ctx.send(embed=create_error_embed("Battle Error", "An unexpected error occurred."))
        finally:
            self.active_battles.discard(challenger.id)
            if opponent: self.active_battles.discard(opponent.id)

async def setup(bot):
    from data import CHARACTERS, ATTACKS, ABILITIES
    await bot.add_cog(BattleCog(bot, CHARACTERS, ATTACKS, ABILITIES))

