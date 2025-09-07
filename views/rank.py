import discord
from discord.ext import commands
import aiosqlite
from db_manager import DATABASE_PATH, get_player
from utils.embeds import create_error_embed
from utils.helpers import get_player_rank, format_number

class RankCog(commands.Cog):
    def __init__(self, bot, ranks_data):
        self.bot = bot
        self.ranks_data = ranks_data

    def create_progress_bar(self, percent, length=10):
        """Creates a theme-friendly, emoji-based progress bar."""
        filled_blocks = int((percent / 100) * length)
        return f"{'🟩' * filled_blocks}{'⬛' * (length - filled_blocks)}"

    def get_next_rank(self, points):
        """Gets the next rank from the pre-loaded rank data."""
        current_rank_found = False
        # Ensure ranks are sorted by min_points to work correctly
        sorted_ranks = sorted(self.ranks_data.get('ranks', []), key=lambda r: r['min_points'])
        for rank in sorted_ranks:
            if current_rank_found:
                return rank
            if rank['min_points'] <= points <= rank['max_points']:
                current_rank_found = True
        return None

    @commands.command(name='rank', aliases=['myrank'])
    async def view_rank(self, ctx):
        """View your current rank and progress."""
        player = await get_player(ctx.author.id, ctx.author.name)
        if not player:
            return await ctx.send(embed=create_error_embed("Profile Not Found", "You have no profile yet. Use a command to start!"))

        rank_points = player['rank_points']
        rank_info = get_player_rank(rank_points, self.ranks_data)
        
        embed = discord.Embed(
            title=f"{rank_info['icon']} {ctx.author.display_name}'s Rank",
            description=f"**{rank_info['name']}**",
            color=int(rank_info['color'][1:], 16) if rank_info['color'].startswith('#') else 0x95a5a6
        )
        embed.add_field(name="Rank Points", value=f"**{format_number(rank_points)}** RP")

        next_rank_info = self.get_next_rank(rank_points)
        if next_rank_info:
            points_in_current_rank = rank_points - rank_info['min_points']
            total_points_for_rank = next_rank_info['min_points'] - rank_info['min_points']
            
            progress_percent = (points_in_current_rank / total_points_for_rank) * 100 if total_points_for_rank > 0 else 100
            
            progress_bar = self.create_progress_bar(progress_percent)
            embed.add_field(
                name="Progress to Next Rank",
                value=f"{progress_bar} {progress_percent:.1f}%\n"
                      f"({format_number(rank_points)} / {format_number(next_rank_info['min_points'])} RP to **{next_rank_info['name']}**)",
                inline=False
            )
        else:
            embed.add_field(name="Progress", value="You are at the highest rank!", inline=False)

        embed.set_footer(text="Earn Rank Points by winning in !battlecz")
        await ctx.send(embed=embed)

    @commands.command(name='leaderboard', aliases=['lb', 'top'])
    async def show_leaderboard(self, ctx, page: int = 1):
        """Show the top players leaderboard by rank points."""
        items_per_page = 10
        offset = (page - 1) * items_per_page
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            total_players_cursor = await db.execute("SELECT COUNT(*) FROM players WHERE rank_points > 0")
            total_players_data = await total_players_cursor.fetchone()
            total_players = total_players_data['COUNT(*)'] if total_players_data else 0
            
            if total_players == 0:
                return await ctx.send(embed=create_error_embed("Leaderboard Empty", "No players have earned rank points yet."))
            
            lb_cursor = await db.execute(
                "SELECT user_id, rank_points FROM players WHERE rank_points > 0 ORDER BY rank_points DESC, balance DESC LIMIT ? OFFSET ?",
                (items_per_page, offset)
            )
            top_players = await lb_cursor.fetchall()
        
        if not top_players:
            return await ctx.send(embed=create_error_embed("Invalid Page", f"Page {page} does not exist."))
        
        embed = discord.Embed(title="🏆 Top Ranked Players", color=0xf1c40f)
        
        leaderboard_lines = []
        for i, player_row in enumerate(top_players, start=offset + 1):
            member = ctx.guild.get_member(player_row['user_id'])
            display_name = member.display_name if member else f"Unknown User (ID: {player_row['user_id']})"

            rank_info = get_player_rank(player_row['rank_points'], self.ranks_data)
            rank_display = {1: "🥇", 2: "🥈", 3: "🥉"}.get(i, f"{i}")
            
            line = f"{rank_display} • {display_name} • {rank_info['name']} • **{format_number(player_row['rank_points'])}** RP"
            leaderboard_lines.append(line)
        
        embed.description = "\n".join(leaderboard_lines)
        
        total_pages = max(1, (total_players + items_per_page - 1) // items_per_page)
        embed.set_footer(text=f"Page {page}/{total_pages}")
        await ctx.send(embed=embed)


async def setup(bot):
    """Required function to load the cog."""
    from data import RANKS
    await bot.add_cog(RankCog(bot, RANKS))
