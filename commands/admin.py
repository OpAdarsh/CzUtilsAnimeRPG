import discord
from discord.ext import commands
import os
import random
import aiosqlite
from typing import Optional, Union
from datetime import datetime, timedelta

from db_manager import (
    DATABASE_PATH,
    set_bot_config, get_bot_config, get_player, 
    update_player_balance, update_player_diamonds, clear_all_player_data,
    clear_and_regenerate_premium_shop,
    init_databases, ban_user, unban_user
)
from utils.embeds import create_success_embed, create_error_embed
from utils.helpers import get_character_by_id

class ConfirmationView(discord.ui.View):
    """A simple view for confirming a dangerous action."""
    def __init__(self, ctx):
        super().__init__(timeout=30.0)
        self.ctx = ctx
        self.confirmed = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.danger)
    async def confirm_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.confirmed = True
        await interaction.response.defer()
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        self.stop()

class AdminCog(commands.Cog):
    def __init__(self, bot, characters_data, items_data):
        self.bot = bot
        self.admin_id_str = os.getenv('ADMIN_ID', '0')
        self.characters_data = characters_data
        self.items_data = items_data
        self.items_by_id = {item['id']: {**item, 'category': cat} for cat, items in items_data.items() for item in items.values()}
        self.items_by_name = {item['name'].lower(): item['id'] for cat, items in items_data.items() for item in items.values()}

    async def cog_check(self, ctx):
        """Checks if the user is the bot admin before running any command in this cog."""
        return str(ctx.author.id) == self.admin_id_str

    # --- Moderation Commands ---
    def parse_duration(self, duration_str: str) -> Optional[timedelta]:
        """Parses a duration string (e.g., 10s, 5m, 1h, 7d) into a timedelta."""
        unit = duration_str[-1].lower()
        try:
            value = int(duration_str[:-1])
            if unit == 's': return timedelta(seconds=value)
            elif unit == 'm': return timedelta(minutes=value)
            elif unit == 'h': return timedelta(hours=value)
            elif unit == 'd': return timedelta(days=value)
        except (ValueError, IndexError):
            return None
        return None

    @commands.command(name='czban')
    async def ban_command(self, ctx, target: Union[discord.Member, discord.User], duration: str = "permanent", *, reason: str = "No reason provided."):
        """Bans a user from using the bot. Duration: 30m, 12h, 7d, permanent."""
        banned_until = None
        if duration.lower() != 'permanent':
            delta = self.parse_duration(duration)
            if delta is None:
                return await ctx.send(embed=create_error_embed("Invalid Duration", "Use a valid format: `10s`, `5m`, `1h`, `7d`, or `permanent`."))
            banned_until = datetime.utcnow() + delta

        await ban_user(target.id, banned_until, reason)
        
        duration_text = "permanently" if banned_until is None else f"until <t:{int(banned_until.timestamp())}:F>"
        
        await ctx.send(embed=create_success_embed("User Banned", f"**{target.display_name}** has been banned from using the bot {duration_text}."))

        try:
            embed = discord.Embed(
                title="❗ Notice of Suspension",
                description="Hello, this is a message to inform you that your access to the CzUtils bot has been suspended.",
                color=0xffa500
            )
            embed.add_field(name="Duration", value=duration_text.capitalize(), inline=False)
            embed.add_field(name="Reason", value=reason, inline=False)
            embed.set_footer(text="If you believe this is a mistake, please contact a server administrator.")
            await target.send(embed=embed)
        except discord.Forbidden:
            await ctx.send(f"⚠️ Could not send a DM to {target.display_name}. They may have DMs disabled.")

    @commands.command(name='czunban')
    async def unban_command(self, ctx, target: Union[discord.Member, discord.User]):
        """Unbans a user, allowing them to use the bot again."""
        await unban_user(target.id)
        await ctx.send(embed=create_success_embed("User Unbanned", f"**{target.display_name}** can now use the bot again."))

    # --- Database & System Commands ---
    @commands.command(name='updatedatabase')
    async def update_database(self, ctx):
        """Checks and applies any new schema changes to the database."""
        await ctx.send("🔄 Checking and updating database schema...")
        await init_databases()
        await ctx.send(embed=create_success_embed("Database Updated", "The database schema has been checked and updated to the latest version. No data was lost."))

    @commands.command(name='refreshstore')
    async def refresh_store(self, ctx):
        """Manually refreshes the stock in the premium store."""
        await ctx.send("🔄 Refreshing premium store stock...")
        await clear_and_regenerate_premium_shop(self.characters_data, self.items_data)
        await ctx.send(embed=create_success_embed("Store Refreshed", "The premium store has been updated with new listings."))

    @commands.command(name='refreshchar')
    async def refresh_character_data(self, ctx, target: Union[int, str]):
        """Signals a refresh of character data for players (e.g., after updating JSON files)."""
        if isinstance(target, str) and target.lower() == 'all':
            await ctx.send(embed=create_success_embed("All Characters Refreshed", "Players' character data will now reflect the latest `characters.json` and `attacks.json`."))
            return

        try:
            character_id = int(target)
            base_character = get_character_by_id(character_id, self.characters_data)
            if not base_character:
                return await ctx.send(embed=create_error_embed("Not Found", f"No character with ID `{character_id}` found."))
            await ctx.send(embed=create_success_embed("Character Data Refreshed", f"All owned instances of **{base_character.get('name', 'Unknown')}** will now reflect the latest game data."))
        except ValueError:
            await ctx.send(embed=create_error_embed("Invalid Target", "Please provide a valid character ID number or the word 'all'."))

    # --- Player Data Management ---
    def generate_ivs_from_percentage(self, iv_percentage: float):
        total_points = 186
        target_points = int((iv_percentage / 100) * total_points)
        ivs = [0] * 6
        while target_points > 0:
            idx = random.randint(0, 5)
            if ivs[idx] < 31:
                ivs[idx] += 1
                target_points -= 1
        return {'hp_iv': ivs[0], 'attack_iv': ivs[1], 'defense_iv': ivs[2], 'sp_attack_iv': ivs[3], 'sp_defense_iv': ivs[4], 'speed_iv': ivs[5]}

    @commands.command(name='addbal')
    async def add_balance(self, ctx, member: discord.Member, amount: int):
        await get_player(member.id, member.name)
        await update_player_balance(member.id, amount)
        await ctx.send(embed=create_success_embed("Balance Updated", f"Added **{amount:,}** coins to {member.mention}'s balance."))

    @commands.command(name='addgems')
    async def add_gems(self, ctx, member: discord.Member, amount: int):
        await get_player(member.id, member.name)
        await update_player_diamonds(member.id, amount)
        await ctx.send(embed=create_success_embed("Balance Updated", f"Added **{amount}** 💎 to {member.mention}'s balance."))

    @commands.command(name='addchar')
    async def add_character(self, ctx, member: discord.Member, character_id: int, iv_percentage: float, level: int = 1):
        character_base = get_character_by_id(character_id, self.characters_data)
        if not character_base:
            return await ctx.send(embed=create_error_embed("Invalid Character ID", "That character ID does not exist."))
        if not 0 <= iv_percentage <= 100:
            return await ctx.send(embed=create_error_embed("Invalid IV", "IV percentage must be between 0 and 100."))
        
        ivs = self.generate_ivs_from_percentage(iv_percentage)
        
        async with aiosqlite.connect(DATABASE_PATH) as db:
            player = await get_player(member.id, member.name)
            new_char_number = player['character_count'] + 1
            await db.execute(
                """INSERT INTO player_characters (user_id, character_id, level, iv_percentage, hp_iv, attack_iv, defense_iv, sp_attack_iv, sp_defense_iv, speed_iv, player_character_number) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (member.id, character_id, level, iv_percentage, ivs['hp_iv'], ivs['attack_iv'], ivs['defense_iv'], ivs['sp_attack_iv'], ivs['sp_defense_iv'], ivs['speed_iv'], new_char_number)
            )
            await db.execute("UPDATE players SET character_count = ? WHERE user_id = ?", (new_char_number, member.id))
            await db.commit()
        await ctx.send(embed=create_success_embed("Character Added", f"Gave a **{iv_percentage}% IV** Level {level} **{character_base['name']}** to {member.mention}."))

    @commands.command(name='giveitem')
    async def give_item(self, ctx, member: discord.Member, item_id: int, quantity: int = 1):
        if item_id not in self.items_by_id:
            return await ctx.send(embed=create_error_embed("Invalid Item ID", "That item ID does not exist."))
        
        item_data = self.items_by_id[item_id]
        async with aiosqlite.connect(DATABASE_PATH) as db:
            await get_player(member.id, member.name)
            cursor = await db.execute("SELECT id FROM player_inventory WHERE user_id = ? AND item_id = ?", (member.id, item_id))
            existing_item = await cursor.fetchone()
            if existing_item:
                await db.execute("UPDATE player_inventory SET quantity = quantity + ? WHERE id = ?", (quantity, existing_item[0]))
            else:
                await db.execute("INSERT INTO player_inventory (user_id, item_id, quantity) VALUES (?, ?, ?)", (member.id, item_id, quantity))
            await db.commit()
        await ctx.send(embed=create_success_embed("Item Given", f"Gave **{quantity}x {item_data['name']}** to {member.mention}."))
        
    @commands.command(name='pulltime')
    async def set_pull_cooldown(self, ctx, minutes: int):
        valid_minutes = [1, 2, 3, 5, 6]
        if minutes not in valid_minutes:
            return await ctx.send(embed=create_error_embed("Invalid Time", f"Cooldown must be one of: {', '.join(map(str, valid_minutes))} minutes."))
        seconds = minutes * 60
        await set_bot_config('pull_cooldown', str(seconds))
        await ctx.send(embed=create_success_embed("Pull Cooldown Updated", f"Global pull cooldown set to **{minutes} minute{'s' if minutes > 1 else ''}**."))

    @commands.command(name='rpd')
    async def remove_player_data(self, ctx, member: discord.Member):
        """DANGER: Deletes all data associated with a player."""
        view = ConfirmationView(ctx)
        msg = await ctx.send(f"⚠️ **DANGER** ⚠️\nAre you sure you want to permanently delete **ALL** data for **{member.display_name}**? This cannot be undone.", view=view)
        await view.wait()
        if view.confirmed:
            await clear_all_player_data(member.id)
            await msg.edit(content=f"✅ All game data for **{member.display_name}** has been wiped.", view=None)
        else:
            await msg.edit(content="Cancelled.", view=None)


async def setup(bot):
    from data import CHARACTERS, ITEMS
    await bot.add_cog(AdminCog(bot, CHARACTERS, ITEMS))

