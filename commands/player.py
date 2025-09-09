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

class InventoryView(discord.ui.View):
    def __init__(self, ctx, items_by_id):
        super().__init__(timeout=180.0)
        self.ctx = ctx
        self.user_id = ctx.author.id
        self.display_name = ctx.author.display_name
        self.items_by_id = items_by_id
        self.category_filter = None  # 'tickets', 'xp_items', 'itembox', 'stat_boosters', None
        self.rarity_filter = None    # 'Common','Rare','Epic','Mythical','Legendary'
        self.stat_filter = None      # 'hp','attack','defense','sp_attack','sp_defense','speed'
        self.page = 1
        self.items_per_page = 10
        # Build Select for tier (row 1)
        options = [
            discord.SelectOption(label='Common', value='Common', emoji='⚪', default=True),
            discord.SelectOption(label='Rare', value='Rare', emoji='🟦'),
            discord.SelectOption(label='Epic', value='Epic', emoji='🟪'),
            discord.SelectOption(label='Mythical', value='Mythical', emoji='🟧'),
            discord.SelectOption(label='Legendary', value='Legendary', emoji='🟨'),
        ]
        self.tier_select = discord.ui.Select(placeholder='Select Tier', min_values=1, max_values=1, options=options, row=1)
        async def on_select(interaction: discord.Interaction):
            if interaction.user.id != self.user_id:
                return await interaction.response.send_message("This menu is not for you.", ephemeral=True)
            value = self.tier_select.values[0]
            self.rarity_filter = value
            self.page = 1
            await self.refresh(interaction)
        self.tier_select.callback = on_select
        self.add_item(self.tier_select)
        self.update_controls()

    def update_controls(self):
        # Enable tier/stat controls only for boosters category
        boosters_active = self.category_filter == 'stat_boosters'
        self.tier_select.disabled = not boosters_active
        # Stat filter buttons exist as children; toggle disabled by custom_id
        for child in self.children:
            if isinstance(child, discord.ui.Button) and child.custom_id and child.custom_id.startswith('stat:'):
                child.disabled = not boosters_active

    def _filtered_view(self):
        # Create a fresh view instance and copy state, then remove unwanted controls
        new_view = InventoryView(self.ctx, self.items_by_id)
        new_view.category_filter = self.category_filter
        new_view.rarity_filter = self.rarity_filter
        new_view.stat_filter = self.stat_filter
        new_view.page = self.page
        new_view.update_controls()
        boosters_active = new_view.category_filter == 'stat_boosters'
        # Remove/keep components according to state
        for child in list(new_view.children):
            # Always remove stat buttons (requirement: remove stats button)
            if isinstance(child, discord.ui.Button) and child.custom_id and child.custom_id.startswith('stat:'):
                new_view.remove_item(child)
            # Hide tier select unless boosters is active
            if isinstance(child, discord.ui.Select):
                if not boosters_active:
                    new_view.remove_item(child)
            # Remove pagination on Home screen (no lists there)
            if isinstance(child, discord.ui.Button) and child.custom_id in ('inv:prev','inv:next'):
                if new_view.category_filter is None:
                    new_view.remove_item(child)
        return new_view

    async def start(self):
        embed = await self.build_embed()
        view = self._filtered_view()
        await self.ctx.send(embed=embed, view=view)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("This inventory is not yours.", ephemeral=True)
            return False
        return True

    async def build_entries(self):
        # Pull diamonds and inventory rows
        player = await get_player(self.user_id, self.display_name)
        diamonds = player['diamonds']
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            rows = await (await db.execute(
                "SELECT id, item_id, quantity FROM player_inventory WHERE user_id = ? AND quantity > 0 ORDER BY item_id",
                (self.user_id,)
            )).fetchall()
        entries = []
        for r in rows:
            meta = self.items_by_id.get(r['item_id']) or {'name': 'Unknown Item', 'category': 'other'}
            entries.append({
                'inv_id': r['id'], 'item_id': r['item_id'], 'quantity': r['quantity'],
                'name': meta.get('name', 'Unknown Item'), 'category': meta.get('category', 'other'),
                'rarity': meta.get('rarity'), 'stat': meta.get('stat'),
            })
        return diamonds, entries

    def _chunk(self, lines):
        chunks, cur, length = [], [], 0
        for line in lines:
            projected = length + (1 if cur else 0) + len(line)
            if projected > 1024:
                chunks.append("\n".join(cur)); cur = [line]; length = len(line)
            else:
                cur.append(line); length = projected
        if cur: chunks.append("\n".join(cur))
        return chunks

    async def build_embed(self):
        diamonds, entries = await self.build_entries()
        if not entries and diamonds == 0:
            return create_error_embed("Empty Inventory", "Your bag is empty. You have no items or diamonds.")
        # Apply category filter
        if self.category_filter:
            entries = [e for e in entries if e['category'] == self.category_filter]
        title = f"🎒 {self.display_name}'s Bag"
        embed = discord.Embed(title=title, color=0x95a5a6)
                # If boosters category: group by tier and stat
        if self.category_filter == 'stat_boosters':
            # Show prompt until a rarity is selected
            if not self.rarity_filter:
                embed.add_field(name="Select Rarity", value="Use the dropdown to view boosters by tier.", inline=False)
                total_pages = 1
                embed.set_footer(text=f"Page {self.page}/{total_pages}")
            else:
                booster_entries = [e for e in entries if e.get('rarity') == self.rarity_filter]
                lines = [f"💪 **{e['name']}** x{e['quantity']}" for e in booster_entries]
                total = len(lines)
                start = (self.page - 1) * self.items_per_page
                end = start + self.items_per_page
                page_lines = lines[start:end]
                for idx, chunk in enumerate(self._chunk(page_lines), start=1):
                    name = f"{self.rarity_filter} Boosters" if idx == 1 else f"{self.rarity_filter} Boosters (Part {idx})"
                    embed.add_field(name=name, value=chunk, inline=False)
                total_pages = max(1, (total + self.items_per_page - 1) // self.items_per_page)
                embed.set_footer(text=f"Page {self.page}/{total_pages} • Total Items: {total}")
                # Toggle pagination button states
                for child in self.children:
                    if isinstance(child, discord.ui.Button) and child.custom_id in ('inv:prev','inv:next'):
                        child.disabled = (child.custom_id == 'inv:prev' and self.page <= 1) or (child.custom_id == 'inv:next' and self.page >= total_pages)
        else:
            # Non-booster items: group and paginate lines
            cat_emoji = {'tickets': '🎫', 'xp_items': '⭐', 'itembox': '📦', 'stat_boosters': '💪', 'other': '🧩'}
            # Tickets view: show diamonds and tickets only
            if self.category_filter == 'items':
                embed.add_field(name="💎 Diamonds", value=str(diamonds), inline=False)

                
            lines = []
            for e in entries:
                # In All category, skip tickets and boosters
                if self.category_filter is None and e['category'] in ('tickets', 'stat_boosters'):
                    continue
                if self.category_filter == 'items' and e['category'] not in ('tickets', 'itembox'):
                    continue
                
                emoji = cat_emoji.get(e['category'], '🧩')
                lines.append(f"{emoji} **{e['name']}** x{e['quantity']}\n   InvID: `{e['inv_id']}`")
            total = len(lines)
            if self.category_filter is None and total == 0:
                embed.add_field(
                    name="Inventory Home",
                    value=(
                        "Use the buttons below to navigate:\n"
                        "• Tap 🎫 Tk to view Diamonds and Tickets\n"
                        "• Tap 💪 Boost to view Stat Boosters by rarity (use the dropdown)"
                    ),
                    inline=False
                )
                total_pages = 1
                embed.set_footer(text=f"Page 1/1 • Use Tk or Boost to view items")
            else:
                start = (self.page - 1) * self.items_per_page
                end = start + self.items_per_page
                page_lines = lines[start:end]
                for idx, chunk in enumerate(self._chunk(page_lines), start=1):
                    name = f"Items (Part {idx})" if idx > 1 else "Items"
                    embed.add_field(name=name, value=chunk, inline=False)
                total_pages = max(1, (total + self.items_per_page - 1) // self.items_per_page)
                embed.set_footer(text=f"Page {self.page}/{total_pages} • Total Items: {total}")
                # Toggle pagination button states
                for child in self.children:
                    if isinstance(child, discord.ui.Button) and child.custom_id in ('inv:prev','inv:next'):
                        child.disabled = (child.custom_id == 'inv:prev' and self.page <= 1) or (child.custom_id == 'inv:next' and self.page >= total_pages)
        # Update controls state
        self.update_controls()
        # Footer hint for active filters
        filters = []
        if self.category_filter: filters.append(f"Category: {self.category_filter}")
        if self.rarity_filter: filters.append(f"Tier: {self.rarity_filter}")
        if self.stat_filter: filters.append(f"Stat: {self.stat_filter}")
        if filters:
            embed.set_footer(text=(embed.footer.text + " • " if embed.footer and embed.footer.text else "") + " • ".join(filters))
        return embed

    async def refresh(self, interaction: discord.Interaction):
        embed = await self.build_embed()
        view = self._filtered_view()
        await interaction.response.edit_message(embed=embed, view=view)

    # Category buttons (Row 0) compact
    @discord.ui.button(label='Home', style=discord.ButtonStyle.secondary, emoji='🏠', row=0)
    async def cat_all(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.category_filter = None; self.rarity_filter = None; self.stat_filter = None; self.page = 1
        await self.refresh(interaction)

    @discord.ui.button(label='items', style=discord.ButtonStyle.secondary, emoji='🎫', row=0)
    async def cat_tickets(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.category_filter = 'items'; self.rarity_filter = None; self.stat_filter = None; self.page = 1
        await self.refresh(interaction)

    
    
    @discord.ui.button(label='Boost', style=discord.ButtonStyle.secondary, emoji='💪', row=0)
    async def cat_boost(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.category_filter = 'stat_boosters'; self.page = 1; self.rarity_filter = 'Common'
        await self.refresh(interaction)

    # Stat filter buttons (Row 2), compact labels
    @discord.ui.button(label='HP', style=discord.ButtonStyle.primary, emoji='❤️', custom_id='stat:hp', row=2)
    async def stat_hp(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stat_filter = None if self.stat_filter == 'hp' else 'hp'
        await self.refresh(interaction)

    @discord.ui.button(label='ATK', style=discord.ButtonStyle.primary, emoji='⚔️', custom_id='stat:attack', row=2)
    async def stat_atk(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stat_filter = None if self.stat_filter == 'attack' else 'attack'
        await self.refresh(interaction)

    @discord.ui.button(label='DEF', style=discord.ButtonStyle.primary, emoji='🛡️', custom_id='stat:defense', row=2)
    async def stat_def(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stat_filter = None if self.stat_filter == 'defense' else 'defense'
        await self.refresh(interaction)

    @discord.ui.button(label='SpA', style=discord.ButtonStyle.primary, emoji='✨', custom_id='stat:sp_attack', row=3)
    async def stat_spa(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stat_filter = None if self.stat_filter == 'sp_attack' else 'sp_attack'
        await self.refresh(interaction)

    @discord.ui.button(label='SpD', style=discord.ButtonStyle.primary, emoji='🧱', custom_id='stat:sp_defense', row=3)
    async def stat_spd(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stat_filter = None if self.stat_filter == 'sp_defense' else 'sp_defense'
        await self.refresh(interaction)

    @discord.ui.button(label='SPD', style=discord.ButtonStyle.primary, emoji='🌀', custom_id='stat:speed', row=3)
    async def stat_spe(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stat_filter = None if self.stat_filter == 'speed' else 'speed'
        await self.refresh(interaction)

    # Pagination controls (Row 3) for non-boosters
    @discord.ui.button(label='◀', style=discord.ButtonStyle.secondary, custom_id='inv:prev', row=4)
    async def prev_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.page > 1:
            self.page -= 1
        await self.refresh(interaction)

    @discord.ui.button(label='▶', style=discord.ButtonStyle.secondary, custom_id='inv:next', row=4)
    async def next_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page += 1
        await self.refresh(interaction)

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
    async def view_inventory(self, ctx, *args):
        """Interactive inventory with category, tier, and stat filters."""
        view = InventoryView(ctx, self.items_by_id)
        # Optional initial category via args
        valid_cats = {'tickets': 'tickets', 'ticket': 'tickets', 'tk': 'tickets',
                      'xp': 'xp_items', 'xpitems': 'xp_items',
                      'itembox': 'itembox', 'box': 'itembox', 'boxes': 'itembox',
                      'boosters': 'stat_boosters', 'booster': 'stat_boosters'}
        if args:
            first = args[0].lower()
            if first in valid_cats:
                view.category_filter = valid_cats[first]
        await view.start()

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
