import discord
from discord.ext import commands
import string
import random
import aiosqlite
from datetime import datetime
from db_manager import DATABASE_PATH, MARKET_DB_PATH, get_player, update_player_balance
from utils.embeds import create_error_embed, create_success_embed
from utils.helpers import format_number, get_character_by_id

class MarketCog(commands.Cog):
    def __init__(self, bot, characters_data):
        self.bot = bot
        self.characters = characters_data

    async def generate_unique_listing_id(self, length=5):
        """Generate a unique, 5-character, case-insensitive alphanumeric listing ID."""
        async with aiosqlite.connect(MARKET_DB_PATH) as db:
            while True:
                listing_id = ''.join(random.choices(string.ascii_uppercase + string.digits, k=length))
                cursor = await db.execute("SELECT 1 FROM market_listings WHERE listing_id = ?", (listing_id,))
                if await cursor.fetchone() is None:
                    return listing_id

    def parse_filters(self, args):
        """Parse command arguments like '--iv 90' into a dictionary."""
        filters = {}
        i = 0
        while i < len(args):
            if args[i].startswith('--'):
                filter_name = args[i][2:].lower()
                if i + 1 < len(args) and not args[i + 1].startswith('--'):
                    try:
                        filters[filter_name] = int(args[i + 1])
                        i += 2
                    except ValueError:
                        i += 1 
                else:
                    i += 1
            else:
                i += 1
        return filters

    @commands.group(name='market', aliases=['m'], invoke_without_command=True)
    async def market(self, ctx, page: int = 1):
        """View character listings on the market."""
        items_per_page = 10
        offset = (page - 1) * items_per_page
        async with aiosqlite.connect(MARKET_DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT COUNT(*) FROM market_listings")
            total_count = (await cursor.fetchone())[0]
            if total_count == 0:
                return await ctx.send(embed=create_error_embed("Market Empty", "No characters are listed. Use `!market add` to sell one!"))

            cursor = await db.execute(
                "SELECT listing_id, character_id, level, price FROM market_listings ORDER BY listed_at DESC LIMIT ? OFFSET ?",
                (items_per_page, offset)
            )
            listings = await cursor.fetchall()

        embed = discord.Embed(title="Character Market", color=0x3498db)
        market_text = []
        for row in listings:
            character = get_character_by_id(row['character_id'], self.characters)
            if character:
                market_text.append(f"`{row['listing_id']}` • Lvl {row['level']} • **{character['name']}** • {format_number(row['price'])} coins")
        
        embed.description = "\n".join(market_text) or "No listings on this page."
        total_pages = max(1, (total_count + items_per_page - 1) // items_per_page)
        embed.set_footer(text=f"Page {page}/{total_pages} • Use !market buy <ID>")
        await ctx.send(embed=embed)

    @market.command(name='add')
    async def market_add(self, ctx, character_number: int, price: int):
        """List one of your characters on the market by its collection number."""
        if price <= 0:
            return await ctx.send(embed=create_error_embed("Invalid Price", "Price must be a positive number."))

        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            
            # --- FIX: Look up the character by its sequential collection number ---
            cursor = await db.execute("SELECT * FROM player_characters WHERE user_id = ? AND player_character_number = ?", (ctx.author.id, character_number))
            char_to_list = await cursor.fetchone()
            
            if not char_to_list:
                return await ctx.send(embed=create_error_embed("Character Not Found", f"You don't own a character with collection number `{character_number}`."))

            # Store the unique ID of the character to be deleted
            character_unique_id = char_to_list['id']
            char_data = dict(char_to_list)
            character = get_character_by_id(char_data['character_id'], self.characters)
            listing_id = await self.generate_unique_listing_id()

            market_data = {
                "listing_id": listing_id, "user_id": ctx.author.id, "price": price,
                "listed_at": datetime.now().isoformat(), "original_pc_id": char_data['id'],
                "character_id": char_data['character_id'], "level": char_data['level'], "xp": char_data['xp'],
                "iv_percentage": char_data['iv_percentage'], "hp_iv": char_data['hp_iv'],
                "attack_iv": char_data['attack_iv'], "defense_iv": char_data['defense_iv'],
                "sp_attack_iv": char_data['sp_attack_iv'], "sp_defense_iv": char_data['sp_defense_iv'],
                "speed_iv": char_data['speed_iv'], "equipped_item_id": char_data.get('equipped_item_id')
            }

            columns = ', '.join(market_data.keys())
            placeholders = ', '.join('?' * len(market_data))
            
            async with aiosqlite.connect(MARKET_DB_PATH) as market_db:
                await market_db.execute(f"INSERT INTO market_listings ({columns}) VALUES ({placeholders})", tuple(market_data.values()))
                await market_db.commit()
            
            # Delete the character from the player's collection using its unique ID
            await db.execute("DELETE FROM player_characters WHERE id = ?", (character_unique_id,))
            await db.commit()

            await ctx.send(embed=create_success_embed("Listed on Market!", f"**{character['name']}** is now listed for **{format_number(price)}** coins.\nMarket ID: `{listing_id}`"))

    @market.command(name='buy')
    async def market_buy(self, ctx, listing_id: str):
        """Buy a character from the market."""
        buyer_id = ctx.author.id
        listing_id = listing_id.upper()
        
        async with aiosqlite.connect(MARKET_DB_PATH) as market_db:
            market_db.row_factory = aiosqlite.Row
            cursor = await market_db.execute("SELECT * FROM market_listings WHERE listing_id = ?", (listing_id,))
            listing = await cursor.fetchone()
            
            if not listing:
                return await ctx.send(embed=create_error_embed("Listing Not Found", f"No listing with ID `{listing_id}` exists."))

            listing_data = dict(listing)
            seller_id = listing_data['user_id']
            price = listing_data['price']

            if buyer_id == seller_id:
                return await ctx.send(embed=create_error_embed("Cannot Buy", "You cannot buy your own listing."))

            buyer_player = await get_player(buyer_id, ctx.author.name)
            if buyer_player['balance'] < price:
                return await ctx.send(embed=create_error_embed("Insufficient Funds", f"You need **{format_number(price)}** coins."))

            char_data_to_insert = {
            'user_id': buyer_id, 'character_id': listing_data['character_id'],
            'level': listing_data['level'], 'xp': listing_data['xp'], 'iv_percentage': listing_data['iv_percentage'],
            'hp_iv': listing_data['hp_iv'], 'attack_iv': listing_data['attack_iv'], 'defense_iv': listing_data['defense_iv'],
            'sp_attack_iv': listing_data['sp_attack_iv'], 'sp_defense_iv': listing_data['sp_defense_iv'], 'speed_iv': listing_data['speed_iv'],
            'equipped_item_id': listing_data.get('equipped_item_id')
        }
            
            columns = ', '.join(char_data_to_insert.keys())
            placeholders = ', '.join('?' * len(char_data_to_insert))

            async with aiosqlite.connect(DATABASE_PATH) as db:
                await db.execute(f"INSERT INTO player_characters ({columns}) VALUES ({placeholders})", tuple(char_data_to_insert.values()))
                await db.commit()

            await market_db.execute("DELETE FROM market_listings WHERE listing_id = ?", (listing_id,))
            await market_db.commit()
            
            tax = int(price * 0.05)
            earnings = price - tax
            await update_player_balance(buyer_id, -price)
            await update_player_balance(seller_id, earnings)

            character = get_character_by_id(listing_data['character_id'], self.characters)
            await ctx.send(embed=create_success_embed("Purchase Successful!", f"You bought **{character['name']}** for **{format_number(price)}** coins!"))

    @market.command(name='remove')
    async def market_remove(self, ctx, listing_id: str):
        """Remove one of your listings from the market."""
        remover_id = ctx.author.id
        listing_id = listing_id.upper()

        async with aiosqlite.connect(MARKET_DB_PATH) as market_db:
            market_db.row_factory = aiosqlite.Row
            cursor = await market_db.execute("SELECT * FROM market_listings WHERE listing_id = ?", (listing_id,))
            listing = await cursor.fetchone()

            if not listing:
                return await ctx.send(embed=create_error_embed("Listing Not Found", f"No listing with ID `{listing_id}` exists."))
            
            listing_data = dict(listing)
            if remover_id != listing_data['user_id']:
                return await ctx.send(embed=create_error_embed("Permission Denied", "You can only remove your own listings."))

            char_data_to_insert = {
            'user_id': remover_id, 'character_id': listing_data['character_id'],
            'level': listing_data['level'], 'xp': listing_data['xp'], 'iv_percentage': listing_data['iv_percentage'],
            'hp_iv': listing_data['hp_iv'], 'attack_iv': listing_data['attack_iv'], 'defense_iv': listing_data['defense_iv'],
            'sp_attack_iv': listing_data['sp_attack_iv'], 'sp_defense_iv': listing_data['sp_defense_iv'], 'speed_iv': listing_data['speed_iv'],
            'equipped_item_id': listing_data.get('equipped_item_id')
            }
            columns = ', '.join(char_data_to_insert.keys())
            placeholders = ', '.join('?' * len(char_data_to_insert))

            async with aiosqlite.connect(DATABASE_PATH) as db:
                await db.execute(f"INSERT INTO player_characters ({columns}) VALUES ({placeholders})", tuple(char_data_to_insert.values()))
                await db.commit()

            await market_db.execute("DELETE FROM market_listings WHERE listing_id = ?", (listing_id,))
            await market_db.commit()

            character = get_character_by_id(listing_data['character_id'], self.characters)
            await ctx.send(embed=create_success_embed("Listing Removed", f"You have removed **{character['name']}** from the market."))

    @market.command(name='search')
    async def market_search(self, ctx, *, query: str):
        """Search the market by name with filters (e.g., !market search Zoro --iv 80)."""
        args = query.split()
        search_term = [arg for arg in args if not arg.startswith('--')]
        search_name = " ".join(search_term)
        filters = self.parse_filters(args)

        async with aiosqlite.connect(MARKET_DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            sql_query = "SELECT * FROM market_listings"
            conditions = []
            params = []

            if 'iv' in filters:
                conditions.append("iv_percentage >= ?")
                params.append(filters['iv'])
            
            if conditions:
                sql_query += " WHERE " + " AND ".join(conditions)
            
            cursor = await db.execute(sql_query, tuple(params))
            all_listings = await cursor.fetchall()

        results = []
        if search_name:
            for listing in all_listings:
                char = get_character_by_id(listing['character_id'], self.characters)
                if char and search_name.lower() in char.get('name', '').lower():
                    results.append(listing)
        else:
            results = all_listings

        if not results:
            return await ctx.send(embed=create_error_embed("No Results", "No market listings match your search criteria."))

        embed = discord.Embed(title=f"Market Search: '{query}'", color=0xe67e22)
        result_text = []
        for row in results[:10]:
            character = get_character_by_id(row['character_id'], self.characters)
            if character:
                result_text.append(f"`{row['listing_id']}` • Lvl {row['level']} • **{character['name']}** • {format_number(row['price'])} coins")
        
        embed.description = "\n".join(result_text)
        await ctx.send(embed=embed)

async def setup(bot):
    from data import CHARACTERS
    await bot.add_cog(MarketCog(bot, CHARACTERS))
