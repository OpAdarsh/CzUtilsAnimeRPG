import discord
from discord.ext import commands
import aiosqlite
import random
import asyncio
from db_manager import DATABASE_PATH, get_player, get_player_team
from utils.embeds import create_error_embed, create_success_embed, create_battle_embed, create_matchup_embed
from utils.helpers import get_character_by_id, calculate_character_stats, get_player_rank
from commands.team import get_battle_moveset
from data import ITEMS
from views.effects_logic import apply_attack_effect, process_end_of_turn_status, check_can_attack, STAT_STAGE_MULTIPLIERS

STRUGGLE_MOVE = {"name": "Struggle", "type": "Physical", "power": 50, "accuracy": 100, "pp": 1, "effect": {"type": "recoil", "amount": 25, "chance": 100}}
ITEMS_BY_ID = {item['id']: item for category in ITEMS.values() for item in category.values()}
STAT_BOOSTERS = [item for item in ITEMS.get('stat_boosters', {}).values()]

class BattlePlayer:
    def __init__(self, member, team, characters_data, abilities_data):
        self.member = member
        self.team = [BattleCharacter(c, self, characters_data=characters_data, abilities_data=abilities_data) for c in team]
        self.active_character_index = 0
        self.selected_move = None
        self.dm_message = None
    @property
    def active_character(self): return self.team[self.active_character_index]
    @property
    def is_defeated(self): return all(c.current_hp <= 0 for c in self.team)

class AIPlayer:
    def __init__(self, team_data, characters_data, abilities_data):
        self.team = [BattleCharacter(c, self, is_ai=True, characters_data=characters_data, abilities_data=abilities_data) for c in team_data]
        self.active_character_index = 0
        self.selected_move = None
        self.member = "CzUtils AI"
    @property
    def active_character(self): return self.team[self.active_character_index]
    @property
    def is_defeated(self): return all(c.current_hp <= 0 for c in self.team)

class BattleCharacter:
    def __init__(self, char_data, owner, is_ai=False, characters_data=None, abilities_data=None):
        self.owner = owner
        self.characters_data = characters_data
        self.stat_stages = {'attack': 0, 'defense': 0, 'sp_attack': 0, 'sp_defense': 0, 'speed': 0}
        self.status_condition = None
        self.status_duration = 0
        self.pp = {}
        
        if is_ai:
            self.pc_id = None
            self.char_id = char_data['id']
            self.level = char_data['level']
            self.base_data = get_character_by_id(self.char_id, self.characters_data)
            self.iv_data = char_data['ivs']
            self.equipped_item_id = char_data.get('equipped_item', {}).get('id')
        else:
            self.pc_id = char_data['id']
            self.char_id = char_data['character_id']
            self.level = char_data['level']
            self.base_data = get_character_by_id(self.char_id, self.characters_data)
            self.iv_data = {key: char_data[key] for key in char_data.keys() if key.endswith('_iv')}
            self.equipped_item_id = char_data['equipped_item_id'] if 'equipped_item_id' in char_data.keys() else None

        self.ability_data = abilities_data.get(self.base_data.get('Ability')) if abilities_data else None
        
        stats = calculate_character_stats(self.base_data, self.level, self.iv_data, self.equipped_item_id)
        self.max_hp = self.current_hp = stats['hp']
        self.attack, self.defense = stats['atk'], stats['def']
        self.sp_attack, self.sp_defense, self.speed = stats['sp_atk'], stats['sp_def'], stats['spd']

    @property
    def name(self): return self.base_data.get('name', 'Unknown')

class AttackSelectionView(discord.ui.View):
    def __init__(self, moves, player):
        super().__init__(timeout=45.0)
        self.chosen_attack = None
        self.player = player
        type_emoji = {'Physical': '⚔️', 'Special': '✨'}
        for attack in moves:
            pp_status = f"{player.active_character.pp.get(attack['name'], 0)}/{attack.get('pp', 8)}"
            button = discord.ui.Button(label=f"{attack['name']} ({pp_status})", style=discord.ButtonStyle.primary, custom_id=attack['name'], emoji=type_emoji.get(attack.get('type'), '❓'))
            if player.active_character.pp.get(attack['name'], 0) <= 0: button.disabled = True
            async def callback(interaction: discord.Interaction, atk=attack):
                self.chosen_attack = atk
                await interaction.response.defer()
                self.stop()
            button.callback = callback
            self.add_item(button)
    
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.player.member.id:
            await interaction.response.send_message("This is not your battle!", ephemeral=True)
            return False
        return True

class SwitchCharacterView(discord.ui.View):
    def __init__(self, player):
        super().__init__(timeout=45.0)
        self.chosen_index = None
        self.player = player
        for i, char in enumerate(player.team):
            if char.current_hp > 0:
                button = discord.ui.Button(label=char.name, style=discord.ButtonStyle.secondary, custom_id=str(i))
                async def callback(interaction: discord.Interaction, index=i):
                    self.chosen_index = index
                    await interaction.response.defer()
                    self.stop()
                button.callback = callback
                self.add_item(button)
    async def on_timeout(self):
        self.chosen_index = next((i for i, c in enumerate(self.player.team) if c.current_hp > 0), 0)
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.player.member.id:
            await interaction.response.send_message("You cannot control this switch menu.", ephemeral=True)
            return False
        return True

class StartCharacterView(discord.ui.View):
    def __init__(self, player):
        super().__init__(timeout=45.0)
        self.chosen_index = None
        self.player = player
        for i, char in enumerate(player.team):
            button = discord.ui.Button(label=f"Start with {char.name}", style=discord.ButtonStyle.green, custom_id=str(i))
            async def callback(interaction: discord.Interaction, index=i):
                self.chosen_index = index
                await interaction.response.defer()
                self.stop()
            button.callback = callback
            self.add_item(button)
    async def on_timeout(self): self.chosen_index = 0
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.player.member.id:
            await interaction.response.send_message("You cannot control this menu.", ephemeral=True)
            return False
        return True

class BattleCZCog(commands.Cog):
    def __init__(self, bot, characters_data, attacks_data, ranks_data, abilities_data):
        self.bot = bot
        self.characters = characters_data
        self.attacks = attacks_data
        self.ranks_data = ranks_data
        self.abilities = abilities_data
        self.active_battles = set()

    def generate_ivs_in_range(self, min_percent, max_percent):
        total_points = 186
        target_percent = random.uniform(min_percent, max_percent)
        target_points = int((target_percent / 100) * total_points)
        ivs = [0] * 6
        while target_points > 0:
            idx = random.randint(0, 5)
            if ivs[idx] < 31: ivs[idx] += 1; target_points -= 1
        return {'hp_iv': ivs[0], 'attack_iv': ivs[1], 'defense_iv': ivs[2], 'sp_attack_iv': ivs[3], 'sp_defense_iv': ivs[4], 'speed_iv': ivs[5]}

    def generate_ai_team(self, player_team_data, player_rank_points):
        player_levels = sorted([c['level'] for c in player_team_data], reverse=True)
        rank_info = get_player_rank(player_rank_points, self.ranks_data)
        weights = {'Common': 10, 'Rare': 25, 'Epic': 35, 'Legendary': 20, 'Mythic': 8, 'Divine': 2}
        if rank_info['name'] in ['Gold Champion', 'Platinum Master']: weights.update({'Legendary': 30, 'Mythic': 15})
        elif rank_info['name'] in ['Diamond Elite', 'Legendary Hero']: weights.update({'Legendary': 35, 'Mythic': 25, 'Divine': 5})
        player_equipped_items = [ITEMS_BY_ID.get(c['equipped_item_id']) for c in player_team_data if 'equipped_item_id' in c.keys() and c['equipped_item_id']]
        
        ai_team = []
        for i in range(len(player_team_data)):
            rarity = random.choices(list(weights.keys()), weights=list(weights.values()), k=1)[0]
            possible_chars = [c for c in self.characters.values() if c.get('Rarity') == rarity] or list(self.characters.values())
            base_char = random.choice(possible_chars).copy()
            ai_level = max(1, player_levels[i] + random.randint(-1, 4))
            ai_char_data = {**base_char, 'level': ai_level, 'ivs': self.generate_ivs_in_range(80, 95)}
            if i < len(player_equipped_items) and (player_item := player_equipped_items[i]):
                if possible_ai_items := [item for item in STAT_BOOSTERS if item['rarity'] == player_item['rarity']]:
                    ai_char_data['equipped_item'] = random.choice(possible_ai_items)
            ai_team.append(ai_char_data)
        return ai_team

    async def _handle_attack(self, attacker, defender, log):
        move, att_char, def_char = attacker.selected_move, attacker.active_character, defender.active_character
        if att_char.pp.get(move['name'], 0) > 0: att_char.pp[move['name']] -= 1
        else: log.append(f"🔴 {att_char.name} has no PP left for {move['name']}!"); return False, 0
        
        effect_data = move.get("effect", {})
        num_hits = 1
        if isinstance(strike_data := move.get("strike"), str):
            try: min_h, max_h = map(int, strike_data.split('-')); num_hits = random.randint(min_h, max_h)
            except (ValueError, TypeError): pass
        
        total_damage, hit_count, final_crit_status = 0, 0, False
        for i in range(num_hits):
            if def_char.current_hp <= 0: break
            hit_count += 1
            if is_crit := random.randint(1, 100) <= (25.0 if effect_data.get("type") == "crit" else 6.25): final_crit_status = True
            
            is_physical = move.get('type', 'Physical').lower() == 'physical'
            att_stat_key, def_stat_key = ('attack', 'defense') if is_physical else ('sp_attack', 'sp_defense')
            att_stage, def_stage = att_char.stat_stages.get(att_stat_key, 0), def_char.stat_stages.get(def_stat_key, 0)
            if effect_data.get("ignore_buff") and def_stage > 0: def_stage = 0
            
            attack_stat = getattr(att_char, att_stat_key) * STAT_STAGE_MULTIPLIERS.get(att_stage, 1.0)
            defense_stat = getattr(def_char, def_stat_key) * STAT_STAGE_MULTIPLIERS.get(def_stage, 1.0)
            base_dmg = ((((2 * att_char.level / 5) + 2) * move.get('power', 40) * (attack_stat / defense_stat)) / 50) + 2
            dmg = int(base_dmg * (1.5 if is_crit else 1.0) * random.uniform(0.85, 1.0))
            def_char.current_hp = max(0, def_char.current_hp - max(1, dmg)); total_damage += max(1, dmg)
        
        log_msg = f"⚔️ {att_char.name}'s {move['name']} dealt {total_damage} damage!"
        if num_hits > 1: log_msg += f" (Hit {hit_count} times!)"
        if final_crit_status: log_msg += " 💥 Critical Hit!"
        log.append(log_msg)
        
        if def_char.current_hp > 0 and (effect_log := apply_attack_effect(att_char, def_char, move)): log.append(effect_log)
        return def_char.current_hp <= 0, total_damage

    async def _handle_faint_and_switch(self, defeated_player, msg, log, player, ai):
        log.append(f"☠️ {defeated_player.active_character.name} was defeated!")
        await msg.edit(embed=create_battle_embed(player, ai, log), content=None)
        if defeated_player.is_defeated: return
        
        if isinstance(defeated_player, BattlePlayer):
            switch_view = SwitchCharacterView(defeated_player)
            await msg.edit(content="Your character was defeated! Choose your next character:", view=switch_view)
            await switch_view.wait()
            defeated_player.active_character_index = switch_view.chosen_index
        else:
            defeated_player.active_character_index = next((i for i, c in enumerate(defeated_player.team) if c.current_hp > 0), 0)
        
        log.append(f"➡️ {defeated_player.member.display_name if hasattr(defeated_player.member, 'display_name') else defeated_player.member} sent out {defeated_player.active_character.name}!")

    def _ai_choose_move(self, ai_char, player_char, ai_moves, turn_num):
        available_moves = [m for m in ai_moves if ai_char.pp.get(m['name'], 0) > 0]
        if not available_moves: return STRUGGLE_MOVE

        # Prioritize healing if low on health
        healing_moves = [m for m in available_moves if m.get("effect", {}).get("type") == "heal"]
        if healing_moves and ai_char.current_hp / ai_char.max_hp < 0.5:
            return max(healing_moves, key=lambda m: m["effect"].get("amount", 0))

        # Prioritize buffing on the first turn if faster
        if turn_num == 1 and ai_char.speed > player_char.speed:
            buff_moves = [m for m in available_moves if m.get("effect", {}).get("type") == "buff"]
            if buff_moves and random.random() < 0.4: # 40% chance to buff
                return random.choice(buff_moves)

        # Prioritize status moves if the opponent has no status
        if not player_char.status_condition:
            status_moves = [m for m in available_moves if m.get("effect", {}).get("type") == "status"]
            if status_moves and random.random() < 0.35: # 35% chance
                return random.choice(status_moves)
        
        # Otherwise, choose the best damaging move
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
        if ctx.author.id in self.active_battles: return await ctx.send(embed=create_error_embed("Battle in Progress", "You are already in a battle."))
        p_record = await get_player(ctx.author.id, ctx.author.name)
        p_team_db = await get_player_team(ctx.author.id)
        if not p_team_db: return await ctx.send(embed=create_error_embed("No Team", "You must set a team with `!team add` first."))

        player = BattlePlayer(ctx.author, p_team_db, self.characters, self.abilities)
        ai = AIPlayer(self.generate_ai_team(p_team_db, p_record['rank_points']), self.characters, self.abilities)
        
        await ctx.send(embed=create_matchup_embed(player, ai))
        
        self.active_battles.add(ctx.author.id)
        try:
            start_view = StartCharacterView(player)
            start_msg = await ctx.send("Choose your starting character!", view=start_view)
            await start_view.wait()
            player.active_character_index = start_view.chosen_index
            await start_msg.delete()

            log = [f"➡️ {player.member.display_name} sent out {player.active_character.name}!", f"➡️ AI sent out {ai.active_character.name}!"]
            turns = 0
            msg = await ctx.send(embed=create_battle_embed(player, ai, log))

            while not player.is_defeated and not ai.is_defeated:
                turns += 1
                log.append(f"--- Turn {turns} ---")

                player_moves = await get_battle_moveset(player.active_character.pc_id, player.active_character.base_data, player.active_character.level, self.attacks)
                for move in player_moves:
                    if move['name'] not in player.active_character.pp: player.active_character.pp[move['name']] = move.get('pp', 5)
                
                attack_view = AttackSelectionView(player_moves, player)
                await msg.edit(content=f"{ctx.author.mention}, choose your move!", view=attack_view)
                await attack_view.wait()
                player_has_moves = any(player.active_character.pp.get(m['name'], 0) > 0 for m in player_moves)
                player.selected_move = attack_view.chosen_attack or (player_moves[0] if player_has_moves else STRUGGLE_MOVE)
                
                await msg.edit(content="Processing turn...", view=None)
                
                ai_moves = await get_battle_moveset(ai.active_character.pc_id, ai.active_character.base_data, ai.active_character.level, self.attacks)
                for move in ai_moves:
                    if move['name'] not in ai.active_character.pp: ai.active_character.pp[move['name']] = move.get('pp', 5)
                ai.selected_move = self._ai_choose_move(ai.active_character, player.active_character, ai_moves, turns)

                order = sorted([player, ai], key=lambda p: (p.selected_move.get("priority", 0), p.active_character.speed * STAT_STAGE_MULTIPLIERS.get(p.active_character.stat_stages.get('speed', 0), 1.0)), reverse=True)
                
                for attacker, defender in [(order[0], order[1]), (order[1], order[0])]:
                    if player.is_defeated or ai.is_defeated: break
                    if attacker.active_character.current_hp <= 0: continue
                    
                    can_attack, status_log = check_can_attack(attacker.active_character)
                    if not can_attack: log.append(status_log)
                    else:
                        fainted, damage_dealt = await self._handle_attack(attacker, defender, log)
                        if attacker.selected_move.get("effect", {}).get("type") == "recoil":
                            recoil_dmg = int(damage_dealt * (attacker.selected_move["effect"]["amount"] / 100))
                            attacker.active_character.current_hp = max(0, attacker.active_character.current_hp - recoil_dmg)
                            log.append(f"🔻 {attacker.active_character.name} took {recoil_dmg} recoil damage!")
                            if attacker.active_character.current_hp <= 0:
                                await msg.edit(embed=create_battle_embed(player, ai, log)); await asyncio.sleep(2.5)
                                await self._handle_faint_and_switch(attacker, msg, log, player, ai)
                        if fainted:
                            await msg.edit(embed=create_battle_embed(player, ai, log)); await asyncio.sleep(2.5)
                            await self._handle_faint_and_switch(defender, msg, log, player, ai)
                            break
                    await msg.edit(embed=create_battle_embed(player, ai, log)); await asyncio.sleep(2.5)

                if player.is_defeated or ai.is_defeated: break
                
                end_of_turn_logs = []
                for p, p_obj in [(player, player), (ai, ai)]:
                    if p.active_character.current_hp > 0:
                        if eot_log := process_end_of_turn_status(p.active_character):
                            end_of_turn_logs.append(eot_log)
                        if p.active_character.current_hp <= 0:
                            await msg.edit(embed=create_battle_embed(player, ai, log)); await asyncio.sleep(2.5)
                            await self._handle_faint_and_switch(p_obj, msg, log, player, ai)
                if end_of_turn_logs: log.extend(end_of_turn_logs); await msg.edit(embed=create_battle_embed(player, ai, log)); await asyncio.sleep(2.5)
            
            if not player.is_defeated:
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
    from data import CHARACTERS, ATTACKS, RANKS, ABILITIES
    await bot.add_cog(BattleCZCog(bot, CHARACTERS, ATTACKS, RANKS, ABILITIES))
