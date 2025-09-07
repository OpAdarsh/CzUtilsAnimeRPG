import discord
from discord.ext import commands
import os
import random
import asyncio
import aiosqlite
from datetime import datetime, timedelta
from typing import Optional, Union

from db_manager import DATABASE_PATH, get_player, update_player_balance, update_player_diamonds
from utils.embeds import create_success_embed, create_error_embed
from utils.helpers import get_character_by_id, format_number
from views.giveaway import GiveawayView

def parse_duration(duration_str: str) -> Optional[int]:
    """Parses a duration string (e.g., 10s, 5m, 1h) into seconds."""
    unit = duration_str[-1].lower()
    try:
        value = int(duration_str[:-1])
        if unit == 's':
            return value
        elif unit == 'm':
            return value * 60
        elif unit == 'h':
            return value * 3600
    except (ValueError, IndexError):
        return None
    return None

class GiveawayCog(commands.Cog):
    def __init__(self, bot, characters_data, items_data):
        self.bot = bot
        self.admin_id_str = os.getenv('ADMIN_ID', '0')
        self.characters_data = characters_data
        self.items_by_id = {item['id']: item for category in items_data.values() for item in category.values()}

    async def cog_check(self, ctx):
        """Checks if the user is the bot admin."""
        return str(ctx.author.id) == self.admin_id_str

    def generate_ivs_from_percentage(self, iv_percentage: float):
        """Generates a set of 6 IVs that approximate the target percentage."""
        total_points = 186
        target_points = int((iv_percentage / 100) * total_points)
        ivs = [0] * 6
        while target_points > 0:
            idx = random.randint(0, 5)
            if ivs[idx] < 31:
                ivs[idx] += 1; target_points -= 1
        return {'hp_iv': ivs[0], 'attack_iv': ivs[1], 'defense_iv': ivs[2], 'sp_attack_iv': ivs[3], 'sp_defense_iv': ivs[4], 'speed_iv': ivs[5]}

    @commands.group(name='giveaway', invoke_without_command=True)
    async def giveaway(self, ctx):
        """Base command for giveaways. Shows help."""
        embed = create_error_embed("Invalid Giveaway Command", 
                                   "**Usage:**\n"
                                   "`!giveaway coins <amount> <duration>`\n"
                                   "`!giveaway gems <amount> <duration>`\n"
                                   "`!giveaway item <item_id> <duration>`\n"
                                   "`!giveaway char <rarity> <iv_%> <duration>`")
        await ctx.send(embed=embed)

    async def _run_giveaway(self, ctx, duration_str: str, prize_text: str, award_func):
        """Main logic to run a giveaway, handle timeout, and award the prize."""
        duration_seconds = parse_duration(duration_str)
        if duration_seconds is None or duration_seconds <= 0:
            return await ctx.send(embed=create_error_embed("Invalid Duration", "Please use a valid format like `10s`, `5m`, or `1h`."))

        view = GiveawayView(duration_seconds, prize_text, ctx.author)
        embed = view.create_embed()
        
        giveaway_message = await ctx.send(embed=embed, view=view)

        await view.wait() # Wait for the giveaway to end

        # Disable the button after the giveaway ends
        for child in view.children:
            child.disabled = True
        await giveaway_message.edit(view=view)

        entrants = list(view.entrants)
        if not entrants:
            await ctx.send(f"The giveaway for **{prize_text}** has ended. No one entered!")
            return

        winner_id = random.choice(entrants)
        winner = ctx.guild.get_member(winner_id)

        if winner:
            try:
                await award_func(winner)
                await ctx.send(f"🎉 Congratulations {winner.mention}! You won the giveaway for **{prize_text}**!")
            except Exception as e:
                await ctx.send(f"Could not award the prize to {winner.mention}. Error: {e}")
        else:
            await ctx.send(f"The winner (ID: {winner_id}) could not be found in the server. The prize was not awarded.")

    @giveaway.command(name='coins')
    async def giveaway_coins(self, ctx, amount: int, duration: str):
        """Starts a giveaway for a specified amount of coins."""
        if amount <= 0:
            return await ctx.send(embed=create_error_embed("Invalid Amount", "Amount must be positive."))
        
        async def award(winner):
            await update_player_balance(winner.id, amount)

        await self._run_giveaway(ctx, duration, f"**{format_number(amount)}** Coins", award)

    @giveaway.command(name='gems')
    async def giveaway_gems(self, ctx, amount: int, duration: str):
        """Starts a giveaway for a specified amount of diamonds."""
        if amount <= 0:
            return await ctx.send(embed=create_error_embed("Invalid Amount", "Amount must be positive."))
        
        async def award(winner):
            await update_player_diamonds(winner.id, amount)

        await self._run_giveaway(ctx, duration, f"**{amount}** 💎 Diamonds", award)

    @giveaway.command(name='item')
    async def giveaway_item(self, ctx, item_id: int, duration: str):
        """Starts a giveaway for a specific item by its ID."""
        item_data = self.items_by_id.get(item_id)
        if not item_data:
            return await ctx.send(embed=create_error_embed("Invalid Item ID", f"No item found with ID `{item_id}`."))

        async def award(winner):
            async with aiosqlite.connect(DATABASE_PATH) as db:
                await get_player(winner.id, winner.name)
                cursor = await db.execute("SELECT id FROM player_inventory WHERE user_id = ? AND item_id = ?", (winner.id, item_id))
                if existing := await cursor.fetchone():
                    await db.execute("UPDATE player_inventory SET quantity = quantity + 1 WHERE id = ?", (existing[0],))
                else:
                    await db.execute("INSERT INTO player_inventory (user_id, item_id, quantity) VALUES (?, ?, 1)", (winner.id, item_id))
                await db.commit()

        await self._run_giveaway(ctx, duration, f"**1x {item_data['name']}**", award)

    @giveaway.command(name='char')
    async def giveaway_char(self, ctx, rarity: str, iv_percentage: float, duration: str):
        """Starts a giveaway for a character of a specific rarity and IV%."""
        rarity = rarity.capitalize()
        possible_chars = [c for c in self.characters_data.values() if c.get('Rarity') == rarity]

        if not possible_chars:
            return await ctx.send(embed=create_error_embed("Invalid Rarity", f"No characters found with rarity `{rarity}`."))
        if not 0 <= iv_percentage <= 100:
            return await ctx.send(embed=create_error_embed("Invalid IV", "IV percentage must be between 0 and 100."))

        async def award(winner):
            character_base = random.choice(possible_chars)
            ivs = self.generate_ivs_from_percentage(iv_percentage)
            
            async with aiosqlite.connect(DATABASE_PATH) as db:
                player = await get_player(winner.id, winner.name)
                new_char_number = player['character_count'] + 1
                await db.execute(
                    """INSERT INTO player_characters (user_id, character_id, level, iv_percentage, hp_iv, attack_iv, defense_iv, sp_attack_iv, sp_defense_iv, speed_iv, player_character_number) 
                       VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (winner.id, character_base['id'], iv_percentage, ivs['hp_iv'], ivs['attack_iv'], ivs['defense_iv'], ivs['sp_attack_iv'], ivs['sp_defense_iv'], ivs['speed_iv'], new_char_number)
                )
                await db.execute("UPDATE players SET character_count = ? WHERE user_id = ?", (new_char_number, winner.id))
                await db.commit()

        prize_text = f"a **{rarity}** character with **{iv_percentage:.2f}% IV**"
        await self._run_giveaway(ctx, duration, prize_text, award)

async def setup(bot):
    from data import CHARACTERS, ITEMS
    await bot.add_cog(GiveawayCog(bot, CHARACTERS, ITEMS))
