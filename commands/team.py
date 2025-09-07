import discord
from discord.ext import commands
import aiosqlite
from typing import Optional, List
from db_manager import DATABASE_PATH, get_player, get_player_team, get_character_moveset, set_character_moveset
from utils.embeds import create_error_embed, create_success_embed, create_move_info_embed
from utils.helpers import get_character_by_id

# Universal default moves available to all characters
DEFAULT_MOVES = [
    {"name": "Tackle", "type": "Physical", "power": 40, "accuracy": 100, "level_required": 1},
    {"name": "Energy Blast", "type": "Special", "power": 40, "accuracy": 100, "level_required": 1}
]

def get_all_moves_for_character(character_base, attacks_data):
    """
    Helper function to get all possible moves for a character.
    It combines character-specific moves with universal default moves.
    """
    char_id_str = str(character_base.get('id'))
    character_specific_moves = attacks_data.get('character_attacks', {}).get(char_id_str, {}).get('attacks', [])
    
    combined_moves_dict = {move['name']: move for move in character_specific_moves}
    
    for move in DEFAULT_MOVES:
        if move['name'] not in combined_moves_dict:
            combined_moves_dict[move['name']] = move
            
    return list(combined_moves_dict.values())

async def get_battle_moveset(pc_id: int, character_base: dict, level: int, attacks_data: dict) -> List[dict]:
    """
    A unified function to get the definitive moveset for a character entering a battle.
    - Fetches the player's saved moveset.
    - If no moveset is saved, it creates a default one with the first 2 unlocked moves.
    - Returns the full data for each move in the final moveset.
    """
    all_possible_moves = get_all_moves_for_character(character_base, attacks_data)
    unlocked_moves = [m for m in all_possible_moves if m.get('level_required', 1) <= level]

    learned_move_names = await get_character_moveset(pc_id)

    if not learned_move_names:
        default_moves = sorted(unlocked_moves, key=lambda m: m['level_required'])[:2]
        learned_move_names = [m['name'] for m in default_moves]
    
    final_moveset = [move for move in all_possible_moves if move['name'] in learned_move_names]
    
    return final_moveset if final_moveset else [DEFAULT_MOVES[0]]

class TeamCog(commands.Cog):
    def __init__(self, bot, characters_data, attacks_data):
        self.bot = bot
        self.characters = characters_data
        self.attacks = attacks_data

    @commands.command(name='moveinfo', aliases=['mi'])
    async def move_info(self, ctx, *, move_name: str):
        """Shows detailed information about a specific move."""
        search_name = move_name.lower().strip()
        found_move = None
        character_owner = "Unknown"

        # Search through all character-specific attacks
        for char_id, char_attacks_data in self.attacks.get('character_attacks', {}).items():
            for move in char_attacks_data.get('attacks', []):
                if move.get('name', '').lower() == search_name:
                    found_move = move
                    # Find the character name from the main characters data using the ID
                    owner_char_base = get_character_by_id(int(char_id), self.characters)
                    character_owner = owner_char_base.get('name', 'Unknown')
                    break
            if found_move:
                break
        
        # If not found, check the universal default moves
        if not found_move:
            for move in DEFAULT_MOVES:
                if move.get('name', '').lower() == search_name:
                    found_move = move
                    character_owner = "All Characters"
                    break

        if not found_move:
            return await ctx.send(embed=create_error_embed("Move Not Found", f"No move named `{move_name}` could be found in the game data."))

        embed = create_move_info_embed(found_move, character_owner)
        await ctx.send(embed=embed)

    async def get_selected_character(self, ctx):
        """Helper to get the player's currently selected character."""
        user_id = ctx.author.id
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            player = await get_player(user_id, ctx.author.name)
            if not player or not player['selected_character']:
                await ctx.send(embed=create_error_embed("No Character Selected", "You need to select a character first with `!select <number>`."))
                return None
            
            cursor = await db.execute("SELECT * FROM player_characters WHERE id = ? AND user_id = ?", (player['selected_character'], user_id))
            character = await cursor.fetchone()
            
            if not character:
                await ctx.send(embed=create_error_embed("Selected Character Not Found", "Your selected character could not be found."))
                return None
            return character

    @commands.command(name='moves')
    async def character_moves(self, ctx):
        """Shows the available and learned moves for your selected character."""
        pc_data = await self.get_selected_character(ctx)
        if not pc_data: return

        character_base = get_character_by_id(pc_data['character_id'], self.characters)
        all_possible_moves = get_all_moves_for_character(character_base, self.attacks)
        learned_moves = await get_battle_moveset(pc_data['id'], character_base, pc_data['level'], self.attacks)
        learned_move_names = [m['name'] for m in learned_moves]

        embed = discord.Embed(
            title="Character Moves",
            description=f"Lvl {pc_data['level']} • **{character_base.get('name')}** • {pc_data['iv_percentage']:.1f}% IV",
            color=0xe67e22
        )

        current_moves_text = [f"**{i+1}.** {name}" for i, name in enumerate(learned_move_names)]
        while len(current_moves_text) < 4:
            current_moves_text.append(f"**{len(current_moves_text)+1}.** Empty")
        embed.add_field(name="✅ Current Moveset", value="\n".join(current_moves_text), inline=False)
        
        available_text = []
        for i, move in enumerate(sorted(all_possible_moves, key=lambda m: m['level_required'])):
            status = "✅" if pc_data['level'] >= move.get('level_required', 1) else "🔒"
            available_text.append(f"**{i+1}.** {move['name']} (Lvl {move['level_required']}) {status}")
        
        embed.add_field(name="📖 All Available Moves", value="\n".join(available_text) or "No moves available.", inline=False)
        embed.set_footer(text=f"Use `!learn <move_number>` or `!learn <move_number> <slot_to_replace>`")
        
        await ctx.send(embed=embed)

    @commands.command(name='learn')
    async def learn_moves(self, ctx, new_move_number: int, slot_to_replace: Optional[int] = None):
        """Sets an active move for your selected character."""
        pc_data = await self.get_selected_character(ctx)
        if not pc_data: return

        character_base = get_character_by_id(pc_data['character_id'], self.characters)
        all_possible_moves = sorted(get_all_moves_for_character(character_base, self.attacks), key=lambda m: m['level_required'])
        
        if not (1 <= new_move_number <= len(all_possible_moves)):
            return await ctx.send(embed=create_error_embed("Invalid Move Number", f"'{new_move_number}' is not a valid move number. Use `!moves` to see the list."))

        move_to_learn = all_possible_moves[new_move_number - 1]
        if pc_data['level'] < move_to_learn.get('level_required', 1):
            return await ctx.send(embed=create_error_embed("Move Locked", f"You cannot learn **{move_to_learn['name']}**. It requires Level {move_to_learn['level_required']}."))

        current_moves = await get_battle_moveset(pc_data['id'], character_base, pc_data['level'], self.attacks)
        current_moveset_names = [m['name'] for m in current_moves]

        if move_to_learn['name'] in current_moveset_names:
            return await ctx.send(embed=create_error_embed("Move Already Known", f"**{character_base['name']}** already knows **{move_to_learn['name']}**."))

        if len(current_moveset_names) < 4:
            current_moveset_names.append(move_to_learn['name'])
            await set_character_moveset(pc_data['id'], current_moveset_names)
            return await ctx.send(embed=create_success_embed("Move Learned!", f"**{character_base['name']}** learned **{move_to_learn['name']}**."))

        if slot_to_replace:
            if not (1 <= slot_to_replace <= 4):
                return await ctx.send(embed=create_error_embed("Invalid Slot", "Please choose a slot from 1 to 4 to replace."))
            
            old_move = current_moveset_names[slot_to_replace - 1]
            current_moveset_names[slot_to_replace - 1] = move_to_learn['name']
            await set_character_moveset(pc_data['id'], current_moveset_names)
            return await ctx.send(embed=create_success_embed("Move Swapped!", f"**{character_base['name']}** forgot **{old_move}** and learned **{move_to_learn['name']}**!"))
        else:
            await ctx.send(embed=create_error_embed("Moveset Full", f"Your moveset is full. Use `!learn {new_move_number} <slot (1-4)>` to replace a move."))

    @commands.group(name='team', invoke_without_command=True)
    async def team(self, ctx):
        """View your current 3-character battle team."""
        team_slots = await get_player_team(ctx.author.id)
        team_dict = {row['slot']: row for row in team_slots}
        embed = discord.Embed(title=f"⚔️ {ctx.author.display_name}'s Team", color=0xe67e22)
        
        description = []
        for slot in [1, 2, 3]:
            if slot in team_dict:
                char_row = team_dict[slot]
                character = get_character_by_id(char_row['character_id'], self.characters)
                if character:
                    description.append(f"**{slot} •** `#{char_row['player_character_number'] or char_row['id']}` • Lvl {char_row['level']} • **{character['name']}** • {char_row['iv_percentage']:.1f}% IV")
            else:
                description.append(f"**{slot} •** *Empty Slot*")
        
        embed.description = "\n".join(description)
        await ctx.send(embed=embed)

    @team.command(name='add')
    async def team_add(self, ctx, slot: int, character_number: int):
        """Add a character to a team slot by its collection number."""
        if slot not in [1, 2, 3]:
            return await ctx.send(embed=create_error_embed("Invalid Slot", "Team slots must be 1, 2, or 3."))
        
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT id, character_id FROM player_characters WHERE user_id = ? AND player_character_number = ?", (ctx.author.id, character_number))
            char_data = await cursor.fetchone()
            
            if not char_data:
                return await ctx.send(embed=create_error_embed("Character Not Found", f"You don't own a character with number `{character_number}`."))

            character_unique_id = char_data['id']
            character = get_character_by_id(char_data['character_id'], self.characters)
            
            cursor = await db.execute("SELECT slot FROM player_teams WHERE user_id = ? AND character_id = ?", (ctx.author.id, character_unique_id))
            if await cursor.fetchone():
                return await ctx.send(embed=create_error_embed("Already in Team", f"**{character.get('name')}** is already on your team!"))

            await db.execute("INSERT OR REPLACE INTO player_teams (user_id, slot, character_id) VALUES (?, ?, ?)", (ctx.author.id, slot, character_unique_id))
            await db.commit()
            
            embed = create_success_embed("Team Updated!", f"**{character.get('name')}** was added to team slot {slot}!")
            await ctx.send(embed=embed)

    @team.command(name='remove')
    async def team_remove(self, ctx, character_number: int):
        """Remove a character from your team by its collection number."""
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT id FROM player_characters WHERE user_id = ? AND player_character_number = ?", (ctx.author.id, character_number))
            char_data = await cursor.fetchone()

            if not char_data:
                return await ctx.send(embed=create_error_embed("Not in Collection", f"A character with number `{character_number}` is not in your collection."))

            character_unique_id = char_data['id']
            cursor = await db.execute("DELETE FROM player_teams WHERE user_id = ? AND character_id = ? RETURNING *", (ctx.author.id, character_unique_id))
            removed = await cursor.fetchone()
            await db.commit()

        if removed:
            await ctx.send(embed=create_success_embed("Character Removed", "The character has been removed from your team."))
        else:
            await ctx.send(embed=create_error_embed("Not in Team", f"That character is not in your team."))
            
    @team.command(name='swap')
    async def team_swap(self, ctx, slot1: int, slot2: int):
        """Swap the characters in two team slots."""
        if not (1 <= slot1 <= 3 and 1 <= slot2 <= 3 and slot1 != slot2):
            return await ctx.send(embed=create_error_embed("Invalid Slots", "Please provide two different slot numbers between 1 and 3."))
        
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT slot, character_id FROM player_teams WHERE user_id = ? AND slot IN (?, ?)", (ctx.author.id, slot1, slot2))
            chars_to_swap = await cursor.fetchall()
            if len(chars_to_swap) != 2:
                return await ctx.send(embed=create_error_embed("Swap Failed", "Both slots must contain a character to swap."))
            
            slot_map = {row['slot']: row['character_id'] for row in chars_to_swap}
            await db.execute("UPDATE player_teams SET character_id = ? WHERE user_id = ? AND slot = ?", (slot_map[slot2], ctx.author.id, slot1))
            await db.execute("UPDATE player_teams SET character_id = ? WHERE user_id = ? AND slot = ?", (slot_map[slot1], ctx.author.id, slot2))
            await db.commit()
            await ctx.send(embed=create_success_embed("Team Swapped!", f"Characters in slot {slot1} and {slot2} have been swapped."))

async def setup(bot):
    from data import CHARACTERS, ATTACKS
    await bot.add_cog(TeamCog(bot, CHARACTERS, ATTACKS))

