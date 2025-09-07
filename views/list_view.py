import discord
from utils.helpers import get_character_by_id, calculate_character_stats

class ListView(discord.ui.View):
    def __init__(self, author, data, list_type, items_per_page=10, **kwargs):
        super().__init__(timeout=180)
        self.author = author
        self.data = data
        self.list_type = list_type
        self.items_per_page = items_per_page
        self.current_page = 0
        self.total_pages = max(0, (len(self.data) - 1) // self.items_per_page) if self.data else 0
        self.update_buttons()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author.id:
            await interaction.response.send_message("You cannot control this menu.", ephemeral=True)
            return False
        return True

    def format_page(self, page_number):
        start_index = page_number * self.items_per_page
        end_index = start_index + self.items_per_page
        page_data = self.data[start_index:end_index]

        if self.list_type == "character_list":
            embed = discord.Embed(title="📚 Character Index", color=0x3498db)
            description = ""

            for char_data in page_data:
                # The name is now directly available in the data
                char_name = char_data.get('name', 'Unknown')
                rarity = char_data.get('Rarity', 'Common')
                base_stats = char_data.get('BaseStats', 'N/A')
                description += f"**#{char_data['id']} {char_name}** - {rarity}\n"
                description += f"Base Stats: **{base_stats}**\n\n"

            embed.description = description or "No characters found."
            embed.set_footer(text=f"Page {self.current_page + 1}/{self.total_pages + 1}")
            return embed

        return discord.Embed(title="Empty Page", description="No data available.")

    def update_buttons(self):
        """Enable/disable buttons based on the current page."""
        if len(self.children) >= 2:
            self.children[0].disabled = self.current_page == 0
            self.children[1].disabled = self.current_page >= self.total_pages

    @discord.ui.button(label="< Previous", style=discord.ButtonStyle.blurple, disabled=True)
    async def previous_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page -= 1
        self.update_buttons()
        embed = self.format_page(self.current_page)
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Next >", style=discord.ButtonStyle.blurple)
    async def next_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page += 1
        self.update_buttons()
        embed = self.format_page(self.current_page)
        await interaction.response.edit_message(embed=embed, view=self)
