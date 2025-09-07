import discord
from discord.ext import commands
import aiosqlite
from db_manager import DATABASE_PATH, can_trade, perform_trade, get_player
from utils.embeds import create_error_embed, create_success_embed
from utils.helpers import get_character_by_id, format_time

class TradeConfirmationView(discord.ui.View):
    """A view with buttons for accepting or declining a trade offer."""
    def __init__(self, challenger, opponent):
        super().__init__(timeout=60.0)
        self.challenger = challenger
        self.opponent = opponent
        self.accepted = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        # Ensure only the opponent can interact
        if interaction.user.id != self.opponent.id:
            await interaction.response.send_message("This trade offer is not for you.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Accept Trade", style=discord.ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.accepted = True
        await interaction.response.defer()
        self.stop()

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.danger)
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.accepted = False
        await interaction.response.defer()
        self.stop()

class TradeCog(commands.Cog):
    def __init__(self, bot, characters_data):
        self.bot = bot
        self.characters = characters_data
        self.active_trades = set()

    @commands.command(name='give')
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def trade_character(self, ctx, receiver: discord.Member, character_number: int):
        """Offer to trade a character to another player by their collection number."""
        sender = ctx.author

        if sender.id == receiver.id:
            return await ctx.send(embed=create_error_embed("Invalid Trade", "You cannot trade with yourself."))
        if receiver.bot:
            return await ctx.send(embed=create_error_embed("Invalid Trade", "You cannot trade with a bot."))
        if sender.id in self.active_trades or receiver.id in self.active_trades:
            return await ctx.send(embed=create_error_embed("Active Trade", "One of you is already in an active trade offer."))

        can_trade_now, remaining_time = await can_trade(sender.id)
        if not can_trade_now:
            return await ctx.send(embed=create_error_embed("Trade Cooldown", f"You can trade again in **{format_time(remaining_time)}**."))
        
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT id, character_id, level FROM player_characters WHERE user_id = ? AND player_character_number = ?", (sender.id, character_number))
            char_to_trade = await cursor.fetchone()

            if not char_to_trade:
                return await ctx.send(embed=create_error_embed("Character Not Found", f"You don't own a character with number `{character_number}` in your collection."))
            
            cursor = await db.execute("SELECT 1 FROM player_teams WHERE user_id = ? AND character_id = ?", (sender.id, char_to_trade['id']))
            if await cursor.fetchone():
                return await ctx.send(embed=create_error_embed("Character in Battle Team", "You cannot trade a character that is currently in your battle team."))

        character_base = get_character_by_id(char_to_trade['character_id'], self.characters)
        pc_id = char_to_trade['id']

        self.active_trades.add(sender.id)
        self.active_trades.add(receiver.id)

        try:
            view = TradeConfirmationView(sender, receiver)
            trade_offer_embed = discord.Embed(
                title="🤝 Trade Offer",
                description=f"{receiver.mention}, {sender.mention} wants to give you their **Level {char_to_trade['level']} {character_base['name']}**.\n\nDo you accept this trade?",
                color=0x3498db
            )
            
            # --- FIX: Added a validation check for the URL ---
            image_url = character_base.get('image_url')
            if image_url and isinstance(image_url, str) and image_url.startswith('http'):
                trade_offer_embed.set_thumbnail(url=image_url)
            
            msg = await ctx.send(embed=trade_offer_embed, view=view)
            await view.wait()

            if view.accepted is True:
                await get_player(receiver.id, receiver.name)
                await perform_trade(sender.id, receiver.id, pc_id)
                await msg.edit(embed=create_success_embed("Trade Successful!", f"**{sender.display_name}** has successfully traded **{character_base['name']}** to **{receiver.display_name}**!"), view=None)
                await ctx.send(f"{sender.mention}, you should use `!rearrange` to update your collection numbers.", delete_after=10)
            
            elif view.accepted is False:
                await msg.edit(embed=create_error_embed("Trade Declined", f"{receiver.display_name} has declined the trade."), view=None)
            
            else: # Timeout
                await msg.edit(embed=create_error_embed("Trade Timed Out", "The trade offer has expired."), view=None)

        finally:
            self.active_trades.discard(sender.id)
            self.active_trades.discard(receiver.id)

async def setup(bot):
    from data import CHARACTERS
    await bot.add_cog(TradeCog(bot, CHARACTERS))

