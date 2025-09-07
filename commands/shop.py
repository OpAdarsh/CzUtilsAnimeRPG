import discord
from discord.ext import commands
import random
import aiosqlite
from datetime import datetime, timedelta
from db_manager import get_player, update_player_balance, DATABASE_PATH
from utils.embeds import create_purchase_embed, create_error_embed, create_success_embed
from utils.helpers import format_number, get_character_by_id, format_time

class ShopView(discord.ui.View):
    """An interactive view for paginating through the item shop."""
    def __init__(self, ctx, items_data):
        super().__init__(timeout=180.0)
        self.ctx = ctx
        self.items_data = items_data
        # Define the categories and their display names for pagination
        self.categories = [
            {'key': 'tickets', 'name': 'Tickets', 'aliases': ['tk', 'ticket']},
            {'key': 'xp_items', 'name': 'XP Items', 'aliases': ['xp']},
            {'key': 'itembox', 'name': 'Item Boxes', 'aliases': ['box', 'boxes']}
        ]
        self.current_page = 0
        self.update_buttons()

    def format_page(self):
        """Creates an embed for the current shop category."""
        category_info = self.categories[self.current_page]
        category_key = category_info['key']
        category_name = category_info['name']
        
        embed = discord.Embed(
            title=f"Shop - {category_name}",
            description="Use `!buy <id> [qty]` to purchase items.",
            color=0x3498db
        )

        category_items = self.items_data.get(category_key, {})
        if not category_items:
            embed.description = "There are no items in this category."
        else:
            items_text = []
            for item in category_items.values():
                items_text.append(f"**{item['name']}** (ID: `{item['id']}`)\n└ **{format_number(item['price'])}** coins")
            embed.description = "\n\n".join(items_text)

        embed.set_footer(text=f"Page {self.current_page + 1}/{len(self.categories)}")
        return embed

    def update_buttons(self):
        """Enables or disables the pagination buttons based on the current page."""
        if len(self.children) >= 2:
            self.children[0].disabled = self.current_page == 0
            self.children[1].disabled = self.current_page >= len(self.categories) - 1

    @discord.ui.button(label="◀ Previous", style=discord.ButtonStyle.secondary, disabled=True)
    async def previous_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await interaction.response.send_message("This is not for you!", ephemeral=True)
        
        self.current_page -= 1
        self.update_buttons()
        embed = self.format_page()
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Next ▶", style=discord.ButtonStyle.primary)
    async def next_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await interaction.response.send_message("This is not for you!", ephemeral=True)

        self.current_page += 1
        self.update_buttons()
        embed = self.format_page()
        await interaction.response.edit_message(embed=embed, view=self)

class ShopCog(commands.Cog):
    def __init__(self, bot, items_data, characters_data):
        self.bot = bot
        self.items = items_data
        self.characters = characters_data

    @commands.command(name='shop')
    async def view_shop(self, ctx, category: str = None):
        """View the shop with interactive pages for each category."""
        shop_items = {k: v for k, v in self.items.items() if k != 'stat_boosters'}
        view = ShopView(ctx, shop_items)
        
        if category:
            category_lower = category.lower()
            for i, cat_info in enumerate(view.categories):
                if category_lower == cat_info['key'] or category_lower in cat_info.get('aliases', []):
                    view.current_page = i
                    break
        
        view.update_buttons()
        initial_embed = view.format_page()
        await ctx.send(embed=initial_embed, view=view)

    @commands.command(name='buyitem', aliases=['buy'])
    async def buy_item(self, ctx, item_id: int, quantity: int = 1):
        """Buy an item from the shop by its ID."""
        if not 0 < quantity <= 99:
            return await ctx.send(embed=create_error_embed("Invalid Quantity", "Quantity must be between 1 and 99."))

        item = next((item_data for category in self.items.values() for item_data in category.values() if item_data.get('id') == item_id), None)

        if not item or 'stat_boosters' in [k for k, v in self.items.items() if item in v.values()]:
            return await ctx.send(embed=create_error_embed("Item Not Found", f"No purchasable item with ID: `{item_id}`"))

        player = await get_player(ctx.author.id, ctx.author.name)
        total_cost = item['price'] * quantity
        
        if player['balance'] < total_cost:
            return await ctx.send(embed=create_error_embed("Insufficient Funds", f"You need **{format_number(total_cost)}** coins but only have **{format_number(player['balance'])}**."))

        # --- LOGIC FOR INSTANT-USE ITEMS ---
        if item.get('effect') == 'xp_boost':
            if quantity > 1:
                return await ctx.send(embed=create_error_embed("Invalid Quantity", "You can only activate one XP Booster at a time."))
            if not player['selected_character']:
                return await ctx.send(embed=create_error_embed("No Character Selected", "You must select a character with `!select <id>` before activating an XP Booster."))
            
            if player.get('xp_boost_active') and player.get('xp_boost_ends_at'):
                ends_at = datetime.fromisoformat(player['xp_boost_ends_at'])
                if datetime.now() < ends_at:
                    await ctx.send(f"⚠️ Warning: You have an active XP Boost. Buying a new one will overwrite it.", delete_after=10)

            await update_player_balance(ctx.author.id, -total_cost)
            now = datetime.now()
            duration = timedelta(seconds=item.get('duration', 3600))
            ends_at = now + duration
            
            async with aiosqlite.connect(DATABASE_PATH) as db:
                await db.execute(
                    "UPDATE players SET xp_boost_active = 1, xp_boost_multiplier = ?, xp_boost_ends_at = ? WHERE user_id = ?",
                    (item.get('value', 2), ends_at.isoformat(), ctx.author.id)
                )
                await db.commit()

            async with aiosqlite.connect(DATABASE_PATH) as db:
                db.row_factory = aiosqlite.Row
                pc_cursor = await db.execute("SELECT character_id FROM player_characters WHERE id = ?", (player['selected_character'],))
                pc_data = await pc_cursor.fetchone()
                char_base = get_character_by_id(pc_data['character_id'], self.characters)
                char_name = char_base.get('name', 'your selected character')

            embed = create_success_embed("XP Booster Activated!", f"You activated a **{item['name']}**!\nYour selected character, **{char_name}**, will now receive boosted chat XP.")
            embed.set_footer(text=f"This boost will expire in {format_time(duration.total_seconds())}.")
            return await ctx.send(embed=embed)

        elif item.get('effect') == 'instant_level':
            if not player['selected_character']:
                return await ctx.send(embed=create_error_embed("No Character Selected", "You must select a character with `!select <id>` before buying a Candy."))

            await update_player_balance(ctx.author.id, -total_cost)

            async with aiosqlite.connect(DATABASE_PATH) as db:
                db.row_factory = aiosqlite.Row
                pc_cursor = await db.execute("SELECT level, character_id FROM player_characters WHERE id = ?", (player['selected_character'],))
                pc_data = await pc_cursor.fetchone()
                
                new_level = pc_data['level'] + (item.get('value', 1) * quantity)
                await db.execute("UPDATE player_characters SET level = ?, xp = 0 WHERE id = ?", (new_level, player['selected_character']))
                await db.commit()

                char_base = get_character_by_id(pc_data['character_id'], self.characters)
                char_name = char_base.get('name', 'Your character')
                
                embed = create_success_embed("Leveled Up!", f"You used **{quantity}x {item['name']}** on **{char_name}**.\nIt grew to **Level {new_level}**!")
                return await ctx.send(embed=embed)

        # --- End of instant-use logic, proceed with original logic for other items ---
        
        await update_player_balance(ctx.author.id, -total_cost)
        
        rewards = []
        async with aiosqlite.connect(DATABASE_PATH) as db:
            if item.get('effect') == 'random_item':
                for _ in range(quantity):
                    reward = self.get_random_item_box_reward()
                    if reward:
                        rewards.append(reward)
                        cursor = await db.execute("SELECT id FROM player_inventory WHERE user_id = ? AND item_id = ?", (ctx.author.id, reward['id']))
                        existing_reward = await cursor.fetchone()
                        if existing_reward:
                            await db.execute("UPDATE player_inventory SET quantity = quantity + 1 WHERE id = ?", (existing_reward[0],))
                        else:
                            await db.execute("INSERT INTO player_inventory (user_id, item_id, quantity) VALUES (?, ?, 1)", (ctx.author.id, reward['id']))
            else:
                cursor = await db.execute("SELECT id FROM player_inventory WHERE user_id = ? AND item_id = ?", (ctx.author.id, item_id))
                existing_item = await cursor.fetchone()
                if existing_item:
                    await db.execute("UPDATE player_inventory SET quantity = quantity + ? WHERE id = ?", (quantity, existing_item[0]))
                else:
                    await db.execute("INSERT INTO player_inventory (user_id, item_id, quantity) VALUES (?, ?, ?)", (ctx.author.id, item_id, quantity))
            
            await db.commit()
        
        embed = create_purchase_embed(item, quantity, total_cost, rewards)
        await ctx.send(embed=embed)

    def get_random_item_box_reward(self):
        """Gets a random stat booster based on rebalanced, weighted rarity chances."""
        rand = random.random() * 100
        # New cumulative probabilities: Common: 75%, Rare: 15%, Epic: 8%, Mythical: 1.5%, Legendary: 0.5%
        rarity_map = {"Common": 75, "Rare": 90, "Epic": 98, "Mythical": 99.5}
        
        chosen_rarity = "Legendary" # Fallback for the top 0.5%
        for rarity, chance in rarity_map.items():
            if rand <= chance:
                chosen_rarity = rarity
                break
        
        stat_boosters = [item for item in self.items.get('stat_boosters', {}).values() if item['rarity'] == chosen_rarity]
        return random.choice(stat_boosters) if stat_boosters else None

async def setup(bot):
    from data import ITEMS, CHARACTERS
    await bot.add_cog(ShopCog(bot, ITEMS, CHARACTERS))
