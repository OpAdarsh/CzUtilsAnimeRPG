import discord
from discord.ext import commands
from datetime import datetime, timedelta

class GiveawayView(discord.ui.View):
    """
    An interactive view for giveaways with a button to enter or leave.
    The view manages the list of entrants and updates the button label.
    """
    def __init__(self, duration_seconds: int, prize_text: str, creator: discord.Member):
        super().__init__(timeout=duration_seconds)
        self.prize_text = prize_text
        self.creator = creator
        self.end_time = datetime.utcnow() + timedelta(seconds=duration_seconds)
        self.entrants = set()

        # Update the button with the initial count
        self.update_button_label()

    def create_embed(self) -> discord.Embed:
        """Creates the main giveaway embed."""
        embed = discord.Embed(
            title="🎉 GIVEAWAY 🎉",
            description=f"Click the button below to enter!\n\n**Prize:** {self.prize_text}",
            color=0x5865F2 # Discord Blurple
        )
        embed.add_field(name="Ends In", value=f"<t:{int(self.end_time.timestamp())}:R>", inline=False)
        embed.set_footer(text=f"Giveaway started by {self.creator.display_name}")
        return embed

    def update_button_label(self):
        """Updates the label of the entry button to show the current number of entrants."""
        # Find the button component to update it
        for child in self.children:
            if isinstance(child, discord.ui.Button) and child.custom_id == "enter_giveaway":
                child.label = f"Enter Giveaway ({len(self.entrants)})"
                break

    @discord.ui.button(label="Enter Giveaway (0)", style=discord.ButtonStyle.primary, custom_id="enter_giveaway")
    async def enter_button_callback(self, interaction: discord.Interaction, button: discord.ui.Button):
        """Handles the logic when a user clicks the enter/leave button."""
        user = interaction.user
        
        if user.id in self.entrants:
            # User is leaving the giveaway
            self.entrants.remove(user.id)
            await interaction.response.send_message("You have left the giveaway.", ephemeral=True)
        else:
            # User is entering the giveaway
            self.entrants.add(user.id)
            await interaction.response.send_message("You have successfully entered the giveaway!", ephemeral=True)
        
        # Update the button with the new count
        self.update_button_label()
        await interaction.message.edit(view=self)
