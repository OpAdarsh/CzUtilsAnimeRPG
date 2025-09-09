import discord
from discord.ext import commands
import os
import random
import asyncio
import aiosqlite
import json
import string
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

def generate_giveaway_id() -> str:
    """Generates a unique 8-character giveaway ID."""
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))

class GiveawayCog(commands.Cog):
    def __init__(self, bot, characters_data, items_data):
        self.bot = bot
        self.admin_id_str = os.getenv('ADMIN_ID', '0')
        self.characters_data = characters_data
        self.items_by_id = {item['id']: item for category in items_data.values() for item in category.values()}
        self.active_giveaways = {}  # Store active giveaway tasks
        
    async def cog_check(self, ctx):
        """Checks if the user is the bot admin."""
        return str(ctx.author.id) == self.admin_id_str
    
    async def _resume_giveaways_on_startup(self):
        """Resume active giveaways when the bot starts up."""
        # The following line was causing a deadlock and has been removed.
        # await self.bot.wait_until_ready() 
        # await asyncio.sleep(2)
        
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM giveaways WHERE is_active = 1 AND end_time > ?",
                (datetime.utcnow().isoformat(),)
            )
            active_giveaways = await cursor.fetchall()
            
            for giveaway_data in active_giveaways:
                try:
                    await self._resume_giveaway(giveaway_data)
                except Exception as e:
                    print(f"Failed to resume giveaway {giveaway_data['id']}: {e}")
    
    async def _resume_giveaway(self, giveaway_data):
        """Resume a specific giveaway from database data."""
        giveaway_id = giveaway_data['id']
        end_time = datetime.fromisoformat(giveaway_data['end_time'])
        current_time = datetime.utcnow()
        
        if end_time <= current_time:
            # Giveaway should have ended, mark as inactive
            await self._mark_giveaway_inactive(giveaway_id)
            return
        
        # Calculate remaining time
        remaining_seconds = int((end_time - current_time).total_seconds())
        
        # Get the channel and message
        channel = self.bot.get_channel(giveaway_data['channel_id'])
        if not channel:
            await self._mark_giveaway_inactive(giveaway_id)
            return
        
        try:
            message = await channel.fetch_message(giveaway_data['message_id'])
        except discord.NotFound:
            await self._mark_giveaway_inactive(giveaway_id)
            return
        
        # Create new view with existing entrants
        entrants = set(json.loads(giveaway_data['entrants'])) if giveaway_data['entrants'] else set()
        view = GiveawayView(
            remaining_seconds, 
            giveaway_data['prize_description'], 
            self.bot.get_user(giveaway_data['creator_id']),
            giveaway_id,
            entrants
        )
        
        # Update the message with the new view
        await message.edit(view=view)
        
        # Start the giveaway task
        task = asyncio.create_task(self._run_resumed_giveaway(giveaway_data, view, message))
        self.active_giveaways[giveaway_id] = task
    
    async def _run_resumed_giveaway(self, giveaway_data, view, message):
        """Run a resumed giveaway until completion."""
        await view.wait()
        
        # Remove from active giveaways
        giveaway_id = giveaway_data['id']
        self.active_giveaways.pop(giveaway_id, None)
        
        # Mark as inactive in database
        await self._mark_giveaway_inactive(giveaway_id)
        
        # Disable the button
        for child in view.children:
            child.disabled = True
        await message.edit(view=view)
        
        # Award the prize
        await self._award_giveaway_prize(giveaway_data, view.entrants, message.channel)
    
    async def _mark_giveaway_inactive(self, giveaway_id: str):
        """Mark a giveaway as inactive in the database."""
        async with aiosqlite.connect(DATABASE_PATH) as db:
            await db.execute(
                "UPDATE giveaways SET is_active = 0 WHERE id = ?",
                (giveaway_id,)
            )
            await db.commit()
    
    async def _save_giveaway_to_db(self, giveaway_id: str, ctx, prize_type: str, 
                                   prize_data: dict, prize_description: str, 
                                   end_time: datetime, message_id: int):
        """Save giveaway data to the database."""
        async with aiosqlite.connect(DATABASE_PATH) as db:
            await db.execute(
                """INSERT INTO giveaways 
                   (id, guild_id, channel_id, message_id, creator_id, prize_type, 
                    prize_data, prize_description, end_time, entrants, created_at) 
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (giveaway_id, ctx.guild.id, ctx.channel.id, message_id, ctx.author.id,
                 prize_type, json.dumps(prize_data), prize_description, 
                 end_time.isoformat(), "[]", datetime.utcnow().isoformat())
            )
            await db.commit()
    
    async def _update_giveaway_entrants(self, giveaway_id: str, entrants: set):
        """Update the entrants list for a giveaway in the database."""
        async with aiosqlite.connect(DATABASE_PATH) as db:
            await db.execute(
                "UPDATE giveaways SET entrants = ? WHERE id = ?",
                (json.dumps(list(entrants)), giveaway_id)
            )
            await db.commit()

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
    
    async def _award_giveaway_prize(self, giveaway_data, entrants: set, channel):
        """Award the prize to a random winner from the entrants."""
        if not entrants:
            await channel.send(f"The giveaway for **{giveaway_data['prize_description']}** has ended. No one entered!")
            return
        
        winner_id = random.choice(list(entrants))
        guild = channel.guild
        winner = guild.get_member(winner_id)
        
        if not winner:
            await channel.send(f"The winner (ID: {winner_id}) could not be found in the server. The prize was not awarded.")
            return
        
        # Award based on prize type
        prize_data = json.loads(giveaway_data['prize_data'])
        prize_type = giveaway_data['prize_type']
        
        try:
            if prize_type == 'coins':
                await update_player_balance(winner.id, prize_data['amount'])
            elif prize_type == 'gems':
                await update_player_diamonds(winner.id, prize_data['amount'])
            elif prize_type == 'item':
                await self._award_item(winner, prize_data['item_id'])
            elif prize_type == 'char':
                await self._award_character(winner, prize_data)
            
            await channel.send(f"🎉 Congratulations {winner.mention}! You won the giveaway (ID: `{giveaway_data['id']}`) for **{giveaway_data['prize_description']}**!")
        except Exception as e:
            await channel.send(f"Could not award the prize to {winner.mention}. Error: {e}")
    
    async def _award_item(self, winner, item_id: int):
        """Award an item to the winner."""
        async with aiosqlite.connect(DATABASE_PATH) as db:
            await get_player(winner.id, winner.name)
            cursor = await db.execute("SELECT id FROM player_inventory WHERE user_id = ? AND item_id = ?", (winner.id, item_id))
            if existing := await cursor.fetchone():
                await db.execute("UPDATE player_inventory SET quantity = quantity + 1 WHERE id = ?", (existing[0],))
            else:
                await db.execute("INSERT INTO player_inventory (user_id, item_id, quantity) VALUES (?, ?, 1)", (winner.id, item_id))
            await db.commit()
    
    async def _award_character(self, winner, prize_data: dict):
        """Award a character to the winner."""
        possible_chars = [c for c in self.characters_data.values() if c.get('Rarity') == prize_data['rarity']]
        character_base = random.choice(possible_chars)
        ivs = self.generate_ivs_from_percentage(prize_data['iv_percentage'])
        
        async with aiosqlite.connect(DATABASE_PATH) as db:
            player = await get_player(winner.id, winner.name)
            new_char_number = player['character_count'] + 1
            await db.execute(
                """INSERT INTO player_characters (user_id, character_id, level, iv_percentage, hp_iv, attack_iv, defense_iv, sp_attack_iv, sp_defense_iv, speed_iv, player_character_number) 
                   VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (winner.id, character_base['id'], prize_data['iv_percentage'], ivs['hp_iv'], ivs['attack_iv'], ivs['defense_iv'], ivs['sp_attack_iv'], ivs['sp_defense_iv'], ivs['speed_iv'], new_char_number)
            )
            await db.execute("UPDATE players SET character_count = ? WHERE user_id = ?", (new_char_number, winner.id))
            await db.commit()
    
    @commands.group(name='giveaway', invoke_without_command=True)
    async def giveaway(self, ctx):
        """Base command for giveaways. Shows help."""
        embed = create_error_embed("Invalid Giveaway Command", 
                                   "**Usage:**\n"
                                   "`!giveaway coins <amount> <duration>`\n"
                                   "`!giveaway gems <amount> <duration>`\n"
                                   "`!giveaway item <item_id> <duration>`\n"
                                   "`!giveaway char <rarity> <iv_%> <duration>`\n\n"
                                   "**Management:**\n"
                                   "`!resume <giveaway_id>` - Resume a stuck giveaway\n"
                                   "`!reroll <giveaway_id>` - Reroll a completed giveaway")
        await ctx.send(embed=embed)
    
    async def _run_giveaway(self, ctx, duration_str: str, prize_text: str, prize_type: str, prize_data: dict):
        """Main logic to run a giveaway, handle timeout, and award the prize."""
        duration_seconds = parse_duration(duration_str)
        if duration_seconds is None or duration_seconds <= 0:
            return await ctx.send(embed=create_error_embed("Invalid Duration", "Please use a valid format like `10s`, `5m`, or `1h`."))
        
        giveaway_id = generate_giveaway_id()
        end_time = datetime.utcnow() + timedelta(seconds=duration_seconds)
        
        view = GiveawayView(duration_seconds, prize_text, ctx.author, giveaway_id)
        embed = view.create_embed()
        
        giveaway_message = await ctx.send(embed=embed, view=view)
        
        # Save to database
        await self._save_giveaway_to_db(
            giveaway_id, ctx, prize_type, prize_data, prize_text, end_time, giveaway_message.id
        )
        
        # Store the task
        task = asyncio.create_task(self._run_giveaway_task(giveaway_id, view, giveaway_message, prize_type, prize_data, prize_text))
        self.active_giveaways[giveaway_id] = task
        
        await ctx.send(f"Giveaway started! ID: `{giveaway_id}`")
    
    async def _run_giveaway_task(self, giveaway_id: str, view, message, prize_type: str, prize_data: dict, prize_text: str):
        """Task to handle a giveaway until completion."""
        await view.wait()
        
        # Remove from active giveaways
        self.active_giveaways.pop(giveaway_id, None)
        
        # Mark as inactive in database
        await self._mark_giveaway_inactive(giveaway_id)
        
        # Disable the button
        for child in view.children:
            child.disabled = True
        await message.edit(view=view)
        
        # Create fake giveaway data for awarding
        giveaway_data = {
            'id': giveaway_id,
            'prize_description': prize_text,
            'prize_type': prize_type,
            'prize_data': json.dumps(prize_data)
        }
        
        # Award the prize
        await self._award_giveaway_prize(giveaway_data, view.entrants, message.channel)

    @giveaway.command(name='coins')
    async def giveaway_coins(self, ctx, amount: int, duration: str):
        """Starts a giveaway for a specified amount of coins."""
        if amount <= 0:
            return await ctx.send(embed=create_error_embed("Invalid Amount", "Amount must be positive."))
        
        prize_data = {'amount': amount}
        await self._run_giveaway(ctx, duration, f"**{format_number(amount)}** Coins", 'coins', prize_data)

    @giveaway.command(name='gems')
    async def giveaway_gems(self, ctx, amount: int, duration: str):
        """Starts a giveaway for a specified amount of diamonds."""
        if amount <= 0:
            return await ctx.send(embed=create_error_embed("Invalid Amount", "Amount must be positive."))
        
        prize_data = {'amount': amount}
        await self._run_giveaway(ctx, duration, f"**{amount}** 💎 Diamonds", 'gems', prize_data)

    @giveaway.command(name='item')
    async def giveaway_item(self, ctx, item_id: int, duration: str):
        """Starts a giveaway for a specific item by its ID."""
        item_data = self.items_by_id.get(item_id)
        if not item_data:
            return await ctx.send(embed=create_error_embed("Invalid Item ID", f"No item found with ID `{item_id}`."))
        
        prize_data = {'item_id': item_id}
        await self._run_giveaway(ctx, duration, f"**1x {item_data['name']}**", 'item', prize_data)

    @giveaway.command(name='char')
    async def giveaway_char(self, ctx, rarity: str, iv_percentage: float, duration: str):
        """Starts a giveaway for a character of a specific rarity and IV%."""
        rarity = rarity.capitalize()
        possible_chars = [c for c in self.characters_data.values() if c.get('Rarity') == rarity]

        if not possible_chars:
            return await ctx.send(embed=create_error_embed("Invalid Rarity", f"No characters found with rarity `{rarity}`."))
        if not 0 <= iv_percentage <= 100:
            return await ctx.send(embed=create_error_embed("Invalid IV", "IV percentage must be between 0 and 100."))
        
        prize_data = {'rarity': rarity, 'iv_percentage': iv_percentage}
        prize_text = f"a **{rarity}** character with **{iv_percentage:.2f}% IV**"
        await self._run_giveaway(ctx, duration, prize_text, 'char', prize_data)
    
    @commands.command(name='resume')
    async def resume_giveaway(self, ctx, giveaway_id: str):
        """Manually resume a stuck giveaway by its ID."""
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM giveaways WHERE id = ? AND is_active = 1",
                (giveaway_id,)
            )
            giveaway_data = await cursor.fetchone()
            
            if not giveaway_data:
                return await ctx.send(embed=create_error_embed("Giveaway Not Found", f"No active giveaway found with ID `{giveaway_id}`."))
            
            if giveaway_id in self.active_giveaways:
                return await ctx.send(embed=create_error_embed("Already Running", f"Giveaway `{giveaway_id}` is already running."))
            
            try:
                await self._resume_giveaway(giveaway_data)
                await ctx.send(embed=create_success_embed("Giveaway Resumed", f"Successfully resumed giveaway `{giveaway_id}`."))
            except Exception as e:
                await ctx.send(embed=create_error_embed("Resume Failed", f"Failed to resume giveaway: {e}"))
    
    @commands.command(name='reroll')
    async def reroll_giveaway(self, ctx, giveaway_id: str):
        """Reroll a completed giveaway to pick a new winner."""
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM giveaways WHERE id = ?",
                (giveaway_id,)
            )
            giveaway_data = await cursor.fetchone()
            
            if not giveaway_data:
                return await ctx.send(embed=create_error_embed("Giveaway Not Found", f"No giveaway found with ID `{giveaway_id}`."))
            
            # Parse entrants
            entrants_data = giveaway_data['entrants']
            if not entrants_data or entrants_data == "[]":
                return await ctx.send(embed=create_error_embed("No Entrants", f"Giveaway `{giveaway_id}` had no entrants to reroll."))
            
            entrants = set(json.loads(entrants_data))
            if not entrants:
                return await ctx.send(embed=create_error_embed("No Entrants", f"Giveaway `{giveaway_id}` had no entrants to reroll."))
            
            # Award the prize with reroll message
            await self._award_giveaway_prize(giveaway_data, entrants, ctx.channel)
            await ctx.send(embed=create_success_embed("Giveaway Rerolled", f"Successfully rerolled giveaway `{giveaway_id}` for a new winner!"))

async def setup(bot):
    from data import CHARACTERS, ITEMS
    await bot.add_cog(GiveawayCog(bot, CHARACTERS, ITEMS))
