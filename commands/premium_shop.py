import discord
from discord.ext import commands
from db_manager import (
    get_premium_shop_listings,
    purchase_premium_character,
    purchase_premium_item 
)
from utils.embeds import create_error_embed, create_success_embed, create_character_info_embed
from utils.helpers import get_character_by_id, calculate_xp_needed

class PremiumShopCog(commands.Cog, name="Premium Shop"):
    def __init__(self, bot, characters_data, abilities_data, items_data):
        self.bot = bot
        self.characters = characters_data
        self.abilities = abilities_data
        self.items = items_data

    @commands.group(name='store', aliases=['premiumshop'], invoke_without_command=True)
    async def store(self, ctx):
        """View the exclusive characters and items available in the Premium Store."""
        listings = await get_premium_shop_listings()

        if not listings:
            embed = create_error_embed("Store is Empty", "The premium store is currently empty. It refreshes every 12 hours!")
            return await ctx.send(embed=embed)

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
                char_base = get_character_by_id(listing['character_id'], self.characters)
                if char_base:
                    char_text.append(
                        f"**{char_base.get('name', 'Unknown')}** - Lvl {listing['level']} ({listing['iv_percentage']:.2f}% IV)\n"
                        f"> Price: **{listing['price']}** 💎 | ID: `{listing['listing_id']}`"
                    )
            embed.add_field(name="Characters For Sale", value="\n".join(char_text), inline=False)
        
        if item_listings:
            item_text = []
            for listing in item_listings:
                item_text.append(
                    f"**{listing['item_name']}** ({listing['item_rarity']})\n"
                    f"> Price: **{listing['price']}** 💎 | ID: `{listing['listing_id']}`"
                )
            embed.add_field(name="Items For Sale", value="\n".join(item_text), inline=False)
        
        embed.set_footer(text="Use !store buy <ID> to purchase or !store view <ID> for character stats.")
        await ctx.send(embed=embed)

    @store.command(name='view')
    async def store_view(self, ctx, listing_id: str):
        """View the detailed stats of a character in the premium store."""
        listings = await get_premium_shop_listings()
        listing_id_upper = listing_id.upper()
        listing_data = next((l for l in listings if l['listing_id'] == listing_id_upper), None)

        if not listing_data:
            return await ctx.send(embed=create_error_embed("Not Found", f"No listing with ID `{listing_id}` found in the store."))
        
        if listing_data['listing_type'] != 'character':
            return await ctx.send(embed=create_error_embed("Invalid Type", "You can only view detailed stats for characters."))

        character_base = get_character_by_id(listing_data['character_id'], self.characters)
        if not character_base:
            return await ctx.send(embed=create_error_embed("Data Error", "Could not find base data for this character."))
        
        ivs = {key: listing_data[key] for key in listing_data.keys() if key.endswith('_iv')}
        xp_needed = calculate_xp_needed(listing_data['level'])

        embed = create_character_info_embed(
            character_base, listing_data['level'], 0, xp_needed,
            listing_data['iv_percentage'], ivs, None, self.abilities
        )
        embed.title = f"[STORE] {embed.title}"
        embed.add_field(name="💎 Price", value=f"**{listing_data['price']}** Diamonds", inline=False)
        await ctx.send(embed=embed)

    @store.command(name='buy')
    async def store_buy(self, ctx, listing_id: str):
        """Buy a character or item from the premium store."""
        user_id = ctx.author.id
        listing_id_upper = listing_id.upper()
        
        listings = await get_premium_shop_listings()
        listing = next((l for l in listings if l['listing_id'] == listing_id_upper), None)

        if not listing:
            return await ctx.send(embed=create_error_embed("Not Found", f"No listing with ID `{listing_id}` found."))

        if listing['listing_type'] == 'character':
            status, data = await purchase_premium_character(user_id, ctx.author.name, listing_id_upper)
            if status == "Success":
                char_base = get_character_by_id(data['character_id'], self.characters)
                embed = create_success_embed("Purchase Successful!", f"You bought **Lvl {data['level']} {char_base.get('name', 'Unknown')}** with **{data['iv_percentage']:.2f}% IV**!")
                await ctx.send(embed=embed)
            else:
                await ctx.send(embed=create_error_embed("Purchase Failed", status.split(': ', 1)[-1]))
        
        elif listing['listing_type'] == 'item':
            status, data = await purchase_premium_item(user_id, ctx.author.name, listing_id_upper)
            if status == "Success":
                embed = create_success_embed("Purchase Successful!", f"You bought **{data['item_name']}**!")
                await ctx.send(embed=embed)
            else:
                 await ctx.send(embed=create_error_embed("Purchase Failed", status.split(': ', 1)[-1]))


async def setup(bot):
    from data import CHARACTERS, ABILITIES, ITEMS
    await bot.add_cog(PremiumShopCog(bot, CHARACTERS, ABILITIES, ITEMS))

