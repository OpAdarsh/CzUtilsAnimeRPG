import discord
from discord.ext import commands
import aiosqlite
from db_manager import DATABASE_PATH
from utils.embeds import create_error_embed, create_success_embed
from utils.helpers import get_character_by_id

class EquipmentCog(commands.Cog):
    """
    This Cog consolidates all logic for equipping and using items.
    """
    def __init__(self, bot, items_data, characters_data):
        self.bot = bot
        self.characters = characters_data
        
        self.items_by_id = {}
        for category_name, category_items in items_data.items():
            for item_details in category_items.values():
                item_details['category'] = category_name
                self.items_by_id[item_details['id']] = item_details

    async def apply_item_effect(self, db, ctx, item_data, pc_data, character_base):
        """
        A central function to handle the logic for different item effects.
        Returns True if the item should be consumed, False otherwise.
        """
        effect = item_data.get('effect')
        
        if item_data.get('category') == 'stat_boosters':
            # This is an equippable item.
            # Safely check if an item is already equipped.
            current_equipped_id = pc_data['equipped_item_id'] if 'equipped_item_id' in pc_data.keys() else None

            if current_equipped_id:
                await ctx.send(embed=create_error_embed("Item Already Equipped", "This character is already holding an item. Use `!unequip` first."))
                return False # Do not consume/use the item

            # Equip the new item
            await db.execute("UPDATE player_characters SET equipped_item_id = ? WHERE id = ?", (item_data['id'], pc_data['id']))
            await ctx.send(embed=create_success_embed("Item Equipped!", f"**{item_data['name']}** was equipped to **{character_base['name']}**!"))
            return True # Consume the item from inventory to equip it

        elif effect == 'instant_level':
            # This is a consumable level-up candy.
            await db.execute("UPDATE player_characters SET level = level + ?, xp = 0 WHERE id = ?", (item_data.get('value', 1), pc_data['id']))
            await ctx.send(embed=create_success_embed("Leveled Up!", f"Used **{item_data['name']}** on **{character_base['name']}**. It grew to level {pc_data['level'] + 1}!"))
            return True # Consume the item
            
        else:
            await ctx.send(embed=create_error_embed("Cannot Use Item", "This item is either not consumable or cannot be used in this way."))
            return False

    @commands.command(name='use')
    async def use_item(self, ctx, inventory_id: int, character_collection_id: int):
        """
        Use an item on a character. 
        If the item is a stat booster, it is equipped.
        If it's a consumable, it is used.
        """
        user_id = ctx.author.id
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT item_id FROM player_inventory WHERE id = ? AND user_id = ? AND quantity > 0", (inventory_id, user_id))
            inv_item = await cursor.fetchone()

            if not inv_item:
                return await ctx.send(embed=create_error_embed("Item Not Found", f"You don't have an item with inventory ID `{inventory_id}`."))

            item_id = inv_item['item_id']
            item_data = self.items_by_id.get(item_id)

            if not item_data:
                return await ctx.send(embed=create_error_embed("Unknown Item", "This item's data could not be found. It might be an old item."))

            cursor = await db.execute("SELECT * FROM player_characters WHERE player_character_number = ? AND user_id = ?", (character_collection_id, user_id))
            pc_data = await cursor.fetchone()

            if not pc_data:
                return await ctx.send(embed=create_error_embed("Character Not Found", f"You don't own a character with collection number `{character_collection_id}`."))

            character_base = get_character_by_id(pc_data['character_id'], self.characters)
            
            should_consume = await self.apply_item_effect(db, ctx, item_data, pc_data, character_base)

            if should_consume:
                await self.consume_item(db, inventory_id)
            
            await db.commit()

    @commands.command(name='unequip')
    async def unequip_item(self, ctx, character_collection_id: int):
        """Unequip an item from a character by its collection ID."""
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT * FROM player_characters WHERE player_character_number = ? AND user_id = ?", (character_collection_id, ctx.author.id))
            char_data = await cursor.fetchone()

            if not char_data:
                return await ctx.send(embed=create_error_embed("Character Not Found", f"You don't own a character with collection number `{character_collection_id}`."))
            
            # Safely get the equipped_item_id to prevent crashes with old data
            equipped_item_id = char_data['equipped_item_id'] if 'equipped_item_id' in char_data.keys() else None
            
            if not equipped_item_id:
                return await ctx.send(embed=create_error_embed("No Item Equipped", "This character has no item to unequip."))
            
            # Unequip the item
            await db.execute("UPDATE player_characters SET equipped_item_id = NULL WHERE id = ?", (char_data['id'],))
            
            # Return the item to the player's inventory
            cursor = await db.execute("SELECT id FROM player_inventory WHERE user_id = ? AND item_id = ?", (ctx.author.id, equipped_item_id))
            existing_inv = await cursor.fetchone()
            if existing_inv:
                await db.execute("UPDATE player_inventory SET quantity = quantity + 1 WHERE id = ?", (existing_inv[0],))
            else:
                await db.execute("INSERT INTO player_inventory (user_id, item_id, quantity) VALUES (?, ?, 1)", (ctx.author.id, equipped_item_id))
            
            await db.commit()

            item = self.items_by_id.get(equipped_item_id)
            character = get_character_by_id(char_data['character_id'], self.characters)
            
            # Handle cases where the item no longer exists in items.json
            item_name = item['name'] if item else "an old item"

            await ctx.send(embed=create_success_embed("Item Unequipped!", f"**{item_name}** was removed from **{character['name']}** and returned to your inventory."))

    async def consume_item(self, db, inventory_id: int):
        """Helper function to reduce an item's quantity by 1."""
        await db.execute("UPDATE player_inventory SET quantity = quantity - 1 WHERE id = ?", (inventory_id,))
        await db.execute("DELETE FROM player_inventory WHERE id = ? AND quantity <= 0", (inventory_id,))

async def setup(bot):
    from data import ITEMS, CHARACTERS
    await bot.add_cog(EquipmentCog(bot, ITEMS, CHARACTERS))

