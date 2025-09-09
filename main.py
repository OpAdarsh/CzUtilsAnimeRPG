import discord
from discord.ext import commands, tasks
import asyncio
import os
import sys
from dotenv import load_dotenv
from typing import Optional

# --- Step 1: Load Environment Variables & System Path ---
# This ensures that environment variables and local modules are found correctly.
load_dotenv()
# Add the project's root directory to the Python path to help find local modules.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# --- Step 2: Import Bot Components AFTER loading .env ---
from db_manager import (
    init_databases, grant_chat_xp, clear_and_regenerate_premium_shop,
    get_player, can_pull, set_pull_cooldown, DATABASE_PATH,
    get_premium_shop_listings, purchase_premium_character, purchase_premium_item
)
import aiosqlite
from utils.embeds import create_pull_embed, create_error_embed, create_success_embed, create_character_info_embed
from utils.helpers import format_time, get_character_by_id, calculate_xp_needed
from data import CHARACTERS, ITEMS, ABILITIES, ATTACKS, RANKS

# --- Bot Setup ---
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(
    command_prefix=commands.when_mentioned_or("!"),
    intents=intents,
    help_command=None,
    case_insensitive=True
)

# --- Background Task ---
@tasks.loop(hours=12)
async def refresh_premium_shop_task():
    """A background task that clears and regenerates the premium shop stock."""
    try:
        print("Performing scheduled premium shop refresh...")
        await clear_and_regenerate_premium_shop(CHARACTERS, ITEMS)
    except Exception as e:
        print(f"❌ An error occurred during the scheduled shop refresh: {e}")

# --- Bot Asynchronous Setup Hook ---
async def setup_hook():
    """
    This is the recommended async function for all setup before the bot connects.
    It's the safest place to load cogs and run async initialization.
    """
    print("--- Bot Setup Hook Initialized ---")
    print("🔄 Initializing databases...")
    await init_databases()

    print("🔄 Performing initial premium shop refresh...")
    try:
        await clear_and_regenerate_premium_shop(CHARACTERS, ITEMS)
    except Exception as e:
        print(f"❌ Failed to perform initial premium shop refresh: {e}")

    # Define the list of cogs to load dynamically
    cogs_to_load = [
        'commands.pull', 'commands.admin', 'commands.market', 'commands.shop',
        'commands.character', 'commands.player', 'commands.help', 'commands.equipment',
        'commands.team', 'commands.battle', 'commands.battlecz', 'commands.trade',
        'commands.premium_shop', 'commands.giveaway', 'commands.cz', 'views.rank',
        'commands.tournament', 'commands.vote' # <-- ADDED TOURNAMENT COG
    ]
    print("🔄 Loading cogs...")
    for extension in cogs_to_load:
        try:
            await bot.load_extension(extension)
            print(f"  > Loaded {extension}")
        except Exception as e:
            print(f"  > FAILED to load {extension}: [{type(e).__name__}: {e}]")
    print("✅ All cogs loaded.")

    # Get the GiveawayCog and run its async setup safely
    giveaway_cog = bot.get_cog('GiveawayCog')
    if giveaway_cog:
        print("🔄 Resuming active giveaways...")
        await giveaway_cog._resume_giveaways_on_startup()
        print("✅ Giveaway resumption task complete.")

    # Sync slash commands with Discord
    try:
        synced = await bot.tree.sync()
        print(f"✅ Synced {len(synced)} slash command(s)")
    except Exception as e:
        print(f"❌ Failed to sync slash commands: {e}")
    print("--- Setup Hook Complete ---")

# **FIX:** Assign the setup_hook function to the bot instance directly.
bot.setup_hook = setup_hook

# --- Standard Bot Events ---
@bot.event
async def on_ready():
    """Event triggered when the bot is fully connected and ready."""
    print("-" * 30)
    print(f"✅ Bot is online and connected as: {bot.user} (ID: {bot.user.id})")
    print("-" * 30)
    await bot.change_presence(activity=discord.Game(name="!help for commands"))

    if not refresh_premium_shop_task.is_running():
        refresh_premium_shop_task.start()
        print("✅ Scheduled shop refresh task started.")

@bot.event
async def on_message(message):
    """Event triggered for every message sent in a server."""
    if message.author.bot:
        return
    try:
        await grant_chat_xp(bot, message.author, CHARACTERS)
    except Exception as e:
        print(f"Error in grant_chat_xp: {e}")

    await bot.process_commands(message)

@bot.event
async def on_command_error(ctx, error):
    """Global error handler for commands."""
    if isinstance(error, commands.CommandOnCooldown):
        await ctx.send(embed=discord.Embed(title="⏳ Cooldown", description=f"This command is on cooldown. Try again in **{error.retry_after:.2f}s**.", color=0xffb86c))
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(embed=discord.Embed(title="❌ Missing Argument", description=f"Please provide the required argument: `{error.param.name}`", color=0xff6b6b))
    elif isinstance(error, commands.CommandNotFound):
        pass  # Silently ignore unrecognized commands
    else:
        # Generic error message for users
        await ctx.send(embed=discord.Embed(title="An unexpected error occurred",
                                           description="We've been notified and will look into it.",
                                           color=0xff5555))
        # Detailed error logging for the developer
        print(f"Unhandled error in command '{ctx.command}': {error}")

# --- Simple Slash Command ---
@bot.tree.command(name="ping", description="Check the bot's latency")
async def ping(interaction: discord.Interaction):
    """Simple ping command to check bot latency."""
    latency_ms = round(bot.latency * 1000)

    embed = discord.Embed(
        title="🏓 Pong!",
        description=f"Bot latency: **{latency_ms}ms**",
        color=0x00ff00 if latency_ms < 100 else 0xffff00 if latency_ms < 300 else 0xff0000
    )
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="pull", description="Pull a new random character.")
async def slash_pull(interaction: discord.Interaction):
    """Slash version of !pull: handles cooldown/ticket and uses the PullCog's perform_pull."""
    await interaction.response.defer()
    user = interaction.user
    try:
        player = await get_player(user.id, user.name)
        can_pull_now, remaining_time = await can_pull(user.id)
        pull_cog = bot.get_cog('PullCog')
        if pull_cog is None:
            await interaction.followup.send(embed=create_error_embed("Unavailable", "Pull system is not loaded."))
            return

        if can_pull_now:
            character, rarity, coins, level, iv_p, iv_i = await pull_cog.perform_pull(player)
            await set_pull_cooldown(user.id)
            embed = create_pull_embed(character, rarity, coins, level, iv_p, iv_i)
            embed.set_footer(text="🆓 Free Pull • Cooldown applied")
            await interaction.followup.send(embed=embed)
            return

        # Check for pull ticket (item_id = 31)
        async with aiosqlite.connect(DATABASE_PATH) as db:
            cursor = await db.execute(
                "SELECT id FROM player_inventory WHERE user_id = ? AND item_id = 31 AND quantity > 0",
                (user.id,)
            )
            ticket = await cursor.fetchone()
            if ticket:
                await db.execute("UPDATE player_inventory SET quantity = quantity - 1 WHERE id = ?", (ticket[0],))
                await db.execute("DELETE FROM player_inventory WHERE id = ? AND quantity <= 0", (ticket[0],))
                await db.commit()
                character, rarity, coins, level, iv_p, iv_i = await pull_cog.perform_pull(player)
                embed = create_pull_embed(character, rarity, coins, level, iv_p, iv_i)
                embed.set_footer(text="🎫 Used Pull Ticket to bypass cooldown")
                await interaction.followup.send(embed=embed)
                return
        await interaction.followup.send(embed=create_error_embed(
            "Pull Cooldown Active",
            f"You can pull again in **{format_time(remaining_time)}**.\nUse a `Ticket` from the `!shop` to bypass this!"
        ))
    except Exception as e:
        await interaction.followup.send(embed=create_error_embed("Error", f"An error occurred: {e}"))


@bot.tree.command(name="col", description="View the first page of your collection")
async def slash_col(interaction: discord.Interaction):
    await interaction.response.defer()
    items_per_page = 10
    user_id = interaction.user.id
    try:
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            rows = await (await db.execute(
                "SELECT * FROM player_characters WHERE user_id = ? ORDER BY player_character_number ASC LIMIT ?",
                (user_id, items_per_page)
            )).fetchall()
            total_count = (await (await db.execute(
                "SELECT COUNT(*) FROM player_characters WHERE user_id = ?",
                (user_id,)
            )).fetchone())[0]
        if not rows:
            await interaction.followup.send(embed=create_error_embed("No Characters", "You have no characters to display."))
            return
        embed = discord.Embed(title=f"{interaction.user.display_name}'s Collection • Page 1", color=0x9b59b6)
        lines = []
        for c in rows:
            base = get_character_by_id(c['character_id'], CHARACTERS)
            name = base.get('name', 'Unknown') if base else 'Unknown'
            equipped_indicator = " 🛡️" if 'equipped_item_id' in c.keys() and c['equipped_item_id'] else ""
            lines.append(f"#{c['player_character_number'] or c['id']} • Lv.{c['level']} • {name} • {c['iv_percentage']:.1f}% IV{equipped_indicator}")
        embed.description = "\n".join(lines)
        total_pages = max(1, (total_count + items_per_page - 1) // items_per_page)
        embed.set_footer(text=f"Page 1/{total_pages} • Total: {total_count}")
        await interaction.followup.send(embed=embed)
    except Exception as e:
        await interaction.followup.send(embed=create_error_embed("Error", f"An error occurred: {e}"))


@bot.tree.command(name="info", description="Show info for your active or a specific character")
async def slash_info(interaction: discord.Interaction, number: Optional[int] = None, latest: bool = False):
    await interaction.response.defer()
    user_id = interaction.user.id
    try:
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            char_db_data = None
            if number is None and not latest:
                player = await get_player(user_id, interaction.user.name)
                target_pc_id = player['selected_character']
                if not target_pc_id:
                    await interaction.followup.send(embed=create_error_embed("No Character Selected", "Use `!select <number>` to set an active character, or pass a number here."))
                    return
                char_db_data = await (await db.execute("SELECT * FROM player_characters WHERE id = ? AND user_id = ?", (target_pc_id, user_id))).fetchone()
            elif latest:
                char_db_data = await (await db.execute("SELECT * FROM player_characters WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,))).fetchone()
            else:
                char_db_data = await (await db.execute("SELECT * FROM player_characters WHERE player_character_number = ? AND user_id = ?", (number, user_id))).fetchone()
        if not char_db_data:
            await interaction.followup.send(embed=create_error_embed("Character Not Found", "Could not find the specified character in your collection."))
            return
        character_base_data = get_character_by_id(char_db_data['character_id'], CHARACTERS)
        if not character_base_data:
            await interaction.followup.send(embed=create_error_embed("Data Mismatch", "Could not find base data for this character."))
            return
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
            ABILITIES,
            character_base_data.get('id')
        )
        await interaction.followup.send(embed=embed)
    except Exception as e:
        await interaction.followup.send(embed=create_error_embed("Error", f"An error occurred: {e}"))


@bot.tree.command(name="store", description="View the premium store listings")
async def slash_store(interaction: discord.Interaction):
    await interaction.response.defer()
    try:
        listings = await get_premium_shop_listings()
        if not listings:
            await interaction.followup.send(embed=create_error_embed("Store is Empty", "The premium store is currently empty. It refreshes every 12 hours!"))
            return
        embed = discord.Embed(
            title="💎 Premium Store",
            description="High-IV characters and rare items for sale! Refreshes every 12 hours.",
            color=0x00ffff
        )
        char_listings = [l for l in listings if l['listing_type'] == 'character']
        item_listings = [l for l in listings if l['listing_type'] == 'item']
        if char_listings:
            char_text = []
            for listing in char_listings:
                char_base = get_character_by_id(listing['character_id'], CHARACTERS)
                if char_base:
                    char_text.append(
                        f"**{char_base.get('name', 'Unknown')}** - Lvl {listing['level']} ({listing['iv_percentage']:.2f}% IV)\n"
                        f"> Price: **{listing['price']}** 💎 | ID: `{listing['listing_id']}`"
                    )
            if char_text:
                embed.add_field(name="Characters For Sale", value="\n".join(char_text), inline=False)
        if item_listings:
            item_text = []
            for listing in item_listings:
                item_text.append(
                    f"**{listing['item_name']}** ({listing['item_rarity']})\n> Price: **{listing['price']}** 💎 | ID: `{listing['listing_id']}`"
                )
            if item_text:
                embed.add_field(name="Items For Sale", value="\n".join(item_text), inline=False)
        embed.set_footer(text="Use /store_view <ID> to view a character or /store_buy <ID> to purchase.")
        await interaction.followup.send(embed=embed)
    except Exception as e:
        await interaction.followup.send(embed=create_error_embed("Error", f"An error occurred: {e}"))


@bot.tree.command(name="store_view", description="View details of a premium store character by ID")
async def slash_store_view(interaction: discord.Interaction, listing_id: str):
    await interaction.response.defer()
    try:
        listings = await get_premium_shop_listings()
        listing_id_upper = listing_id.upper()
        listing_data = next((l for l in listings if l['listing_id'] == listing_id_upper), None)
        if not listing_data:
            await interaction.followup.send(embed=create_error_embed("Not Found", f"No listing with ID `{listing_id}` found in the store."))
            return
        if listing_data['listing_type'] != 'character':
            await interaction.followup.send(embed=create_error_embed("Invalid Type", "You can only view detailed stats for characters."))
            return
        character_base = get_character_by_id(listing_data['character_id'], CHARACTERS)
        if not character_base:
            await interaction.followup.send(embed=create_error_embed("Data Error", "Could not find base data for this character."))
            return
        ivs = {key: listing_data[key] for key in listing_data.keys() if key.endswith('_iv')}
        xp_needed = calculate_xp_needed(listing_data['level'])
        embed = create_character_info_embed(
            character_base, listing_data['level'], 0, xp_needed,
            listing_data['iv_percentage'], ivs, None, ABILITIES
        )
        embed.title = f"[STORE] {embed.title}"
        embed.add_field(name="💎 Price", value=f"**{listing_data['price']}** Diamonds", inline=False)
        await interaction.followup.send(embed=embed)
    except Exception as e:
        await interaction.followup.send(embed=create_error_embed("Error", f"An error occurred: {e}"))


@bot.tree.command(name="store_buy", description="Buy a character or item from the premium store by ID")
async def slash_store_buy(interaction: discord.Interaction, listing_id: str):
    await interaction.response.defer()
    user_id = interaction.user.id
    try:
        listing_id_upper = listing_id.upper()
        listings = await get_premium_shop_listings()
        listing = next((l for l in listings if l['listing_id'] == listing_id_upper), None)
        if not listing:
            await interaction.followup.send(embed=create_error_embed("Not Found", f"No listing with ID `{listing_id}` found."))
            return
        if listing['listing_type'] == 'character':
            status, data = await purchase_premium_character(user_id, interaction.user.name, listing_id_upper)
            if status == "Success":
                char_base = get_character_by_id(data['character_id'], CHARACTERS)
                await interaction.followup.send(embed=create_success_embed(
                    "Purchase Successful!",
                    f"You bought **Lvl {data['level']} {char_base.get('name', 'Unknown')}** with **{data['iv_percentage']:.2f}% IV**!"
                ))
            else:
                await interaction.followup.send(embed=create_error_embed("Purchase Failed", status.split(': ', 1)[-1]))
        elif listing['listing_type'] == 'item':
            status, data = await purchase_premium_item(user_id, interaction.user.name, listing_id_upper)
            if status == "Success":
                await interaction.followup.send(embed=create_success_embed("Purchase Successful!", f"You bought **{data['item_name']}**!"))
            else:
                await interaction.followup.send(embed=create_error_embed("Purchase Failed", status.split(': ', 1)[-1]))
        else:
            await interaction.followup.send(embed=create_error_embed("Invalid Listing", "Unsupported listing type."))
    except Exception as e:
        await interaction.followup.send(embed=create_error_embed("Error", f"An error occurred: {e}"))


@bot.tree.command(name="battlecz", description="Start an AI battle (ranked)")
async def slash_battlecz(interaction: discord.Interaction):
    # Placeholder until the battle flow is fully adapted for slash interactions
    await interaction.response.send_message(embed=create_error_embed(
        "Battle via Slash Unavailable",
        "Start the ranked AI battle with the text command: `!battlecz`."
    ), ephemeral=True)

# --- Main Execution Block ---
async def main():
    """The main async function that starts the bot."""
    token = os.getenv('DISCORD_BOT_TOKEN')
    if not token:
        print("❌ CRITICAL: DISCORD_BOT_TOKEN not found in environment variables!")
        print("   Please ensure you have a .env file in the same directory as main.py")
        print("   and that it contains the line: DISCORD_BOT_TOKEN='your_bot_token_here'")
        sys.exit(1)

    try:
        print("🔄 Attempting to start the bot...")
        await bot.start(token)
    except discord.LoginFailure:
        print("❌ CRITICAL: Invalid Discord bot token! The bot failed to log in.")
        sys.exit(1)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("🛑 Bot stopped by user.")