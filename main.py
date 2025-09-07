import discord
from discord.ext import commands, tasks
import asyncio
import os
import sys
from datetime import datetime, time
import pytz

# Import core bot components
from db_manager import init_databases, grant_chat_xp, clear_and_regenerate_premium_shop
from data import CHARACTERS, ITEMS, ABILITIES, ATTACKS, RANKS

# Import all command cogs
from commands.pull import PullCog
from commands.admin import AdminCog
from commands.market import MarketCog
from commands.shop import ShopCog
from commands.character import CharacterCog
from commands.player import PlayerCog
from commands.help import HelpCog
from commands.equipment import EquipmentCog
from commands.team import TeamCog
from commands.battle import BattleCog
from commands.battlecz import BattleCZCog
from commands.trade import TradeCog
from commands.premium_shop import PremiumShopCog
from commands.giveaway import GiveawayCog
from commands.cz import CzCog 
from views.rank import RankCog

# Environment variables
from dotenv import load_dotenv
load_dotenv()

# Bot setup
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(
    command_prefix=commands.when_mentioned_or("!!"),
    intents=intents,
    help_command=None,
    case_insensitive=True
)

# --- BACKGROUND TASK FOR PREMIUM SHOP ---

@tasks.loop(hours=12)
async def refresh_premium_shop_task():
    """A background task that clears and regenerates the premium shop stock."""
    print("Performing scheduled premium shop refresh...")
    await clear_and_regenerate_premium_shop(CHARACTERS)

# --- BOT EVENTS ---

@bot.event
async def on_ready():
    """Event triggered when the bot is connected and ready."""
    print(f'✅ {bot.user} has connected to Discord!')
    await bot.change_presence(activity=discord.Game(name="!help for commands"))
    
    if not refresh_premium_shop_task.is_running():
        print("Performing initial premium shop refresh on startup...")
        await clear_and_regenerate_premium_shop(CHARACTERS)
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
        pass
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(embed=discord.Embed(title="❌ Missing Argument", description=f"Please provide the required argument: `{error.param.name}`", color=0xff6b6b))
    elif isinstance(error, commands.CommandNotFound):
        pass
    else:
        print(f"Unhandled error in command '{ctx.command}': {error}")

# --- SETUP AND MAIN EXECUTION ---

async def setup_cogs(bot):
    """Loads all command and view cogs into the bot."""
    print("Loading cogs...")
    await bot.add_cog(PullCog(bot, CHARACTERS))
    await bot.add_cog(AdminCog(bot, CHARACTERS, ITEMS))
    await bot.add_cog(MarketCog(bot, CHARACTERS))
    await bot.add_cog(ShopCog(bot, ITEMS, CHARACTERS))
    await bot.add_cog(CharacterCog(bot, CHARACTERS, ABILITIES, ATTACKS))
    await bot.add_cog(PlayerCog(bot, RANKS, CHARACTERS, ITEMS))
    await bot.add_cog(HelpCog(bot))
    await bot.add_cog(EquipmentCog(bot, ITEMS, CHARACTERS))
    await bot.add_cog(TeamCog(bot, CHARACTERS, ATTACKS))
    await bot.add_cog(BattleCog(bot, CHARACTERS, ATTACKS, ABILITIES))
    await bot.add_cog(BattleCZCog(bot, CHARACTERS, ATTACKS, RANKS, ABILITIES))
    await bot.add_cog(RankCog(bot, RANKS))
    await bot.add_cog(TradeCog(bot, CHARACTERS))
    # This is the correct line for your main.py
    await bot.add_cog(PremiumShopCog(bot, CHARACTERS, ABILITIES, ITEMS))
    await bot.add_cog(GiveawayCog(bot, CHARACTERS, ITEMS))
    # --- FIX: Pass all required data to the CzCog, including ABILITIES ---
    await bot.add_cog(CzCog(bot, CHARACTERS, ATTACKS, ITEMS, ABILITIES))
    print("✅ All cogs loaded successfully.")

async def main():
    """Main function to initialize and run the bot."""
    try:
        print("🔄 Initializing databases...")
        await init_databases()

        print("🔄 Setting up cogs...")
        await setup_cogs(bot)

        token = os.getenv('DISCORD_BOT_TOKEN')
        if not token:
            print("❌ DISCORD_BOT_TOKEN not found in environment variables!")
            sys.exit(1)

        print("🔄 Starting Discord bot...")
        await bot.start(token)

    except discord.LoginFailure:
        print("❌ Invalid Discord bot token! Please check your environment variables.")
        sys.exit(1)
    except Exception as e:
        print(f"❌ Error starting bot: {e}")
        sys.exit(1)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("🛑 Bot stopped by user.")

