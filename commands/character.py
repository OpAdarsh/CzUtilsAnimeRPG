import discord
from discord.ext import commands
import aiosqlite
from typing import Optional
from db_manager import DATABASE_PATH, get_player
from utils.embeds import create_character_info_embed, create_error_embed, create_success_embed, create_base_character_info_embed
from utils.helpers import get_character_by_id, get_character_by_name, calculate_xp_needed
from views.list_view import ListView

class CharacterCog(commands.Cog):
    def __init__(self, bot, characters_data, abilities_data, attacks_data):
        self.bot = bot
        self.characters = characters_data
        self.abilities = abilities_data
        self.attacks = attacks_data

    @commands.command(name='select')
    async def select_character(self, ctx, character_number: int):
        """Select a character from your collection by its number."""
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT id, character_id, level FROM player_characters WHERE player_character_number = ? AND user_id = ?", (character_number, ctx.author.id))
            selected_char_data = await cursor.fetchone()

            if not selected_char_data:
                return await ctx.send(embed=create_error_embed("Character Not Found", f"You don't own a character with the number `{character_number}`."))

            character = get_character_by_id(selected_char_data['character_id'], self.characters)

            await db.execute("UPDATE players SET selected_character = ? WHERE user_id = ?", (selected_char_data['id'], ctx.author.id))
            await db.commit()

            embed = create_success_embed("Active Character Set", f"**{character.get('name', 'Unknown')}** (Level {selected_char_data['level']}) is now your active character!")
            await ctx.send(embed=embed)

    @commands.command(name='info', aliases=['i', 'il', 'infolatest'])
    async def character_info(self, ctx, *, character_identifier: Optional[str] = None):
        """Shows info for your active, a specific, or your latest character."""
        user_id = ctx.author.id
        
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            char_db_data = None

            if character_identifier is None:
                player_data = await get_player(user_id, ctx.author.name)
                target_pc_id = player_data['selected_character'] 
                if not target_pc_id:
                    return await ctx.send(embed=create_error_embed("No Character Selected", "Use `!select <number>` to set an active character, or use `!info <number>`."))
                cursor = await db.execute("SELECT * FROM player_characters WHERE id = ? AND user_id = ?", (target_pc_id, user_id))
                char_db_data = await cursor.fetchone()
            
            elif character_identifier.lower() in ['latest', '0']:
                cursor = await db.execute("SELECT * FROM player_characters WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,))
                char_db_data = await cursor.fetchone()
                if not char_db_data:
                    return await ctx.send(embed=create_error_embed("No Characters Found", "You don't have any characters in your collection yet."))
            
            elif character_identifier.isdigit():
                target_number = int(character_identifier)
                cursor = await db.execute("SELECT * FROM player_characters WHERE player_character_number = ? AND user_id = ?", (target_number, user_id))
                char_db_data = await cursor.fetchone()
            
            else:
                return await ctx.send(embed=create_error_embed("Invalid Input", "Please provide a valid character number, 'latest', or leave it blank for your active character."))

        if not char_db_data:
            return await ctx.send(embed=create_error_embed("Character Not Found", f"Could not find the specified character in your collection."))

        character_base_data = get_character_by_id(char_db_data['character_id'], self.characters)
        if not character_base_data:
            return await ctx.send(embed=create_error_embed("Data Mismatch", "Could not find base data for this character. It may have been removed from the game."))

        ivs = {key: char_db_data[key] for key in char_db_data.keys() if key.endswith('_iv')}
        equipped_item_id = char_db_data['equipped_item_id'] if 'equipped_item_id' in char_db_data.keys() else None
        xp_needed = calculate_xp_needed(char_db_data['level'])

        embed = create_character_info_embed(
            character_base_data, 
            char_db_data['level'], 
            char_db_data['xp'], 
            xp_needed, 
            char_db_data['iv_percentage'], 
            ivs, 
            equipped_item_id,
            self.abilities,
            character_base_data.get('id')
        )
        await ctx.send(embed=embed)

    @commands.command(name='list', aliases=['charinfo'])
    async def list_all_characters(self, ctx, *args):
        """Shows all characters, with optional filters for rarity or name/ID search."""
        rarity_filters = []
        search_terms = []
        valid_rarities = ['common', 'rare', 'epic', 'legendary', 'mythic', 'divine']

        for arg in args:
            if arg.lower().startswith('--'):
                rarity = arg[2:].lower()
                if rarity in valid_rarities:
                    rarity_filters.append(rarity.capitalize())
            else:
                search_terms.append(arg)
        
        search_query = " ".join(search_terms) if search_terms else None

        # Prepare the full character list with names included
        all_chars_with_names = []
        for name, data in self.characters.items():
            char_info = data.copy()
            char_info['name'] = name
            all_chars_with_names.append(char_info)
        
        # If the search query is a number and no rarity filters are applied, treat it as a direct ID lookup
        if search_query and search_query.isdigit() and not rarity_filters:
            char_id = int(search_query)
            character = get_character_by_id(char_id, self.characters)
            if character:
                embed = create_base_character_info_embed(character, self.abilities)
                return await ctx.send(embed=embed)
        
        # Start with the full list and apply filters sequentially
        filtered_list = all_chars_with_names
        
        if rarity_filters:
            filtered_list = [c for c in filtered_list if c.get('Rarity') in rarity_filters]

        if search_query:
            filtered_list = [c for c in filtered_list if search_query.lower() in c.get('name', '').lower()]

        if not filtered_list:
            return await ctx.send(embed=create_error_embed("No Results Found", "No characters match your specified filters or search term."))
        
        # If there's exactly one match and it's from a name search (not rarity filter), show detailed character info
        if len(filtered_list) == 1 and search_query and not rarity_filters:
            character = filtered_list[0]
            embed = create_base_character_info_embed(character, self.abilities)
            return await ctx.send(embed=embed)
        
        # Sort the final list and display it
        sorted_data = sorted(filtered_list, key=lambda c: c['id'])
        
        view = ListView(ctx.author, sorted_data, "character_list")
        initial_embed = view.format_page(0)
        
        # Update the title if filters were used
        if rarity_filters or search_query:
            filter_names = ", ".join(rarity_filters)
            title = f"Character Index"
            if filter_names:
                title += f" ({filter_names})"
            initial_embed.title = title
        
        await ctx.send(embed=initial_embed, view=view)

async def setup(bot):
    from data import CHARACTERS, ABILITIES, ATTACKS
    await bot.add_cog(CharacterCog(bot, CHARACTERS, ABILITIES, ATTACKS))
