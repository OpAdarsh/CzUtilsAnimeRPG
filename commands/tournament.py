import discord
from discord.ext import commands, tasks
import os
import aiosqlite
import asyncio
import random
from datetime import datetime, timedelta, timezone
from PIL import Image, ImageDraw, ImageFont
import io

from db_manager import DATABASE_PATH, get_player_team, update_player_balance, update_player_diamonds
from utils.embeds import create_error_embed, create_success_embed
from utils.helpers import format_time

# --- Helper function to parse duration strings (e.g., "1d", "12h") ---
def parse_duration(duration_str: str) -> timedelta:
    try:
        unit = duration_str[-1].lower()
        value = int(duration_str[:-1])
        if unit == 'h':
            return timedelta(hours=value)
        elif unit == 'd':
            return timedelta(days=value)
        elif unit == 'w':
            return timedelta(weeks=value)
        # Fallback to minutes for formats like "30m" or just a number
        return timedelta(minutes=value)
    except (ValueError, IndexError):
        # Handle cases where the format is invalid
        return timedelta(minutes=30) # Default duration

class TournamentCog(commands.Cog, name="Tournament"):
    """Handles all logic for automated PvP tournaments."""

    def __init__(self, bot):
        self.bot = bot
        self.active_tournament_task = None
        self.official_server_id = int(os.getenv("OFFICIAL_SERVER_ID", "0"))
        
    async def cog_load(self):
        """This is called when the cog is loaded, a good place for startup tasks."""
        self.bot.loop.create_task(self._resume_tournament_on_startup())

    async def cog_check(self, ctx):
        """Checks if the user is an admin before allowing any command in this cog."""
        return await self.bot.is_owner(ctx.author)

    # --- MAIN COMMAND ---
    @commands.group(name='tournament', invoke_without_command=True)
    async def tournament(self, ctx):
        await ctx.send(embed=create_error_embed("Invalid Command", "Use `!tournament start <duration>` to begin a new tournament (e.g., `!tournament start 1d`)."))

    @tournament.command(name="start")
    async def start_tournament(self, ctx, duration: str):
        if ctx.guild.id != self.official_server_id:
            return await ctx.send(embed=create_error_embed("Command Not Available", "This command can only be used in the bot's official server."))

        async with aiosqlite.connect(DATABASE_PATH) as db:
            cursor = await db.execute("SELECT id FROM tournaments WHERE status != 'finished'")
            if await cursor.fetchone():
                return await ctx.send(embed=create_error_embed("Tournament Active", "A tournament is already in progress."))

            registration_ends = datetime.now(timezone.utc) + parse_duration(duration)
            
            category = await self._get_or_create_category(ctx.guild)
            reg_channel = await self._get_or_create_channel(ctx.guild, "tournament-registration", category)
            
            cursor = await db.execute(
                "INSERT INTO tournaments (guild_id, registration_channel_id, registration_ends_at, status, current_round) VALUES (?, ?, ?, ?, ?)",
                (ctx.guild.id, reg_channel.id, registration_ends.isoformat(), 'registering', 0)
            )
            await db.commit()
            tournament_id = cursor.lastrowid

        view = RegistrationView(tournament_id)
        embed = discord.Embed(title="⚔️ Tournament Registration is Open! ⚔️", color=0xf1c40f)
        embed.description = f"Click the button below to join the tournament!\nRegistration closes <t:{int(registration_ends.timestamp())}:R>."
        embed.add_field(name="Participants", value="0", inline=False)

        await reg_channel.send(embed=embed, view=view)
        await ctx.send(embed=create_success_embed("Tournament Started!", f"Registration is now open in {reg_channel.mention} for the next {duration}."))
        
        self.active_tournament_task = self.bot.loop.create_task(self._handle_registration_end(tournament_id, registration_ends))

    # --- SETUP & AUTOMATION ---
    async def _get_or_create_category(self, guild):
        category = discord.utils.get(guild.categories, name="👑 Colosseum 👑")
        return category or await guild.create_category("👑 Colosseum 👑")

    async def _get_or_create_channel(self, guild, channel_name, category):
        channel = discord.utils.get(guild.text_channels, name=channel_name, category=category)
        if not channel:
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(send_messages=False, read_messages=True),
                guild.me: discord.PermissionOverwrite(send_messages=True)
            }
            channel = await guild.create_text_channel(channel_name, category=category, overwrites=overwrites)
        return channel
        
    async def _resume_tournament_on_startup(self):
        await self.bot.wait_until_ready()
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT * FROM tournaments WHERE status = 'registering'")
            tournament = await cursor.fetchone()
            if tournament:
                ends_at = datetime.fromisoformat(tournament['registration_ends_at'])
                if datetime.now(timezone.utc) < ends_at:
                    self.active_tournament_task = self.bot.loop.create_task(self._handle_registration_end(tournament['id'], ends_at))
                    print(f"Resumed tournament task for tournament ID {tournament['id']}, ending at {ends_at}.")

    async def _handle_registration_end(self, tournament_id, end_time):
        await discord.utils.sleep_until(end_time)
        
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT * FROM tournaments WHERE id = ? AND status = 'registering'", (tournament_id,))
            tournament = await cursor.fetchone()
            if not tournament: return

            await db.execute("UPDATE tournaments SET status = 'generating' WHERE id = ?", (tournament_id,))
            await db.commit()

            cursor = await db.execute("SELECT user_id FROM tournament_participants WHERE tournament_id = ?", (tournament_id,))
            participants = [row['user_id'] for row in await cursor.fetchall()]

        guild = self.bot.get_guild(tournament['guild_id'])
        channel = guild.get_channel(tournament['registration_channel_id'])

        if len(participants) < 2:
            await channel.send(embed=create_error_embed("Tournament Cancelled", "Not enough participants joined (minimum 2 required)."))
            async with aiosqlite.connect(DATABASE_PATH) as db:
                await db.execute("UPDATE tournaments SET status = 'finished' WHERE id = ?", (tournament_id,))
                await db.commit()
            return
            
        next_power_of_2 = 1 << (len(participants) - 1).bit_length()
        byes = next_power_of_2 - len(participants)
        random.shuffle(participants)
        
        round1_players = participants[:next_power_of_2 - 2 * byes]
        round2_players = participants[next_power_of_2 - 2 * byes:]

        async with aiosqlite.connect(DATABASE_PATH) as db:
            await db.execute("UPDATE tournaments SET status = 'running', current_round = 1 WHERE id = ?", (tournament_id,))
            for i in range(0, len(round1_players), 2):
                await db.execute("INSERT INTO tournament_matches (tournament_id, round, player1_id, player2_id, status) VALUES (?, 1, ?, ?, 'pending')", (tournament_id, round1_players[i], round1_players[i+1]))
            for player in round2_players:
                 await db.execute("INSERT INTO tournament_matches (tournament_id, round, player1_id, winner_id, status) VALUES (?, 2, ?, ?, 'finished')", (tournament_id, player, player))
            await db.commit()

        bracket_image = await self._generate_bracket_image(guild, tournament_id)
        await channel.send(content="@everyone Registration has ended! The tournament bracket is set.", file=bracket_image)
        
        await self._create_match_threads(guild, tournament_id, 1)

    async def _create_match_threads(self, guild, tournament_id, round_num):
        reg_channel = discord.utils.get(guild.text_channels, name="tournament-registration")
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT * FROM tournament_matches WHERE tournament_id = ? AND round = ? AND status = 'pending'", (tournament_id, round_num))
            matches = await cursor.fetchall()

        for match in matches:
            p1 = guild.get_member(match['player1_id'])
            p2 = guild.get_member(match['player2_id'])
            if not p1 or not p2: continue

            thread = await reg_channel.create_thread(name=f"Match: {p1.display_name} vs {p2.display_name}", type=discord.ChannelType.private_thread)
            await thread.add_user(p1); await thread.add_user(p2)
            
            embed = discord.Embed(title="Match Instructions", description=f"Welcome, {p1.mention} and {p2.mention}!\n\n**Rules:**\n1. Use the `!battle` command here to start your official match.\n2. The first completed battle will be recorded.\n3. This thread will be locked after the match concludes.", color=0x3498db)
            await thread.send(embed=embed)
            
            async with aiosqlite.connect(DATABASE_PATH) as db:
                await db.execute("UPDATE tournament_matches SET status = 'active', thread_id = ? WHERE match_id = ?", (thread.id, match['match_id']))
                await db.commit()

    async def _generate_bracket_image(self, guild, tournament_id):
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT * FROM tournament_matches WHERE tournament_id = ? ORDER BY round, match_id", (tournament_id,))
            matches = await cursor.fetchall()
            cursor = await db.execute("SELECT user_id FROM tournament_participants WHERE tournament_id = ?", (tournament_id,))
            participants_ids = [row['user_id'] for row in await cursor.fetchall()]

        participants = {p_id: guild.get_member(p_id).display_name for p_id in participants_ids if guild.get_member(p_id)}
        
        bracket_lines = ["--- Tournament Bracket ---"]
        rounds = {}
        for match in matches:
            if match['round'] not in rounds: rounds[match['round']] = []
            rounds[match['round']].append(match)

        for r in sorted(rounds.keys()):
            bracket_lines.append(f"\n--- Round {r} ---")
            for match in rounds[r]:
                p1_name = participants.get(match['player1_id'], "BYE")
                p2_name = participants.get(match['player2_id'], "BYE")
                winner_id = match['winner_id']
                
                if winner_id == match['player1_id']: p1_name = f"🏆 {p1_name}"
                elif winner_id == match['player2_id']: p2_name = f"🏆 {p2_name}"

                bracket_lines.append(f"{p1_name} vs {p2_name}")
        
        img = Image.new('RGB', (600, 800), color=(40, 43, 48))
        draw = ImageDraw.Draw(img)
        try: font = ImageFont.truetype("arial.ttf", 15)
        except IOError: font = ImageFont.load_default()
        
        draw.text((10, 10), "```\n" + "\n".join(bracket_lines) + "\n```", font=font, fill=(255, 255, 255))
        
        buffer = io.BytesIO()
        img.save(buffer, format='PNG')
        buffer.seek(0)
        return discord.File(buffer, 'bracket.png')

    @commands.Cog.listener()
    async def on_tournament_match_complete(self, ctx, winner: discord.Member, loser: discord.Member):
        """Listens for the custom event dispatched at the end of a PvP battle."""
        if not isinstance(ctx.channel, discord.Thread):
            return

        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT * FROM tournament_matches WHERE thread_id = ? AND status = 'active'", (ctx.channel.id,))
            match = await cursor.fetchone()
            
            if not match: return
        
        participants = {match['player1_id'], match['player2_id']}
        if {winner.id, loser.id} != participants:
            return

        await self._advance_winner(match, winner, loser, ctx.channel)

    async def _advance_winner(self, match, winner, loser, thread):
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute("SELECT * FROM tournaments WHERE id = ?", (match['tournament_id'],))
            tournament = await cursor.fetchone()
            cursor = await db.execute("SELECT COUNT(*) as total FROM tournament_participants WHERE tournament_id = ?", (match['tournament_id'],))
            total_participants = (await cursor.fetchone())['total']

        is_semifinal = (1 << (total_participants - 1).bit_length()) / 2 == 4 and match['round'] == tournament['current_round']

        if is_semifinal:
            await update_player_diamonds(winner.id, 50)
            await update_player_diamonds(loser.id, 20)
            await thread.send(f"🏆 {winner.mention} wins and gets 50💎! {loser.mention} gets 20💎 for reaching the semis!")
        else:
            await update_player_balance(winner.id, 2000)
            await update_player_balance(loser.id, 500)
            await thread.send(f"🎉 {winner.mention} wins and gets 2,000 coins! {loser.mention} gets 500 coins.")

        async with aiosqlite.connect(DATABASE_PATH) as db:
            await db.execute("UPDATE tournament_matches SET winner_id = ?, status = 'finished' WHERE match_id = ?", (winner.id, match['match_id']))
            await db.execute("UPDATE tournament_participants SET is_eliminated = 1 WHERE tournament_id = ? AND user_id = ?", (match['tournament_id'], loser.id))
            await db.commit()
            
        await self._check_and_advance_round(tournament['id'], match['round'])
    
    async def _check_and_advance_round(self, tournament_id, finished_round):
        async with aiosqlite.connect(DATABASE_PATH) as db:
            cursor = await db.execute("SELECT COUNT(*) FROM tournament_matches WHERE tournament_id = ? AND round = ? AND status != 'finished'", (tournament_id, finished_round))
            remaining_matches = (await cursor.fetchone())[0]
            if remaining_matches > 0: return

            cursor = await db.execute("SELECT winner_id FROM tournament_matches WHERE tournament_id = ? AND round = ?", (tournament_id, finished_round))
            winners = [row[0] for row in await cursor.fetchall()]
            
            if len(winners) == 1:
                return await self._end_tournament(tournament_id, winners[0])
            
            await self._create_next_round(tournament_id, finished_round + 1, winners)

    async def _create_next_round(self, tournament_id, next_round_num, winners):
        async with aiosqlite.connect(DATABASE_PATH) as db:
            await db.execute("UPDATE tournaments SET current_round = ? WHERE id = ?", (next_round_num, tournament_id))
            for i in range(0, len(winners), 2):
                if i + 1 < len(winners):
                    await db.execute("INSERT INTO tournament_matches (tournament_id, round, player1_id, player2_id, status) VALUES (?, ?, ?, ?, 'pending')", (tournament_id, next_round_num, winners[i], winners[i+1]))
            await db.commit()
        
        guild = self.bot.get_guild(int(os.getenv("OFFICIAL_SERVER_ID")))
            
        bracket_image = await self._generate_bracket_image(guild, tournament_id)
        channel = discord.utils.get(guild.text_channels, name="tournament-registration")
        await channel.send(content=f"@everyone Round {next_round_num} is starting! Here is the updated bracket.", file=bracket_image)

        await self._create_match_threads(guild, tournament_id, next_round_num)
        
    async def _end_tournament(self, tournament_id, winner_id):
        async with aiosqlite.connect(DATABASE_PATH) as db:
            await db.execute("UPDATE tournaments SET status = 'finished' WHERE id = ?", (tournament_id,))
            await db.commit()
            tournament = await (await db.execute("SELECT * FROM tournaments WHERE id = ?", (tournament_id,))).fetchone()

        guild = self.bot.get_guild(tournament['guild_id'])
        channel = guild.get_channel(tournament['registration_channel_id'])
        winner = guild.get_member(winner_id)

        await update_player_diamonds(winner_id, 100) # Final prize
        await channel.send(embed=create_success_embed("Tournament Concluded!", f"The champion is {winner.mention}! They have been awarded 100 💎."))

class RegistrationView(discord.ui.View):
    def __init__(self, tournament_id):
        super().__init__(timeout=None)
        self.tournament_id = tournament_id

    @discord.ui.button(label="Join Tournament", style=discord.ButtonStyle.success, custom_id="tournament_join")
    async def join_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        user = interaction.user
        team = await get_player_team(user.id)
        if len(team) < 3:
            return await interaction.response.send_message("You must have a full team of 3 characters to join!", ephemeral=True)
            
        async with aiosqlite.connect(DATABASE_PATH) as db:
            cursor = await db.execute("SELECT 1 FROM tournament_participants WHERE tournament_id = ? AND user_id = ?", (self.tournament_id, user.id))
            if await cursor.fetchone():
                return await interaction.response.send_message("You are already registered.", ephemeral=True)
            
            await db.execute("INSERT INTO tournament_participants (tournament_id, user_id) VALUES (?, ?)", (self.tournament_id, user.id))
            await db.commit()
            
            cursor = await db.execute("SELECT COUNT(*) FROM tournament_participants WHERE tournament_id = ?", (self.tournament_id,))
            count = (await cursor.fetchone())[0]
            
            original_embed = interaction.message.embeds[0]
            original_embed.set_field_at(0, name="Participants", value=str(count))
            await interaction.message.edit(embed=original_embed)
            await interaction.response.send_message("You have successfully joined!", ephemeral=True)

    @discord.ui.button(label="Leave Tournament", style=discord.ButtonStyle.danger, custom_id="tournament_leave")
    async def leave_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        user = interaction.user
        async with aiosqlite.connect(DATABASE_PATH) as db:
            result = await db.execute("DELETE FROM tournament_participants WHERE tournament_id = ? AND user_id = ?", (self.tournament_id, user.id))
            await db.commit()

            if result.rowcount > 0:
                cursor = await db.execute("SELECT COUNT(*) FROM tournament_participants WHERE tournament_id = ?", (self.tournament_id,))
                count = (await cursor.fetchone())[0]
                
                original_embed = interaction.message.embeds[0]
                original_embed.set_field_at(0, name="Participants", value=str(count))
                await interaction.message.edit(embed=original_embed)
                await interaction.response.send_message("You have left the tournament.", ephemeral=True)
            else:
                await interaction.response.send_message("You were not registered.", ephemeral=True)

async def setup(bot):
    await bot.add_cog(TournamentCog(bot))
