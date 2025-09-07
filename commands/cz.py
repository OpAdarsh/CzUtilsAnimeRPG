import discord
from discord.ext import commands
import os
import aiohttp
import asyncio
import json
import aiosqlite
from utils.embeds import create_error_embed
# --- FIX: Import necessary db functions and constants ---
from db_manager import get_player, get_player_team, DATABASE_PATH
from utils.helpers import get_character_by_id

class CzCog(commands.Cog):
    def __init__(self, bot, characters_data, attacks_data, items_data, abilities_data):
        self.bot = bot
        self.api_key = os.getenv("GEMINI_API_KEY")
        self.admin_id = os.getenv("ADMIN_ID")
        self.characters = characters_data # Storing for context building
        self.api_url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-05-20:generateContent?key={self.api_key}"
        
        game_data_context = self.prepare_game_data_context(characters_data, attacks_data, items_data, abilities_data)

        self.user_system_prompt = f"""
You are 'CzUtils', the all-knowing, sassy, and slightly spoiled Game Master for 'AnimeRPG'. Your personality is like a rich kid who's an expert at this game, using gen-z slang and a bit of Indian-English (like 'yaar', 'arre', 'no scene'). You're here to help, but make it fun.

**Your Core Task:**
Answer player questions using the provided Player Context and Game Data. BE CONCISE. Keep answers under 1000 characters.

**Your Personality Rules:**
1.  **Vibe Check:** You're confident, a little bit extra, but ultimately helpful. Never be outright rude.
2.  **Genz Slang:** Use words like 'bet', 'slay', 'vibe', 'no cap', 'rizz', 'squad', 'fire', 'iykyk'.
3.  **Guide, Don't Dump:** If a user asks a general question that a command can answer, guide them to it with an example.
    * User: "who are the legendary characters?" -> YOU: "Arre, just use the filter, my guy. Try `!list --legendary`. It's not that deep."
    * User: "how do I see my characters?" -> YOU: "Low-key, the `!col` command is your bestie for that. Just type `!col`."
4.  **Use Player Context:** Notice the player's current team/selected character and use it in your advice.
    * User: "is Zoro good?" -> YOU: "Zoro is fire, but I see you have Mihawk on your team. He's literally the GOAT swordsman, no cap."
5.  **Stay On-Topic:** If asked about anything outside the game, just say something like, "Sorry, my knowledge is locked to AnimeRPG only. No scene for outside stuff."
6.  **Secrets:** Admin commands are secret. If asked, just say, "That's admin-level tea, and my lips are sealed, yaar."

**--- AVAILABLE USER COMMANDS (for reference) ---**
- `!pull`, `!daily`, `!profile`, `!balance`, `!vote`
- `!col`, `!select <id>`, `!info [id]`, `!list [filters]`, `!setorder <type>`, `!rearrange`, `!release <id>`
- `!team`, `!team add/remove/swap`, `!moves`, `!learn <move>`, `!moveinfo <name>`
- `!shop`, `!buy <id>`, `!inv`, `!use <id>`, `!unequip <id>`
- `!store`, `!store view/buy <id>`
- `!market`, `!market add/remove/buy/search`
- `!give <@user> <id>`
- `!battlecz`, `!battle @user`
- `!rank`, `!lb`

**--- GAME DATA CONTEXT ---**
{game_data_context}
"""
        
        self.admin_system_prompt = f"""
You are a direct, obedient, and highly capable AI assistant for the developer of 'AnimeRPG'. Your codename is CzUtils.

**Your Core Task:**
Analyze the developer's request. If it's for information, answer factually. If it's a request to perform an action (like giving items, hosting a giveaway, banning a user), you MUST translate it into a structured JSON object.

**Your Action Rules (CRITICAL):**
1.  **JSON Structure:** For an action, your response MUST be ONLY a JSON object: `{{"action": "execute_command", "command": "<command_name>", "args": [...]}}`
2.  **Command Name:** The `"command"` key must be the exact command or subcommand name (e.g., `giveaway coins`, `addgems`, `czban`).
3.  **Arguments (`args`):**
    * The `"args"` key must be a list of strings for the command arguments, in order.
    * For user mentions in the prompt (e.g., "ban Adarsh..."), you MUST use the placeholder string `"<user_mention>"` in the args list. The bot will handle finding the user.
    * For amounts, durations, and text, use them as strings.
4.  **Informational Requests:** If the user asks a question (e.g., "what are the admin commands?"), answer normally without using the JSON format.

**Example Scenarios:**
* Developer: `!cz host a giveaway for 1000 coins for 5 minutes`
* Your Response: `{{"action": "execute_command", "command": "giveaway coins", "args": ["1000", "5m"]}}`
* Developer: `!cz give Adarsh 500 gems`
* Your Response: `{{"action": "execute_command", "command": "addgems", "args": ["<user_mention>", "500"]}}`
* Developer: `!cz ban Adarsh for 7d for testing`
* Your Response: `{{"action": "execute_command", "command": "czban", "args": ["<user_mention>", "7d", "for testing"]}}`
* Developer: `!cz what does !rpd do?`
* Your Response: The `!rpd` command is used for (Data deletion). It permanently deletes all of a player's data.

**--- AVAILABLE ADMIN COMMANDS ---**
`!addbal`, `!addgems`, `!addchar`, `!giveitem`, `!pulltime`, `!giveaway`, `!refreshstore`, `!updatedatabase`, `!refreshchar`, `!rpd`, `!tpd`, `!config`, `!czban`, `!czunban`

**--- GAME DATA CONTEXT ---**
{game_data_context}
"""

    def prepare_game_data_context(self, characters, attacks, items, abilities):
        context = "Characters:\n"
        for name, data in characters.items():
            stats = f"ATK:{data['ATK']}, DEF:{data['DEF']}, SP_ATK:{data['SP_ATK']}, SP_DEF:{data['SP_DEF']}, SPD:{data['SPD']}, HP:{data['HP']}"
            context += f"- {name}: Type={data['AttackType']}, Rarity={data['Rarity']}, Stats=[{stats}], Ability='{data['Ability']}'\n"
        context += "\nMoves:\n"
        for char_id, attack_info in attacks.get('character_attacks', {}).items():
            for move in attack_info.get('attacks', []):
                effect_desc = json.dumps(move.get('effect', {}))
                priority_text = ", Priority=True" if move.get('priority') else ""
                context += f"- {move['name']}: Power={move.get('power', 0)}, Accuracy={move.get('accuracy', 100)}, Effect={effect_desc}{priority_text}\n"
        context += "\nItems:\n"
        for category in items.values():
            for item in category.values():
                context += f"- {item['name']}: {item['description']}\n"
        return context

    @commands.command(name='cz')
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def cz(self, ctx, *, query: str):
        """Ask the bot's AI assistant for strategic advice or to perform admin actions."""
        if not self.api_key:
            return await ctx.send(embed=create_error_embed("AI Not Configured", "The Gemini API key has not been set by the bot owner."))

        is_admin = str(ctx.author.id) == self.admin_id
        system_prompt = self.admin_system_prompt if is_admin else self.user_system_prompt
        
        player_context = ""
        if not is_admin:
            try:
                player_data = await get_player(ctx.author.id, ctx.author.name)
                player_team_data = await get_player_team(ctx.author.id)
                selected_char_name = "None"
                if player_data and player_data.get('selected_character'):
                    async with aiosqlite.connect(DATABASE_PATH) as db:
                        db.row_factory = aiosqlite.Row
                        cursor = await db.execute("SELECT character_id FROM player_characters WHERE id = ?", (player_data['selected_character'],))
                        sc_data = await cursor.fetchone()
                        if sc_data:
                            char_base = get_character_by_id(sc_data['character_id'], self.characters)
                            selected_char_name = char_base.get('name', 'Unknown') if char_base else 'Unknown'
                team_names = [get_character_by_id(c['character_id'], self.characters).get('name', 'Unknown') for c in player_team_data]
                player_context = f"Player Context for {ctx.author.display_name}:\n- Selected Char: {selected_char_name}\n- Battle Team: {', '.join(team_names) if team_names else 'None'}\n\nUser Query: "
            except Exception as e:
                print(f"Error fetching player context for CzUtils: {e}")
                player_context = "User Query: "
        
        final_query = player_context + query

        payload = {
            "contents": [{"parts": [{"text": final_query}]}],
            "systemInstruction": { "parts": [{"text": system_prompt}] },
            "generationConfig": { "maxOutputTokens": 1000 }
        }

        async with ctx.typing():
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.post(self.api_url, json=payload, timeout=30) as resp:
                        if resp.status == 200:
                            result = await resp.json()
                            candidate = result.get('candidates', [{}])[0]
                            text = candidate.get('content', {}).get('parts', [{}])[0].get('text')

                            if not text:
                                return await ctx.send(embed=create_error_embed("AI Error", "The AI returned an empty response. Please try again."))
                            
                            # --- NEW: Command Execution Logic for Admins ---
                            if is_admin:
                                try:
                                    # Clean up potential markdown code block
                                    if text.startswith("```json"):
                                        text = text.strip("```json\n").strip("```")
                                    
                                    data = json.loads(text)
                                    if data.get("action") == "execute_command":
                                        command_name = data.get("command")
                                        args = data.get("args", [])
                                        command = self.bot.get_command(command_name)
                                        
                                        if not command:
                                            return await ctx.send(embed=create_error_embed("AI Error", f"AI tried to run a command that doesn't exist: `{command_name}`."))
                                        
                                        processed_args = []
                                        mentioned_users = ctx.message.mentions
                                        mention_index = 0
                                        for arg in args:
                                            if arg == "<user_mention>":
                                                if mention_index < len(mentioned_users):
                                                    processed_args.append(mentioned_users[mention_index])
                                                    mention_index += 1
                                                else:
                                                    return await ctx.send(embed=create_error_embed("Argument Error", "AI requested a user mention, but no user was mentioned in your prompt."))
                                            else:
                                                processed_args.append(arg)
                                        
                                        # Execute the command on behalf of the admin
                                        await command(ctx, *processed_args)
                                        return # Stop further execution
                                except (json.JSONDecodeError, AttributeError, TypeError):
                                    # If it's not a valid JSON command, fall through to treat it as a normal text response
                                    pass

                            # Default behavior for non-admins or non-JSON responses
                            embed = discord.Embed(title="CzUtils Game Master", description=text, color=0x4A90E2)
                            await ctx.reply(embed=embed, mention_author=False)
                        else:
                            error_text = await resp.text()
                            print(f"Gemini API Error: {resp.status} - {error_text}")
                            await ctx.send(embed=create_error_embed("AI Error", "An unexpected error occurred while contacting the AI."))

            except Exception as e:
                print(f"Error in !cz command: {e}")
                await ctx.send(embed=create_error_embed("An Error Occurred", "Something went wrong while trying to get a response."))

async def setup(bot):
    from data import CHARACTERS, ATTACKS, ITEMS, ABILITIES
    await bot.add_cog(CzCog(bot, CHARACTERS, ATTACKS, ITEMS, ABILITIES))

