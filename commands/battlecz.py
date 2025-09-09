import discord
from discord.ext import commands
import aiosqlite
import random
import asyncio

# --- Refactored Imports ---
from db_manager import DATABASE_PATH, get_player, get_player_team
from utils.embeds import create_error_embed, create_success_embed, create_battle_embed, create_matchup_embed
from utils.helpers import get_player_rank, generate_ivs_in_range
from utils.battle_log_formatter import BattleLogFormatter as LogFormatter
from commands.team import get_battle_moveset
from views.effects_logic import process_end_of_turn_status, check_can_attack, STAT_STAGE_MULTIPLIERS
from abilities import get_ability_manager, initialize_abilities
from utils.battle_engine import execute_move
from utils.battle_models import BattlePlayer, AIPlayer  # Import shared models
from views.battle_views import AttackSelectionView, SwitchCharacterView, StartCharacterView # Import shared views

# --- Constants ---
STRUGGLE_MOVE = {"name": "Struggle", "type": "Physical", "power": 50, "accuracy": 100, "pp": 1, "effect": {"type": "recoil", "amount": 25, "chance": 100}}
MAX_CONCURRENT_BATTLES = 10 # Global limit for all battle types

class BattleCZCog(commands.Cog):
    def __init__(self, bot, characters_data, attacks_data, ranks_data, abilities_data, items_data):
        self.bot = bot
        self.characters = characters_data
        self.attacks = attacks_data
        self.ranks_data = ranks_data
        self.abilities = abilities_data
        self.items_data = items_data
        self.active_battles = set()
        self.battle_lock = asyncio.Lock()
        
        initialize_abilities(abilities_data)

    def generate_ai_team(self, player_team_data, player_rank_points):
        # This logic remains specific to the PvE experience
        player_levels = sorted([c['level'] for c in player_team_data], reverse=True)
        rank_info = get_player_rank(player_rank_points, self.ranks_data)
        weights = {'Common': 10, 'Rare': 25, 'Epic': 35, 'Legendary': 20, 'Mythic': 8, 'Divine': 2}
        if rank_info['name'] in ['Gold Champion', 'Platinum Master']: weights.update({'Legendary': 30, 'Mythic': 15})
        elif rank_info['name'] in ['Diamond Elite', 'Legendary Hero']: weights.update({'Legendary': 35, 'Mythic': 25, 'Divine': 5})
        
        # Helper to find items for AI
        items_by_id = {item['id']: item for category in self.items_data.values() for item in category.values()}
        stat_boosters = [item for item in self.items_data.get('stat_boosters', {}).values()]

        player_equipped_items = [items_by_id.get(c['equipped_item_id']) for c in player_team_data if 'equipped_item_id' in c.keys() and c['equipped_item_id']]
        
        ai_team = []
        for i in range(len(player_team_data)):
            rarity = random.choices(list(weights.keys()), weights=list(weights.values()), k=1)[0]
            possible_chars = [c for c in self.characters.values() if c.get('Rarity') == rarity] or list(self.characters.values())
            base_char = random.choice(possible_chars).copy()
            ai_level = max(1, min(100, player_levels[i] + random.randint(-1, 4)))
            ivs, _ = generate_ivs_in_range(80, 95)
            ai_char_data = {**base_char, 'level': ai_level, 'ivs': ivs}
            if i < len(player_equipped_items) and (player_item := player_equipped_items[i]):
                if possible_ai_items := [item for item in stat_boosters if item['rarity'] == player_item['rarity']]:
                    ai_char_data['equipped_item'] = random.choice(possible_ai_items)
            ai_team.append(ai_char_data)
        return ai_team

    async def _handle_faint_and_switch(self, defeated_player, msg, log, player, ai):
        trainer_name = defeated_player.member.display_name
        log.append(LogFormatter.format_faint(trainer_name, defeated_player.active_character.name))
        await msg.edit(embed=create_battle_embed(player, ai, log), content=None)
        await asyncio.sleep(2.5) # Give time for players to see the faint message
        
        if defeated_player.is_defeated: return
        
        if isinstance(defeated_player, BattlePlayer):
            switch_view = SwitchCharacterView(defeated_player)
            await msg.edit(content="Your character was defeated! Choose your next character:", view=switch_view)
            await switch_view.wait()
            defeated_player.active_character_index = switch_view.chosen_index
        else: # AI switches automatically
            defeated_player.active_character_index = next((i for i, c in enumerate(defeated_player.team) if c.current_hp > 0), 0)
        
        log.append(LogFormatter.format_send_out(trainer_name, defeated_player.active_character.name))

    def _ai_choose_move(self, ai_char, player_char, ai_moves, turn_num):
        # This logic is unique to the AI and stays here
        available_moves = [m for m in ai_moves if ai_char.pp.get(m['name'], 0) > 0]
        if not available_moves: return STRUGGLE_MOVE

        healing_moves = [m for m in available_moves if m.get("effect", {}).get("type") == "heal"]
        if healing_moves and ai_char.current_hp / ai_char.max_hp < 0.5:
            return max(healing_moves, key=lambda m: m["effect"].get("amount", 0))

        if turn_num == 1 and ai_char.speed > player_char.speed:
            buff_moves = [m for m in available_moves if m.get("effect", {}).get("type") == "buff"]
            if buff_moves and random.random() < 0.4: return random.choice(buff_moves)

        if not player_char.status_condition:
            status_moves = [m for m in available_moves if m.get("effect", {}).get("type") == "status"]
            if status_moves and random.random() < 0.35: return random.choice(status_moves)
        
        best_move, max_dmg = None, -1
        for move in available_moves:
            if move.get("power", 0) == 0: continue
            is_physical = move.get('type', 'Physical').lower() == 'physical'
            attack_stat = ai_char.attack * STAT_STAGE_MULTIPLIERS.get(ai_char.stat_stages.get('attack', 0)) if is_physical else ai_char.sp_attack * STAT_STAGE_MULTIPLIERS.get(ai_char.stat_stages.get('sp_attack', 0))
            defense_stat = player_char.defense * STAT_STAGE_MULTIPLIERS.get(player_char.stat_stages.get('defense', 0)) if is_physical else player_char.sp_defense * STAT_STAGE_MULTIPLIERS.get(player_char.stat_stages.get('sp_defense', 0))
            est_dmg = (attack_stat / (defense_stat + 1)) * move.get('power', 0)
            if est_dmg > max_dmg: max_dmg, best_move = est_dmg, move

        return best_move or random.choice(available_moves)

    @commands.command(name='battlecz')
    @commands.cooldown(1, 30, commands.BucketType.user)
    async def battle_cz(self, ctx):
        async with self.battle_lock:
            if len(self.active_battles) >= MAX_CONCURRENT_BATTLES:
                return await ctx.send(embed=create_error_embed("Arenas Full", "The AI battle arenas are at full capacity. Please try again in a moment."))
            if ctx.author.id in self.active_battles: 
                return await ctx.send(embed=create_error_embed("Battle in Progress", "You are already in a battle."))
            
            p_record = await get_player(ctx.author.id, ctx.author.name)
            p_team_db = await get_player_team(ctx.author.id)
            if not p_team_db: 
                return await ctx.send(embed=create_error_embed("No Team", "You must set a team with `!team add` first."))

            self.active_battles.add(ctx.author.id)

        try:
            player = BattlePlayer(ctx.author, p_team_db, self.characters, self.abilities)
            ai = AIPlayer(self.generate_ai_team(p_team_db, p_record['rank_points']), self.characters, self.abilities)
            
            await ctx.send(embed=create_matchup_embed(player, ai))
            
            start_view = StartCharacterView(player)
            start_msg = await ctx.send("Choose your starting character!", view=start_view)
            await start_view.wait()
            player.active_character_index = start_view.chosen_index
            await start_msg.delete()

            log = LogFormatter.format_battle_start(player.member.display_name, player.active_character.name, ai.member.display_name, ai.active_character.name)
            turns = 0
            msg = await ctx.send(embed=create_battle_embed(player, ai, log))

            while not player.is_defeated and not ai.is_defeated:
                turns += 1
                log.append(LogFormatter.format_turn_separator(turns))
                
                ability_mgr = get_ability_manager()
                if ability_mgr:
                    start_logs = ability_mgr.check_turn_start_abilities(player.active_character, ai.active_character) + ability_mgr.check_turn_start_abilities(ai.active_character, player.active_character)
                    if start_logs:
                        log.extend(start_logs)
                        await msg.edit(embed=create_battle_embed(player, ai, log)); await asyncio.sleep(2)

                player_moves = await get_battle_moveset(player.active_character.pc_id, player.active_character.base_data, player.active_character.level, self.attacks)
                for move in player_moves: player.active_character.pp.setdefault(move['name'], move.get('pp', 5))
                
                attack_view = AttackSelectionView(player_moves, player)
                await msg.edit(content=f"{ctx.author.mention}, choose your move!", view=attack_view)
                await attack_view.wait()
                player.selected_move = attack_view.chosen_attack or (next((m for m in player_moves if player.active_character.pp.get(m['name'], 0) > 0), None) or STRUGGLE_MOVE)
                
                await msg.edit(content="Processing turn...", view=None)
                
                ai_moves = await get_battle_moveset(ai.active_character.pc_id, ai.active_character.base_data, ai.active_character.level, self.attacks)
                for move in ai_moves: ai.active_character.pp.setdefault(move['name'], move.get('pp', 5))
                ai.selected_move = self._ai_choose_move(ai.active_character, player.active_character, ai_moves, turns)

                order = sorted([player, ai], key=lambda p: (p.selected_move.get("priority", 0), p.active_character.speed * STAT_STAGE_MULTIPLIERS.get(p.active_character.stat_stages.get('speed', 0), 1.0)), reverse=True)
                
                for attacker, defender in [(order[0], order[1]), (order[1], order[0])]:
                    if player.is_defeated or ai.is_defeated: break
                    if attacker.active_character.current_hp <= 0: continue
                    
                    can_attack, status_log = check_can_attack(attacker)
                    if not can_attack: log.append(status_log)
                    else:
                        fainted, damage_dealt, _, _ = execute_move(attacker, defender, log)
                        if attacker.selected_move.get("effect", {}).get("type") == "recoil":
                            recoil_dmg = int(damage_dealt * (attacker.selected_move["effect"]["amount"] / 100))
                            attacker.active_character.current_hp = max(0, attacker.active_character.current_hp - recoil_dmg)
                            log.append(LogFormatter.format_status_damage(attacker.member.display_name, attacker.active_character.name, "recoil", recoil_dmg))
                            if attacker.active_character.current_hp <= 0 and not attacker.is_defeated:
                                await self._handle_faint_and_switch(attacker, msg, log, player, ai)
                        
                        if defender.active_character.current_hp <= 0 and not defender.is_defeated:
                             await self._handle_faint_and_switch(defender, msg, log, player, ai)

                    await msg.edit(embed=create_battle_embed(player, ai, log)); await asyncio.sleep(2.5)

                if player.is_defeated or ai.is_defeated: break
                
                end_of_turn_logs = [log_msg for p in [player, ai] if p.active_character.current_hp > 0 and (log_msg := process_end_of_turn_status(p))]
                if ability_mgr:
                    end_of_turn_logs.extend(ability_mgr.check_turn_end_abilities(player.active_character, ai.active_character))
                    end_of_turn_logs.extend(ability_mgr.check_turn_end_abilities(ai.active_character, player.active_character))

                if end_of_turn_logs:
                    log.extend(end_of_turn_logs)
                    await msg.edit(embed=create_battle_embed(player, ai, log)); await asyncio.sleep(2.5)
                    if player.active_character.current_hp <= 0 and not player.is_defeated: await self._handle_faint_and_switch(player, msg, log, player, ai)
                    if ai.active_character.current_hp <= 0 and not ai.is_defeated: await self._handle_faint_and_switch(ai, msg, log, player, ai)

            winner = player if not player.is_defeated else ai
            log.append(LogFormatter.format_victory(winner.member.display_name))
            await msg.edit(embed=create_battle_embed(player, ai, log), content=None)
            
            if winner is player:
                rank_info = get_player_rank(p_record['rank_points'], self.ranks_data)
                rp_gain = max(5, int(rank_info.get('battle_reward_min', 20) - (turns * 0.5)))
                coins_gain = random.randint(rank_info.get('battle_reward_min', 50), rank_info.get('battle_reward_max', 100))
                async with aiosqlite.connect(DATABASE_PATH) as db:
                    await db.execute("UPDATE players SET rank_points = rank_points + ?, balance = balance + ? WHERE user_id = ?", (rp_gain, coins_gain, ctx.author.id))
                    await db.commit()
                win_embed = create_success_embed("Victory!", f"You won in {turns} turns!")
                win_embed.add_field(name="Rewards", value=f"**+{rp_gain}** RP\n**+{coins_gain}** Coins")
                await ctx.send(embed=win_embed)
            else: await ctx.send(embed=create_error_embed("You Lost!", "Your team was defeated."))
        
        except Exception as e: print(f"Error in battlecz: {e}"); await ctx.send(embed=create_error_embed("Battle Error", "An unexpected error occurred."))
        finally: self.active_battles.discard(ctx.author.id)

async def setup(bot):
    from data import CHARACTERS, ATTACKS, RANKS, ABILITIES, ITEMS
    await bot.add_cog(BattleCZCog(bot, CHARACTERS, ATTACKS, RANKS, ABILITIES, ITEMS))
