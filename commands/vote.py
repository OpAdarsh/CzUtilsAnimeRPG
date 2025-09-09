import discord
from discord.ext import commands, tasks
import os
import aiohttp
import aiosqlite
import random
from datetime import datetime, timedelta

from db_manager import DATABASE_PATH, get_player, update_player_balance, update_player_diamonds
from utils.embeds import create_error_embed, create_success_embed
from utils.helpers import format_number, format_time

class ReminderView(discord.ui.View):
    """A view with buttons to enable or disable vote reminders."""
    def __init__(self, user_id):
        super().__init__(timeout=180.0)
        self.user_id = user_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("This isn't for you!", ephemeral=True)
            return False
        return True

    async def update_reminder_preference(self, interaction: discord.Interaction, wants_reminder: bool):
        """Updates the user's preference in the database."""
        async with aiosqlite.connect(DATABASE_PATH) as db:
            await db.execute("UPDATE players SET vote_reminder = ? WHERE user_id = ?", (1 if wants_reminder else 0, self.user_id))
            await db.commit()
        
        for item in self.children:
            item.disabled = True
        
        message = "Okay, I'll send you a reminder in 12 hours!" if wants_reminder else "Got it, I won't send you any reminders."
        await interaction.response.edit_message(content=message, view=self)
        self.stop()

    @discord.ui.button(label="Remind Me in 12h", style=discord.ButtonStyle.success, emoji="⏰")
    async def remind_me(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.update_reminder_preference(interaction, True)

    @discord.ui.button(label="Turn Off Reminders", style=discord.ButtonStyle.danger, emoji="🔕")
    async def turn_off(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.update_reminder_preference(interaction, False)


class VoteCog(commands.Cog):
    """Handles the voting rewards system for top.gg."""
    def __init__(self, bot):
        self.bot = bot
        self.topgg_token = os.getenv("TOPGG_API_TOKEN")
        self.bot_id = int(os.getenv("BOT_ID", "0"))
        self.vote_link = f"https://top.gg/bot/{self.bot_id}/vote"
        self.vote_log_channel_id = int(os.getenv("VOTE_LOG_CHANNEL_ID", "0"))
        self.check_reminders.start()

    def cog_unload(self):
        self.check_reminders.cancel()

    async def has_voted(self, user_id: int) -> bool:
        """Checks if a user has voted on top.gg within the last 12 hours."""
        if not self.topgg_token or not self.bot_id:
            print("Warning: TOPGG_API_TOKEN or BOT_ID is not set. Vote checking is disabled.")
            return False
        
        url = f"https://top.gg/api/bots/{self.bot_id}/check"
        headers = {"Authorization": self.topgg_token}
        params = {"userId": user_id}

        async with aiohttp.ClientSession() as session:
            try:
                async with session.get(url, headers=headers, params=params) as response:
                    if response.status == 200:
                        data = await response.json()
                        return data.get("voted", 0) == 1
                    else:
                        print(f"Top.gg API error: {response.status}")
                        return False
            except Exception as e:
                print(f"Error checking top.gg vote: {e}")
                return False

    @tasks.loop(minutes=15)
    async def check_reminders(self):
        """Periodically checks for users who need a vote reminder."""
        await self.bot.wait_until_ready()
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT user_id, last_vote FROM players WHERE vote_reminder = 1")
            users_to_remind = await cursor.fetchall()

            for user_row in users_to_remind:
                if user_row['last_vote']:
                    last_vote_time = datetime.fromisoformat(user_row['last_vote'])
                    if datetime.utcnow() - last_vote_time >= timedelta(hours=12):
                        user = self.bot.get_user(user_row['user_id'])
                        if user:
                            try:
                                embed = discord.Embed(title="⏰ Time to Vote!", description=f"It's been 12 hours! You can vote for CzUtils again on [top.gg]({self.vote_link}) to claim your rewards.", color=0x3498db)
                                await user.send(embed=embed)
                                await db.execute("UPDATE players SET vote_reminder = 0 WHERE user_id = ?", (user.id,))
                                await db.commit()
                            except discord.Forbidden:
                                # Can't DM user, so turn off reminders to avoid retrying.
                                await db.execute("UPDATE players SET vote_reminder = 0 WHERE user_id = ?", (user.id,))
                                await db.commit()

    @commands.command(name='vote')
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def vote(self, ctx):
        """Claim your reward for voting for the bot on top.gg."""
        user_id = ctx.author.id

        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            player = await (await db.execute("SELECT last_vote, vote_streak FROM players WHERE user_id = ?", (user_id,))).fetchone()

            if player and player['last_vote']:
                last_vote_time = datetime.fromisoformat(player['last_vote'])
                if datetime.utcnow() - last_vote_time < timedelta(hours=12):
                    remaining = timedelta(hours=12) - (datetime.utcnow() - last_vote_time)
                    return await ctx.send(embed=create_error_embed("Already Claimed", f"You can claim your vote reward again in **{format_time(remaining.total_seconds())}**."))

            voted = await self.has_voted(user_id)
            if not voted:
                embed = discord.Embed(title="Vote for CzUtils!", description=f"You haven't voted yet! Please vote on [top.gg]({self.vote_link}) and then use this command again to claim your reward.", color=0x3498db)
                return await ctx.send(embed=embed)

            streak = player['vote_streak'] if player else 0
            if player and player['last_vote']:
                time_since_last = datetime.utcnow() - datetime.fromisoformat(player['last_vote'])
                streak = streak + 1 if time_since_last <= timedelta(hours=24) else 1
            else:
                streak = 1
            
            coins_reward = min(1000, random.randint(300, 500) + (streak * 25))
            itembox_reward = min(3, 2 + (streak // 5))
            gems_reward = min(5, 3 + (streak // 10))
            
            await get_player(user_id, ctx.author.name)
            await update_player_balance(user_id, coins_reward)
            await update_player_diamonds(user_id, gems_reward)

            cursor = await db.execute("SELECT id FROM player_inventory WHERE user_id = ? AND item_id = 36", (user_id,))
            existing_item = await cursor.fetchone()
            if existing_item:
                await db.execute("UPDATE player_inventory SET quantity = quantity + ? WHERE id = ?", (itembox_reward, existing_item[0]))
            else:
                await db.execute("INSERT INTO player_inventory (user_id, item_id, quantity) VALUES (?, 36, ?)", (user_id, itembox_reward))

            await db.execute("UPDATE players SET last_vote = ?, vote_streak = ? WHERE user_id = ?", (datetime.utcnow().isoformat(), streak, user_id))
            await db.commit()

            # --- Send Vote Log ---
            log_channel = self.bot.get_channel(self.vote_log_channel_id)
            if log_channel:
                log_embed = discord.Embed(title="New Vote!", description=f"{ctx.author.mention} (`{ctx.author.id}`) has voted and claimed their reward.", color=0x2ecc71)
                log_embed.add_field(name="Streak", value=f"{streak} day(s)")
                await log_channel.send(embed=log_embed)

            # --- Send Reward DM and Reminder Prompt ---
            reward_text = (
                f"💰 **{format_number(coins_reward)}** Coins\n"
                f"💎 **{gems_reward}** Diamonds\n"
                f"📦 **{itembox_reward}** Item Box(es)"
            )
            reward_embed = create_success_embed("Thank You for Voting!", f"You've claimed your reward!\n\n**You received:**\n{reward_text}")
            reward_embed.set_footer(text=f"Your current vote streak: {streak}!")

            try:
                await ctx.author.send(embed=reward_embed)
                
                reminder_embed = discord.Embed(
                    title="Want a Reminder?",
                    description="I can send you a DM in 12 hours when you're able to vote again.",
                    color=0x3498db
                )
                await ctx.author.send(embed=reminder_embed, view=ReminderView(ctx.author.id))
                await ctx.message.add_reaction('✅') # Public feedback
            except discord.Forbidden:
                await ctx.send(f"{ctx.author.mention}, I couldn't DM you your rewards, but they have been added to your account!")


async def setup(bot):
    await bot.add_cog(VoteCog(bot))

