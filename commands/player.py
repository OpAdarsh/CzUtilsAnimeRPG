import discord
from discord.ext import commands
import aiosqlite
import random
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
from db_manager import DATABASE_PATH, get_player, set_player_collection_sort_order, update_player_balance, update_player_diamonds
from utils.embeds import create_profile_embed, create_error_embed, create_success_embed
from utils.helpers import format_number, get_player_rank, get_character_by_id
from utils.constants import PULL_COIN_REWARDS

class PaginatorView(discord.ui.View):
    """A generic paginator view for embeds."""
    def __init__(self, ctx, get_page_data_func):
        super().__init__(timeout=180.0)
        self.ctx = ctx
        self.get_page_data = get_page_data_func
        self.current_page = 1
        self.total_pages = 1

    async def start(self):
        embed_data = await self.get_page_data(self.current_page)
        if isinstance(embed_data, tuple):
            embed, self.total_pages = embed_data
        else:
            embed, self.total_pages = embed_data, 1

        if isinstance(embed, discord.Embed):
            self.update_buttons()
            await self.ctx.send(embed=embed, view=self)
        else:
            await self.ctx.send(embed=embed) # Handles error embeds

    def update_buttons(self):
        if len(self.children) >= 2:
            self.children[0].disabled = self.current_page == 1
            self.children[1].disabled = self.current_page >= self.total_pages

    async def edit_page(self, interaction: discord.Interaction):
        embed, self.total_pages = await self.get_page_data(self.current_page)
        self.update_buttons()
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="◀ Previous", style=discord.ButtonStyle.secondary)
    async def previous_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.current_page > 1:
            self.current_page -= 1
            await self.edit_page(interaction)

    @discord.ui.button(label="Next ▶", style=discord.ButtonStyle.primary)
    async def next_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.current_page < self.total_pages:
            self.current_page += 1
            await self.edit_page(interaction)

class ReleaseConfirmationView(discord.ui.View):
    """A confirmation view for releasing characters."""
    def __init__(self, ctx, release_list, total_coins, characters_data):
        super().__init__(timeout=60.0)
        self.ctx = ctx
        self.confirmed = False
        
        message = f"You are about to release **{len(release_list)}** character(s) for a total of **{format_number(total_coins)}** coins."
        if len(release_list) <= 10:
            char_names = [f"• Lvl {char_row['level']} {get_character_by_id(char_row['character_id'], characters_data).get('name', 'Unknown')}" for char_row in release_list]
            message += "\n\n**Characters to be Released:**\n" + "\n".join(char_names)
        
        self.embed = create_error_embed("Confirm Release", message)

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

class PlayerCog(commands.Cog):
    def __init__(self, bot, ranks_data, characters_data, items_data):
        self.bot = bot
        self.ranks_data = ranks_data
        self.characters = characters_data
        self.items_by_id = {item['id']: {**item, 'category': cat} for cat, items in items_data.items() for item in items.values()}

    def _parse_release_filters(self, args: List[str]) -> Dict[str, Any]:
        filters = {}
        i = 0
        while i < len(args):
            arg = args[i].lower()
            if arg in ["--iv", "--level"] and i + 2 < len(args):
                op, val = args[i+1], args[i+2]
                if op in ['>', '<', '='] and val.replace('.', '', 1).isdigit():
                    filters[arg[2:]] = (op, float(val))
                    i += 3
                else: i += 1
            elif arg == "--rarity" and i + 2 < len(args):
                op, val = args[i+1], args[i+2].capitalize()
                if op in ['=', '!=']:
                    filters['rarity'] = (op, val)
                    i += 3
                else: i += 1
            else: i += 1
        return filters

    @commands.command(name='daily')
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def daily_reward(self, ctx):
        user_id = ctx.author.id
        player = await get_player(user_id, ctx.author.name)
        now = datetime.utcnow()
        last_daily_str = player['last_daily']
        streak = player['daily_streak']
        if last_daily_str:
            last_daily = datetime.fromisoformat(last_daily_str)
            time_since = now - last_daily
            if time_since.total_seconds() < 22 * 3600:
                remaining = timedelta(hours=22) - time_since
                hours, rem = divmod(int(remaining.total_seconds()), 3600)
                minutes, _ = divmod(rem, 60)
                return await ctx.send(embed=create_error_embed("Daily Reward Claimed", f"You can claim your next daily reward in **{hours}h {minutes}m**."))
            streak = streak + 1 if time_since.total_seconds() <= 48 * 3600 else 1
        else:
            streak = 1
        
        base_reward = random.randint(30, 50)
        streak_bonus = (streak - 1) * 10
        total_coins = min(base_reward + streak_bonus, 300)
        diamonds_to_add = random.randint(1, 2)

        async with aiosqlite.connect(DATABASE_PATH) as db:
            await db.execute(
                "UPDATE players SET balance = balance + ?, diamonds = diamonds + ?, last_daily = ?, daily_streak = ? WHERE user_id = ?", 
                (total_coins, diamonds_to_add, now.isoformat(), streak, user_id)
            )
            await db.commit()

        embed = create_success_embed(
            "Daily Reward Claimed!", 
            f"You received **{format_number(total_coins)}** coins and **{diamonds_to_add}** 💎 diamonds!"
        )
        embed.set_footer(text=f"Your current streak: {streak} day{'s' if streak > 1 else ''}.")
        await ctx.send(embed=embed)

    @commands.command(name='profile')
    async def profile(self, ctx, member: discord.Member = None):
        target = member or ctx.author
        player_data = await get_player(target.id, target.name)
        if not player_data:
            return await ctx.send(embed=create_error_embed("Profile Not Found", f"{target.display_name} has no profile."))
        
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            char_count = (await (await db.execute("SELECT COUNT(*) FROM player_characters WHERE user_id = ?", (target.id,))).fetchone())['COUNT(*)']
        
        rank_info = get_player_rank(player_data['rank_points'], self.ranks_data)
        
        embed = create_profile_embed(target, player_data, char_count, rank_info)
        await ctx.send(embed=embed)

    @commands.command(name='balance', aliases=['bal', 'coins'])
    async def show_balance(self, ctx, member: discord.Member = None):
        target = member or ctx.author
        player = await get_player(target.id, target.name)
        if not player:
            return await ctx.send(embed=create_error_embed("Profile Not Found", f"{target.display_name} has no profile."))
        
        embed = discord.Embed(title=f"💰 {target.display_name}'s Balance", color=0xf1c40f)
        embed.add_field(name="Coins", value=f"**{format_number(player['balance'])}**", inline=True)
        embed.add_field(name="Diamonds", value=f"**{player['diamonds']}** 💎", inline=True)
        embed.set_thumbnail(url=target.display_avatar.url)
        await ctx.send(embed=embed)

    @commands.command(name='inv', aliases=['inventory', 'bag'])
    async def view_inventory(self, ctx):
        items_per_page = 10
        async def get_page_data(page: int):
            offset = (page - 1) * items_per_page
            player_data = await get_player(ctx.author.id, ctx.author.name)
            
            async with aiosqlite.connect(DATABASE_PATH) as db:
                db.row_factory = aiosqlite.Row
                total_items = (await (await db.execute("SELECT COUNT(*) FROM player_inventory WHERE user_id = ? AND quantity > 0", (ctx.author.id,))).fetchone())[0]
                
                if total_items == 0 and player_data['diamonds'] == 0:
                    return create_error_embed("Empty Inventory", "Your bag is empty. You have no items or diamonds."), 1

                inventory_items = await (await db.execute("SELECT id, item_id, quantity FROM player_inventory WHERE user_id = ? AND quantity > 0 ORDER BY item_id LIMIT ? OFFSET ?", (ctx.author.id, items_per_page, offset))).fetchall()
            
            embed = discord.Embed(title=f"🎒 {ctx.author.display_name}'s Bag", color=0x95a5a6)
            desc_parts = [f"💎 Diamonds: **{player_data['diamonds']}**"]
            
            item_texts = [
                f"{'🎫' if self.items_by_id.get(item['item_id'], {}).get('category') == 'tickets' else '⭐' if self.items_by_id.get(item['item_id'], {}).get('category') == 'xp_items' else '📦' if self.items_by_id.get(item['item_id'], {}).get('category') == 'itembox' else '💪'} **{self.items_by_id.get(item['item_id'], {'name': 'Unknown Item'})['name']}** x{item['quantity']}\n   ID: `{item['id']}`" 
                for item in inventory_items
            ]
            
            if item_texts:
                desc_parts.append("\n".join(item_texts))

            embed.description = "\n\n".join(desc_parts)
            
            total_pages = max(1, (total_items + items_per_page - 1) // items_per_page)
            embed.set_footer(text=f"Page {page}/{total_pages} • Total Items: {total_items}")
            return embed, total_pages
        await PaginatorView(ctx, get_page_data).start()

    @commands.command(name='setorder')
    async def set_order(self, ctx, order: str):
        valid_orders = ['number', 'iv', 'level', 'rarity', 'id']
        order_lower = order.lower()
        if order_lower not in valid_orders:
            return await ctx.send(embed=create_error_embed("Invalid Sort Order", f"Choose from: `{', '.join(valid_orders)}`."))
        await set_player_collection_sort_order(ctx.author.id, order_lower)
        await ctx.send(embed=create_success_embed("Sort Order Updated", f"Your collection will now be sorted by **{order_lower.title()}**."))

    @commands.command(name='rearrange')
    async def rearrange_collection(self, ctx):
        user_id = ctx.author.id
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            character_rows = await (await db.execute("SELECT id FROM player_characters WHERE user_id = ? ORDER BY player_character_number ASC", (user_id,))).fetchall()
            if not character_rows:
                return await ctx.send(embed=create_error_embed("Empty Collection", "You have no characters to rearrange."))
            async with db.execute("BEGIN TRANSACTION"):
                for i, row in enumerate(character_rows, 1):
                    await db.execute("UPDATE player_characters SET player_character_number = ? WHERE id = ?", (i, row['id']))
                await db.execute("UPDATE players SET character_count = ? WHERE user_id = ?", (len(character_rows), user_id))
            await db.commit()
        await ctx.send(embed=create_success_embed("Collection Rearranged!", f"Your character numbers are now sequential. You have {len(character_rows)} characters."))

    @commands.command(name='release', aliases=['r'])
    async def release_character(self, ctx, *args):
        if not args:
            return await ctx.send(embed=create_error_embed("No Target Specified", "Use `!release <number>` for a single character or `!release [filters]` for bulk release."))
        user_id = ctx.author.id
        release_list = []
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            all_player_chars = await (await db.execute("SELECT * FROM player_characters WHERE user_id = ?", (user_id,))).fetchall()
        if not all_player_chars:
            return await ctx.send(embed=create_error_embed("No Characters", "You don't have any characters to release."))
        
        if len(args) == 1 and args[0].isdigit():
            char_number_to_release = int(args[0])
            found_char = next((c for c in all_player_chars if c['player_character_number'] == char_number_to_release), None)
            if found_char: 
                release_list.append(found_char)
            else: 
                return await ctx.send(embed=create_error_embed("Not Found", f"You do not own a character with number `{char_number_to_release}`."))
        else:
            filters = self._parse_release_filters(args)
            if not filters:
                return await ctx.send(embed=create_error_embed("Invalid Filters", "No valid filters provided. Example: `!r --iv < 50`"))
            
            def check_condition(value, condition):
                import operator
                ops = {'>': operator.gt, '<': operator.lt, '=': operator.eq, '!=': operator.ne}
                op_func, op_val = condition
                return ops[op_func](value, op_val)

            for char_row in all_player_chars:
                passes = True
                if 'iv' in filters and not check_condition(char_row['iv_percentage'], filters['iv']): passes = False
                if 'level' in filters and not check_condition(char_row['level'], filters['level']): passes = False
                if 'rarity' in filters:
                    base_char = get_character_by_id(char_row['character_id'], self.characters)
                    rarity_value = base_char.get('Rarity') if base_char else None
                    if not rarity_value or not check_condition(rarity_value, filters['rarity']):
                        passes = False
                if passes: 
                    release_list.append(char_row)

        if not release_list:
            return await ctx.send(embed=create_error_embed("No Matches", "No characters in your collection match those filters."))
        
        # --- FIX: Use PULL_COIN_REWARDS for release values ---
        total_coins = sum(PULL_COIN_REWARDS.get(get_character_by_id(c['character_id'], self.characters).get('Rarity', 'Common'), 0) for c in release_list)
        
        view = ReleaseConfirmationView(ctx, release_list, total_coins, self.characters)
        msg = await ctx.send(embed=view.embed, view=view)
        await view.wait()
        
        if view.confirmed:
            # --- FIX: Use dictionary-style access for sqlite3.Row ---
            items_to_return = [c['equipped_item_id'] for c in release_list if 'equipped_item_id' in c.keys() and c['equipped_item_id']]
            
            async with aiosqlite.connect(DATABASE_PATH) as db:
                # Return equipped items to inventory
                for item_id in items_to_return:
                    cursor = await db.execute("SELECT id FROM player_inventory WHERE user_id = ? AND item_id = ?", (user_id, item_id))
                    existing_inv = await cursor.fetchone()
                    if existing_inv:
                        await db.execute("UPDATE player_inventory SET quantity = quantity + 1 WHERE id = ?", (existing_inv[0],))
                    else:
                        await db.execute("INSERT INTO player_inventory (user_id, item_id, quantity) VALUES (?, ?, 1)", (user_id, item_id))

                # Delete the characters
                await db.executemany("DELETE FROM player_characters WHERE id = ?", [(c['id'],) for c in release_list])
                await db.commit()
            
            await update_player_balance(user_id, total_coins)
            
            success_message = f"You released **{len(release_list)}** character(s) and received **{format_number(total_coins)}** coins."
            if items_to_return:
                success_message += f"\n**{len(items_to_return)}** equipped item(s) were returned to your inventory."

            await msg.edit(embed=create_success_embed("Characters Released", success_message), view=None)
        else:
            await msg.edit(embed=create_error_embed("Release Cancelled", "No characters were released."), view=None)

    @commands.command(name='col', aliases=['collection'])
    async def view_collection(self, ctx, *, rarity_filter: str = None):
        items_per_page = 10
        async def get_page_data(page: int):
            offset = (page - 1) * items_per_page
            async with aiosqlite.connect(DATABASE_PATH) as db:
                db.row_factory = aiosqlite.Row
                player_data = await get_player(ctx.author.id, ctx.author.name)
                sort_order = player_data['collection_sort_order'] if player_data else 'number'
                base_query = "FROM player_characters WHERE user_id = ?"
                params = [ctx.author.id]
                if rarity_filter:
                    rarity_chars = [c['id'] for c in self.characters.values() if c.get('Rarity', '').lower() == rarity_filter.lower()]
                    if not rarity_chars: return create_error_embed("Invalid Rarity", f"No characters with rarity '{rarity_filter}'."), 1
                    base_query += f" AND character_id IN ({','.join('?' * len(rarity_chars))})"
                    params.extend(rarity_chars)
                total_count = (await (await db.execute(f"SELECT COUNT(*) {base_query}", tuple(params))).fetchone())[0]
                if total_count == 0: return create_error_embed("No Characters", "You have no characters to display."), 1
                
                if sort_order in ['rarity', 'id']:
                    all_chars = await (await db.execute(f"SELECT * {base_query}", tuple(params))).fetchall()
                    if sort_order == 'rarity':
                        rarity_map = {'Common': 0, 'Rare': 1, 'Epic': 2, 'Legendary': 3, 'Mythic': 4, 'Divine': 5}
                        all_chars.sort(key=lambda x: rarity_map.get(get_character_by_id(x['character_id'], self.characters).get('Rarity'), 0), reverse=True)
                    else:
                        all_chars.sort(key=lambda x: get_character_by_id(x['character_id'], self.characters).get('id', 9999))
                    page_chars = all_chars[offset:offset + items_per_page]
                else:
                    order_by = {'number': 'player_character_number ASC', 'iv': 'iv_percentage DESC', 'level': 'level DESC'}.get(sort_order, 'player_character_number ASC')
                    page_chars = await (await db.execute(f"SELECT * {base_query} ORDER BY {order_by} LIMIT ? OFFSET ?", tuple(params + [items_per_page, offset]))).fetchall()
            
            embed = discord.Embed(title=f"Your Collection • By {sort_order.title()}", color=0x9b59b6)
            
            desc_lines = []
            for c in page_chars:
                char_name = get_character_by_id(c['character_id'], self.characters).get('name', 'N/A')
                # --- FIX: Use dictionary-style access for sqlite3.Row ---
                equipped_indicator = " 🛡️" if 'equipped_item_id' in c.keys() and c['equipped_item_id'] else ""
                desc_lines.append(f"**{c['player_character_number'] or c['id']}** • Lv.{c['level']} • **{char_name}** • {c['iv_percentage']:.1f}% IV{equipped_indicator}")

            embed.description = "\n".join(desc_lines) or "No characters on this page."
            total_pages = max(1, (total_count + items_per_page - 1) // items_per_page)
            embed.set_footer(text=f"Page {page}/{total_pages} • Total: {total_count}")
            return embed, total_pages
        await PaginatorView(ctx, get_page_data).start()

async def setup(bot):
    from data import RANKS, CHARACTERS, ITEMS
    await bot.add_cog(PlayerCog(bot, RANKS, CHARACTERS, ITEMS))
