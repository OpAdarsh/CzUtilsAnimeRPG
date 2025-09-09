import discord
from discord.ext import commands
import random
import aiosqlite
from db_manager import DATABASE_PATH, get_player, can_pull, set_pull_cooldown
from utils.embeds import create_pull_embed, create_error_embed
from utils.helpers import format_time, generate_ivs_weighted
# Import all necessary constants, including the new IV_TIERS list
from utils.constants import PULL_RATES, PULL_COIN_REWARDS, IV_TIERS

class PullCog(commands.Cog):
    def __init__(self, bot, characters_data):
        self.bot = bot
        self.characters = characters_data
        self.validate_character_data()

    def validate_character_data(self):
        """Checks for duplicate character IDs in the loaded data on startup."""
        ids = set()
        duplicates = []
        for name, data in self.characters.items():
            char_id = data.get('id')
            if char_id in ids:
                duplicates.append(f"ID {char_id} (used by {name})")
            ids.add(char_id)
        if duplicates:
            print(f"ERROR: Duplicate character IDs found in characters.json: {', '.join(duplicates)}")

    @commands.command(name='pull', aliases=['gacha', 'p'])
    @commands.cooldown(1, 1, commands.BucketType.user)
    async def pull_character(self, ctx):
        """
        Pulls a new random character.
        This single command handles both free pulls and ticket pulls automatically.
        """
        user_id = ctx.author.id
        player = await get_player(user_id, ctx.author.name)

        if not self.characters:
            return await ctx.send(embed=create_error_embed("Configuration Error", "Character data is missing or failed to load."))

        # This command first checks if a free pull is available (i.e., not on cooldown).
        can_pull_now, remaining_time = await can_pull(user_id)

        if can_pull_now:
            # If not on cooldown, perform a standard free pull.
            character, rarity, coins, level, iv_p, iv_i = await self.perform_pull(player)
            await set_pull_cooldown(user_id)
            embed = create_pull_embed(character, rarity, coins, level, iv_p, iv_i)
            embed.set_footer(text="🆓 Free Pull • Cooldown applied")
            return await ctx.send(embed=embed)

        # If the player is on cooldown, the command automatically checks for a pull ticket.
        async with aiosqlite.connect(DATABASE_PATH) as db:
            cursor = await db.execute("SELECT id FROM player_inventory WHERE user_id = ? AND item_id = 31 AND quantity > 0", (user_id,))
            ticket = await cursor.fetchone()
            
            if ticket:
                # If a ticket exists, it's consumed to bypass the cooldown.
                await db.execute("UPDATE player_inventory SET quantity = quantity - 1 WHERE id = ?", (ticket[0],))
                await db.execute("DELETE FROM player_inventory WHERE id = ? AND quantity <= 0", (ticket[0],))
                await db.commit()
                
                # The pull is performed without applying a new cooldown.
                character, rarity, coins, level, iv_p, iv_i = await self.perform_pull(player)
                embed = create_pull_embed(character, rarity, coins, level, iv_p, iv_i)
                embed.set_footer(text="🎫 Used Pull Ticket to bypass cooldown")
                return await ctx.send(embed=embed)
            
            # If on cooldown and no ticket is found, then show the error message.
            else:
                return await ctx.send(embed=create_error_embed(
                    "Pull Cooldown Active",
                    f"You can pull again in **{format_time(remaining_time)}**.\n"
                    "Use a `Ticket` from the `!shop` to bypass this!"
                ))

    async def perform_pull(self, player):
        """
        Handles the core logic of pulling a character, generating its stats,
        and saving it to the database in a single efficient transaction.
        """
        user_id = player['user_id']
        
        # Determine rarity based on weighted chances
        rand = random.random() * 100
        selected_rarity = "Common" # Default fallback
        cumulative = 0
        for rarity, rate in PULL_RATES.items():
            cumulative += rate
            if rand <= cumulative:
                selected_rarity = rarity
                break
        
        # Select a random character from the chosen rarity tier
        rarity_characters = [char for char in self.characters.values() if char.get('Rarity') == selected_rarity]
        if not rarity_characters: # Fallback if no characters exist for a rarity
            rarity_characters = list(self.characters.values())

        character_base = random.choice(rarity_characters).copy()
        
        # Ensure the character's name is included in the data
        for name, data in self.characters.items():
            if data['id'] == character_base['id']:
                character_base['name'] = name
                break
        
        # Generate random level and IVs using the weighted method
        level = random.randint(1, 30)
        individual_ivs, iv_percentage = generate_ivs_weighted()
        
        new_char_number = player['character_count'] + 1
        coins_earned = PULL_COIN_REWARDS.get(selected_rarity, 0)

        # **OPTIMIZED:** Perform all database operations in one transaction
        async with aiosqlite.connect(DATABASE_PATH) as db:
            # Insert the new character into the player's collection
            await db.execute(
                """INSERT INTO player_characters 
                   (user_id, character_id, level, iv_percentage, hp_iv, attack_iv, defense_iv, sp_attack_iv, sp_defense_iv, speed_iv, player_character_number) 
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (user_id, character_base['id'], level, iv_percentage, 
                 individual_ivs['hp_iv'], individual_ivs['attack_iv'], individual_ivs['defense_iv'], 
                 individual_ivs['sp_attack_iv'], individual_ivs['sp_defense_iv'], individual_ivs['speed_iv'],
                 new_char_number)
            )
            # Update the player's total character count and add any coins earned
            await db.execute("UPDATE players SET character_count = ?, balance = balance + ? WHERE user_id = ?", 
                             (new_char_number, coins_earned, user_id))
            await db.commit()
        
        return character_base, selected_rarity, coins_earned, level, iv_percentage, individual_ivs

    def generate_weighted_ivs(self):
        """Deprecated: use utils.helpers.generate_ivs_weighted instead."""
        from utils.helpers import generate_ivs_weighted as _gen
        ivs, _ = _gen()
        return ivs


    @pull_character.error
    async def pull_error(self, ctx, error):
        # Silently handle the cooldown error to prevent chat spam
        if isinstance(error, commands.CommandOnCooldown):
            pass
        else:
            # Log other potential errors
            print(f"An error occurred in the pull command: {error}")


async def setup(bot):
    """Required function to load the cog."""
    from data import CHARACTERS
    await bot.add_cog(PullCog(bot, CHARACTERS))

