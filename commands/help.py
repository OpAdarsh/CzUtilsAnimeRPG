import discord
from discord.ext import commands
import os
from utils.embeds import create_help_embed

class HelpView(discord.ui.View):
    """An interactive, paginated view for the help command using Next/Previous buttons."""
    def __init__(self, is_admin=False):
        super().__init__(timeout=180.0)
        self.is_admin = is_admin
        self.pages = self.get_pages()
        self.current_page_index = 0
        self.update_buttons()

    def get_pages(self):
        """Returns an ordered list of page creation methods."""
        page_methods = [
            self.create_basics_embed,
            self.create_collection_embed,
            self.create_team_moves_embed,
            self.create_rank_embed,
            self.create_item_shop_embed,
            self.create_premium_store_embed,
            self.create_market_embed,
            self.create_trade_embed,
            self.create_battle_embed
        ]
        if self.is_admin:
            page_methods.append(self.create_admin_embed)
        return page_methods

    def update_buttons(self):
        """Enables or disables navigation buttons based on the current page."""
        self.children[0].disabled = self.current_page_index == 0
        self.children[1].disabled = self.current_page_index == len(self.pages) - 1

    async def show_page(self, interaction: discord.Interaction):
        """Creates and displays the embed for the current page."""
        embed = self.pages[self.current_page_index]()
        self.update_buttons()
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="◀ Previous", style=discord.ButtonStyle.secondary)
    async def previous_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.current_page_index > 0:
            self.current_page_index -= 1
            await self.show_page(interaction)

    @discord.ui.button(label="Next ▶", style=discord.ButtonStyle.secondary)
    async def next_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.current_page_index < len(self.pages) - 1:
            self.current_page_index += 1
            await self.show_page(interaction)

    # --- Embed Creation Methods ---
    def create_basics_embed(self):
        embed = discord.Embed(title="Getting Started", color=0x3498db)
        embed.add_field(name="`!pull`", value="Pull a new random character.", inline=False)
        embed.add_field(name="`!daily`", value="Claim your daily coins and diamonds.", inline=False)
        embed.add_field(name="`!profile [@user]`", value="View your (or another player's) simplified profile.", inline=False)
        embed.add_field(name="`!balance`", value="Check your coin and diamond balances.", inline=False)
        embed.add_field(name="`!vote`", value="Claim rewards for voting on top.gg. Maintain a streak for better rewards! Rewards and a reminder option are sent to your DMs.", inline=False)
        return embed

    def create_collection_embed(self):
        embed = discord.Embed(title="My Collection", color=0x5865f2)
        embed.add_field(name="`!col`", value="View your personal character collection.", inline=False)
        embed.add_field(name="`!select <id>`", value="Sets a character as your active one for chat XP and some commands.", inline=False)
        embed.add_field(name="`!info [id/'latest'/0]`", value="View details for your active, a specific, or your latest character.", inline=False)
        embed.add_field(name="`!list` / `!charinfo [id/name]`", value="View the index of all characters, or look up a specific one by ID or name.", inline=False)
        embed.add_field(name="`!setorder <type>`", value="Set the default sort order for your collection (`number`, `iv`, `level`, `rarity`, `id`).", inline=False)
        embed.add_field(name="`!rearrange`", value="Clean up your character numbering after selling or releasing.", inline=False)
        embed.add_field(name="`!release <id>` or `!release [filters]`", value="Release characters for coins. Example: `!r --iv < 50`.", inline=False)
        return embed

    def create_team_moves_embed(self):
        embed = discord.Embed(title="Team & Moves", color=0xe91e63)
        embed.add_field(name="`!team`", value="View your 3-character battle team.", inline=False)
        embed.add_field(name="`!team add <slot> <id>`", value="Add a character to your team.", inline=False)
        embed.add_field(name="`!team remove <id>`", value="Remove a character from your team.", inline=False)
        embed.add_field(name="`!team swap <slot1> <slot2>`", value="Swap two characters on your team.", inline=False)
        embed.add_field(name="`!moves`", value="Shows moves for your selected character.", inline=False)
        embed.add_field(name="`!learn <move_id> [slot]`", value="Learn a new move or replace an existing one for your selected character.", inline=False)
        embed.add_field(name="`!moveinfo <move_name>`", value="Shows detailed info about a specific move.", inline=False)
        return embed

    def create_rank_embed(self):
        embed = discord.Embed(title="Rank & Leaderboard", color=0xf1c40f)
        embed.add_field(name="`!rank`", value="Check your rank and progress.", inline=False)
        embed.add_field(name="`!leaderboard` / `!lb`", value="View the top-ranked players.", inline=False)
        return embed

    def create_item_shop_embed(self):
        embed = discord.Embed(title="Item Shop & Inventory", color=0xf39c12)
        embed.add_field(name="`!shop`", value="Browse items (tickets, XP boosters) that cost coins.", inline=False)
        embed.add_field(name="`!buy <item_id> [qty]`", value="Purchase an item from the coin shop.", inline=False)
        embed.add_field(name="`!inv`", value="View your personal inventory and diamond balance.", inline=False)
        embed.add_field(name="`!use <inv_id> <char_id>`", value="Use a consumable item on a character or equip a stat-booster.", inline=False)
        embed.add_field(name="`!unequip <char_id>`", value="Unequip an item from a character.", inline=False)
        return embed
    
    def create_premium_store_embed(self):
        embed = discord.Embed(title="Premium Character Store", color=0x1abc9c)
        embed.add_field(name="`!store`", value="View the exclusive, high-IV characters available for purchase with diamonds.", inline=False)
        embed.add_field(name="`!store view <listing_id>`", value="View the detailed stats of a character in the store.", inline=False)
        embed.add_field(name="`!store buy <listing_id>`", value="Purchase a character from the store using diamonds.", inline=False)
        embed.set_footer(text="The store refreshes twice daily!")
        return embed
        
    def create_market_embed(self):
        embed = discord.Embed(title="Player Market", color=0x2ecc71)
        embed.add_field(name="`!market [page]`", value="Browse character listings sold by other players for coins.", inline=False)
        embed.add_field(name="`!market add <id> <price>`", value="List one of your characters for sale.", inline=False)
        embed.add_field(name="`!market remove <listing_id>`", value="Remove one of your listings.", inline=False)
        embed.add_field(name="`!market buy <listing_id>`", value="Buy a character from the market.", inline=False)
        embed.add_field(name="`!market search <name>`", value="Search for specific characters on the market.", inline=False)
        return embed

    def create_trade_embed(self):
        embed = discord.Embed(title="Direct Trading", color=0x3498db)
        embed.add_field(name="`!give <@user> <char_id>`", value="Securely give one of your characters directly to another player.", inline=False)
        embed.set_footer(text="There is a 24-hour cooldown after each successful trade.")
        return embed

    def create_battle_embed(self):
        embed = discord.Embed(title="Battle System", color=0x9b59b6)
        embed.add_field(name="`!battlecz`", value="Battle a challenging AI opponent to earn Rank Points and rewards.", inline=False)
        embed.add_field(name="`!battle @user`", value="Challenge another player to a casual, unranked PvP match.", inline=False)
        return embed

    def create_admin_embed(self):
        embed = discord.Embed(title="Admin Commands", color=0x7f8c8d)
        embed.add_field(name="`!addbal <@user> <amount>`", value="Add coins to a user's balance.", inline=False)
        embed.add_field(name="`!addgems <@user> <amount>`", value="Add diamonds to a user's balance.", inline=False)
        embed.add_field(name="`!addchar <@user> <char_id> <iv_%> [lvl]`", value="Give a character to a user with a specific IV.", inline=False)
        embed.add_field(name="`!giveitem <@user> <item_id> [qty]`", value="Give an item to a user.", inline=False)
        embed.add_field(name="`!pulltime <minutes>`", value="Set the global pull cooldown.", inline=False)
        embed.add_field(name="`!refreshchar <id/'all'>`", value="Signal to players that character/move data is updated.", inline=False)
        embed.add_field(name="`!rpd <@user>`", value="**DANGER:** Deletes all of a player's data.", inline=False)
        embed.add_field(name="`!tpd <@source> <@destination>`", value="**DANGER:** Transfers all data from one user to another.", inline=False)
        embed.add_field(name="`!config`", value="View the current bot configuration.", inline=False)
        return embed

class HelpCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.command(name='help', aliases=['h', 'commands'])
    async def help_command(self, ctx):
        """Shows the interactive help menu."""
        admin_id = os.getenv('ADMIN_ID')
        is_admin = admin_id and str(ctx.author.id) == admin_id
        
        main_embed = create_help_embed()
        view = HelpView(is_admin=is_admin)
        await ctx.send(embed=main_embed, view=view)

async def setup(bot):
    await bot.add_cog(HelpCog(bot))
