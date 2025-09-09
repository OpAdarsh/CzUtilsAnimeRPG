import aiosqlite
from datetime import datetime, timedelta
import random
import string
import discord
import os

from utils.helpers import calculate_xp_needed, get_character_by_id, generate_ivs_in_range
from utils.embeds import create_success_embed
from utils.constants import (
    CHAT_XP_COOLDOWN, MIN_CHAT_XP, MAX_CHAT_XP, TRADE_COOLDOWN, 
    PREMIUM_SHOP_PRICES, PREMIUM_ITEM_PRICES
)

# --- Absolute Path Configuration ---
_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
DATABASE_PATH = os.path.join(_PROJECT_ROOT, "anime_rpg.db")
MARKET_DB_PATH = os.path.join(_PROJECT_ROOT, "db_market.db")


# --- System & Bot Functions ---

async def _add_column_if_not_exists(db, table_name, column_spec):
    """Helper to add a column to a table if it doesn't already exist."""
    column_name = column_spec.split()[0]
    cursor = await db.execute(f"PRAGMA table_info({table_name})")
    columns = [row[1] for row in await cursor.fetchall()]
    if column_name not in columns:
        print(f"Adding column '{column_name}' to table '{table_name}'...")
        await db.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_spec}")

async def init_databases():
    """Initializes all necessary tables and adds new columns for new features."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        # Player table creation
        await db.execute('''
            CREATE TABLE IF NOT EXISTS players (
                user_id INTEGER PRIMARY KEY, username TEXT, balance INTEGER DEFAULT 1000,
                diamonds INTEGER DEFAULT 0, pull_points INTEGER DEFAULT 0, 
                rank_points INTEGER DEFAULT 0, last_pull TEXT, pull_cooldown INTEGER DEFAULT 300, 
                selected_character INTEGER, created_at TEXT, updated_at TEXT, 
                collection_sort_order TEXT DEFAULT 'number', character_count INTEGER DEFAULT 0, 
                last_daily TEXT, daily_streak INTEGER DEFAULT 0, last_chat_xp TEXT, last_trade TEXT, vote_reminder
            )
        ''')
        # Add columns for XP Booster safely
        await _add_column_if_not_exists(db, "players", "xp_boost_active INTEGER DEFAULT 0")
        await _add_column_if_not_exists(db, "players", "xp_boost_multiplier REAL DEFAULT 1.0")
        await _add_column_if_not_exists(db, "players", "xp_boost_ends_at TEXT")
       
        # Add columns for Voting
        await _add_column_if_not_exists(db, "players", "last_vote TEXT")
        await _add_column_if_not_exists(db, "players", "vote_streak INTEGER DEFAULT 0")

        # --- NEW: Banned Users Table ---
        await db.execute('''
            CREATE TABLE IF NOT EXISTS banned_users (
                user_id INTEGER PRIMARY KEY,
                banned_until TEXT,
                reason TEXT
            )
        ''')

        # Player characters table
        await db.execute('''
            CREATE TABLE IF NOT EXISTS player_characters (
                id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, character_id INTEGER,
                level INTEGER DEFAULT 1, xp INTEGER DEFAULT 0, iv_percentage REAL DEFAULT 0,
                hp_iv INTEGER DEFAULT 0, attack_iv INTEGER DEFAULT 0, defense_iv INTEGER DEFAULT 0,
                sp_attack_iv INTEGER DEFAULT 0, sp_defense_iv INTEGER DEFAULT 0, speed_iv INTEGER DEFAULT 0,
                player_character_number INTEGER, equipped_item_id INTEGER,
                FOREIGN KEY (user_id) REFERENCES players (user_id)
            )
        ''')

        # Other tables...
        await db.execute('''
            CREATE TABLE IF NOT EXISTS premium_shop_listings (
                listing_id TEXT PRIMARY KEY, listing_type TEXT NOT NULL, price INTEGER NOT NULL,
                character_id INTEGER, level INTEGER, iv_percentage REAL,
                hp_iv INTEGER, attack_iv INTEGER, defense_iv INTEGER,
                sp_attack_iv INTEGER, sp_defense_iv INTEGER, speed_iv INTEGER,
                item_id INTEGER, item_name TEXT, item_rarity TEXT
            )
        ''')
        await db.execute('CREATE TABLE IF NOT EXISTS bot_config (key TEXT PRIMARY KEY, value TEXT)')
        await db.execute("INSERT OR IGNORE INTO bot_config (key, value) VALUES ('pull_cooldown', '300')")
        await db.execute('CREATE TABLE IF NOT EXISTS player_inventory (id INTEGER PRIMARY KEY, user_id INTEGER, item_id INTEGER, quantity INTEGER)')
        await db.execute('CREATE TABLE IF NOT EXISTS player_teams (id INTEGER PRIMARY KEY, user_id INTEGER, slot INTEGER, character_id INTEGER, UNIQUE(user_id, slot), FOREIGN KEY (character_id) REFERENCES player_characters(id) ON DELETE CASCADE)')
        await db.execute('CREATE TABLE IF NOT EXISTS battle_history (id INTEGER PRIMARY KEY, user_id INTEGER, opponent_character TEXT, result TEXT, coins_earned INTEGER, xp_earned INTEGER, battle_date TEXT)')
        await db.execute('''
            CREATE TABLE IF NOT EXISTS giveaways (
                id TEXT PRIMARY KEY,
                guild_id INTEGER,
                channel_id INTEGER,
                message_id INTEGER,
                creator_id INTEGER,
                prize_type TEXT,
                prize_data TEXT,
                prize_description TEXT,
                end_time TEXT,
                entrants TEXT,
                is_active INTEGER DEFAULT 1,
                created_at TEXT
            )
        ''')
        await db.execute('''
            CREATE TABLE IF NOT EXISTS player_character_movesets (
                pc_id INTEGER PRIMARY KEY, move_1 TEXT, move_2 TEXT, move_3 TEXT, move_4 TEXT,
                FOREIGN KEY (pc_id) REFERENCES player_characters(id) ON DELETE CASCADE
            )
        ''')
        await db.commit()
    print("✅ Main database initialized/updated successfully!")

    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute('''
            CREATE TABLE IF NOT EXISTS tournaments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                registration_channel_id INTEGER,
                registration_ends_at TEXT NOT NULL,
                status TEXT NOT NULL, -- 'registering', 'generating', 'running', 'finished'
                current_round INTEGER DEFAULT 0
            )
        ''')
        await db.execute('''
            CREATE TABLE IF NOT EXISTS tournament_participants (
                tournament_id INTEGER,
                user_id INTEGER,
                is_eliminated INTEGER DEFAULT 0,
                PRIMARY KEY (tournament_id, user_id),
                FOREIGN KEY (tournament_id) REFERENCES tournaments(id)
            )
        ''')
        await db.execute('''
            CREATE TABLE IF NOT EXISTS tournament_matches (
                match_id INTEGER PRIMARY KEY AUTOINCREMENT,
                tournament_id INTEGER,
                round INTEGER,
                player1_id INTEGER,
                player2_id INTEGER,
                winner_id INTEGER,
                thread_id INTEGER,
                status TEXT NOT NULL, -- 'pending', 'active', 'finished'
                FOREIGN KEY (tournament_id) REFERENCES tournaments(id)
            )
        ''')
        await db.commit()
    print("✅ Main database (including tournament tables) initialized/updated successfully!")
    

    async with aiosqlite.connect(MARKET_DB_PATH) as db:
        await db.execute('''
            CREATE TABLE IF NOT EXISTS market_listings (
                id INTEGER PRIMARY KEY, listing_id TEXT UNIQUE, user_id INTEGER, price INTEGER, listed_at TEXT,
                original_pc_id INTEGER, character_id INTEGER, level INTEGER, xp INTEGER, iv_percentage REAL,
                hp_iv INTEGER, attack_iv INTEGER, defense_iv INTEGER, sp_attack_iv INTEGER, sp_defense_iv INTEGER, speed_iv INTEGER,
                equipped_item_id INTEGER
            )
        ''')
        await db.commit()
    print("✅ Market database initialized successfully!")

# --- Ban Management Functions ---

async def check_if_banned(user_id: int):
    """Checks if a user is currently banned. Returns ban details or None."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM banned_users WHERE user_id = ?", (user_id,))
        ban_record = await cursor.fetchone()
        
        if not ban_record:
            return None

        if ban_record["banned_until"] is None: # Permanent ban
            return ban_record

        banned_until = datetime.fromisoformat(ban_record["banned_until"])
        if datetime.utcnow() < banned_until:
            return ban_record
        else:
            # Ban has expired, remove it from the DB
            await db.execute("DELETE FROM banned_users WHERE user_id = ?", (user_id,))
            await db.commit()
            return None

async def ban_user(user_id: int, banned_until: datetime, reason: str):
    """Adds or updates a user's ban record in the database."""
    banned_until_str = banned_until.isoformat() if banned_until else None
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO banned_users (user_id, banned_until, reason) VALUES (?, ?, ?)",
            (user_id, banned_until_str, reason)
        )
        await db.commit()

async def unban_user(user_id: int):
    """Removes a user's ban record."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("DELETE FROM banned_users WHERE user_id = ?", (user_id,))
        await db.commit()

# --- Other Bot/Player Functions... (rest of the file is unchanged) ---
async def get_bot_config(key: str):
    """Gets a configuration value from the bot_config table."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT value FROM bot_config WHERE key = ?", (key,))
        result = await cursor.fetchone()
        return result['value'] if result else None

async def set_bot_config(key: str, value: str):
    """Sets a configuration value in the bot_config table."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("INSERT OR REPLACE INTO bot_config (key, value) VALUES (?, ?)", (key, value))
        await db.commit()

async def get_premium_shop_listings():
    """Fetches all current listings from the premium shop."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM premium_shop_listings")
        return await cursor.fetchall()

async def clear_and_regenerate_premium_shop(characters_data, items_data):
    """Wipes and creates a new stock for the premium shop with characters and items."""
    
    def generate_ivs(min_iv_percent, max_iv_percent):
        return generate_ivs_in_range(min_iv_percent, max_iv_percent)

    def get_char_price(iv_percentage):
        for iv_threshold, price in sorted(PREMIUM_SHOP_PRICES.items(), reverse=True):
            if iv_percentage >= iv_threshold: return price
        return PREMIUM_SHOP_PRICES.get(75, 50)

    all_listings_to_add = []
    num_character_listings = random.randint(3, 5)
    all_chars = list(characters_data.values())
    iv_requirements = [(90, 100), (85, 94.99), (80, 89.99), (80, 89.99), (75, 84.99)]
    selected_char_tiers = random.sample(iv_requirements, min(num_character_listings, len(iv_requirements)))
    
    for min_iv, max_iv in selected_char_tiers:
        character = random.choice(all_chars)
        level = random.randint(50, 100)
        iv_dict, iv_percent = generate_ivs(min_iv, max_iv)
        price = get_char_price(iv_percent)
        listing_id = ''.join(random.choices(string.ascii_uppercase + string.digits, k=5)).upper()
        
        all_listings_to_add.append({
            "listing_id": listing_id, "listing_type": "character", "price": price,
            "character_id": character['id'], "level": level, "iv_percentage": iv_percent,
            "hp_iv": iv_dict['hp_iv'], "attack_iv": iv_dict['attack_iv'], "defense_iv": iv_dict['defense_iv'],
            "sp_attack_iv": iv_dict['sp_attack_iv'], "sp_defense_iv": iv_dict['sp_defense_iv'], "speed_iv": iv_dict['speed_iv'],
            "item_id": None, "item_name": None, "item_rarity": None
        })

    num_item_listings = 5 - len(all_listings_to_add)
    if num_item_listings > 0:
        premium_items = [item for item in items_data.get('stat_boosters', {}).values() if item['rarity'] in ['Epic', 'Legendary', 'Mythic']]
        if premium_items:
            items_to_add = random.sample(premium_items, min(num_item_listings, len(premium_items)))
            for item in items_to_add:
                listing_id = ''.join(random.choices(string.ascii_uppercase + string.digits, k=5)).upper()
                all_listings_to_add.append({
                    "listing_id": listing_id, "listing_type": "item", "price": PREMIUM_ITEM_PRICES.get(item['rarity'], 100),
                    "item_id": item['id'], "item_name": item['name'], "item_rarity": item['rarity'],
                    "character_id": None, "level": None, "iv_percentage": None,
                    'hp_iv': None, 'attack_iv': None, 'defense_iv': None, 
                    'sp_attack_iv': None, 'sp_defense_iv': None, 'speed_iv': None
                })
    
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("DELETE FROM premium_shop_listings")
        if all_listings_to_add:
            sql = """
                INSERT INTO premium_shop_listings (
                    listing_id, listing_type, price, character_id, level, iv_percentage, 
                    hp_iv, attack_iv, defense_iv, sp_attack_iv, sp_defense_iv, speed_iv, 
                    item_id, item_name, item_rarity
                ) VALUES (
                    :listing_id, :listing_type, :price, :character_id, :level, :iv_percentage, 
                    :hp_iv, :attack_iv, :defense_iv, :sp_attack_iv, :sp_defense_iv, :speed_iv, 
                    :item_id, :item_name, :item_rarity
                )
            """
            await db.executemany(sql, all_listings_to_add)
        await db.commit()
    print(f"✅ Premium shop refreshed with {len(all_listings_to_add)} listings.")

async def purchase_premium_item(user_id, username, listing_id):
    """Handles the full transaction of a premium item purchase."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("BEGIN TRANSACTION"):
            player = await get_player(user_id, username)
            listing = await (await db.execute("SELECT * FROM premium_shop_listings WHERE listing_id = ? AND listing_type = 'item'", (listing_id,))).fetchone()
            
            if not listing: return "Error: Item listing not found.", None
            if player['diamonds'] < listing['price']: return "Error: Not enough diamonds.", None

            item_id_to_add = listing['item_id']
            cursor = await db.execute("SELECT id FROM player_inventory WHERE user_id = ? AND item_id = ?", (user_id, item_id_to_add))
            existing_item = await cursor.fetchone()
            if existing_item:
                await db.execute("UPDATE player_inventory SET quantity = quantity + 1 WHERE id = ?", (existing_item[0],))
            else:
                await db.execute("INSERT INTO player_inventory (user_id, item_id, quantity) VALUES (?, ?, 1)", (user_id, item_id_to_add))

            await db.execute("UPDATE players SET diamonds = diamonds - ? WHERE user_id = ?", (listing['price'], user_id))
            await db.execute("DELETE FROM premium_shop_listings WHERE listing_id = ?", (listing_id,))
        
        await db.commit()
        return "Success", dict(listing)

async def get_player(user_id: int, username: str):
    """Gets or creates a player record. Returns a dictionary-like Row object."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM players WHERE user_id = ?", (user_id,))
        player = await cursor.fetchone()
        if not player:
            now = datetime.now().isoformat()
            await db.execute("INSERT INTO players (user_id, username, created_at, updated_at) VALUES (?, ?, ?, ?)", (user_id, username, now, now))
            await db.commit()
            cursor = await db.execute("SELECT * FROM players WHERE user_id = ?", (user_id,))
            player = await cursor.fetchone()
    return player

async def get_player_team(user_id: int):
    """Fetches a player's full character data for their active battle team."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT pc.*, pt.slot FROM player_teams pt JOIN player_characters pc ON pt.character_id = pc.id WHERE pt.user_id = ? ORDER BY pt.slot LIMIT 3", (user_id,))
        return await cursor.fetchall()

async def get_all_player_characters_by_id(character_id: int):
    """Gets all instances of a specific character owned by any player."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM player_characters WHERE character_id = ?", (character_id,))
        return await cursor.fetchall()

async def update_player_balance(user_id: int, amount: int):
    """Updates a player's coin balance by a given amount (can be negative)."""
    await get_player(user_id, "Unknown")
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("UPDATE players SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
        await db.commit()

async def update_player_diamonds(user_id: int, amount: int):
    """Updates a player's diamond balance by a given amount (can be negative)."""
    await get_player(user_id, "Unknown")
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("UPDATE players SET diamonds = diamonds + ? WHERE user_id = ?", (amount, user_id))
        await db.commit()

async def set_player_collection_sort_order(user_id: int, order: str):
    """Sets the default sort order for a player's collection."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await get_player(user_id, "Unknown")
        await db.execute("UPDATE players SET collection_sort_order = ? WHERE user_id = ?", (order, user_id))
        await db.commit()

async def can_pull(user_id: int):
    """Checks if a player is off their pull cooldown."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        player = await (await db.execute("SELECT last_pull FROM players WHERE user_id = ?", (user_id,))).fetchone()
        cooldown_str = await get_bot_config('pull_cooldown')
        cooldown = int(cooldown_str) if cooldown_str else 300
        if not player or not player['last_pull']: return True, 0
        last_pull = datetime.fromisoformat(player['last_pull'])
        next_pull_time = last_pull + timedelta(seconds=cooldown)
        if datetime.now() >= next_pull_time: return True, 0
        else: return False, (next_pull_time - datetime.now()).total_seconds()

async def set_pull_cooldown(user_id: int):
    """Updates the last_pull timestamp for a player."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("UPDATE players SET last_pull = ? WHERE user_id = ?", (datetime.now().isoformat(), user_id))
        await db.commit()

async def get_character_moveset(pc_id: int):
    """Gets the saved moveset for a specific player character."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM player_character_movesets WHERE pc_id = ?", (pc_id,))
        moves_row = await cursor.fetchone()
        if moves_row: return [moves_row[f'move_{i}'] for i in range(1, 5) if moves_row[f'move_{i}']]
        return []

async def set_character_moveset(pc_id: int, moves: list):
    """Saves the moveset for a specific player character."""
    moves.extend([None] * (4 - len(moves)))
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("INSERT OR REPLACE INTO player_character_movesets (pc_id, move_1, move_2, move_3, move_4) VALUES (?, ?, ?, ?, ?)", (pc_id, moves[0], moves[1], moves[2], moves[3]))
        await db.commit()

async def purchase_premium_character(user_id, username, listing_id):
    """Handles the full transaction of a premium shop purchase."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("BEGIN TRANSACTION"):
            player = await get_player(user_id, username)
            listing = await (await db.execute("SELECT * FROM premium_shop_listings WHERE listing_id = ? AND listing_type = 'character'", (listing_id,))).fetchone()
            if not listing: return "Error: Character listing not found.", None
            if player['diamonds'] < listing['price']: return "Error: Not enough diamonds.", None
            new_char_number = player['character_count'] + 1
            await db.execute(
                """INSERT INTO player_characters (user_id, character_id, level, iv_percentage, hp_iv, attack_iv, defense_iv, sp_attack_iv, sp_defense_iv, speed_iv, player_character_number, equipped_item_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (user_id, listing['character_id'], listing['level'], listing['iv_percentage'], listing['hp_iv'], listing['attack_iv'], listing['defense_iv'], listing['sp_attack_iv'], listing['sp_defense_iv'], listing['speed_iv'], new_char_number, None)
            )
            await db.execute("UPDATE players SET diamonds = diamonds - ?, character_count = ? WHERE user_id = ?", (listing['price'], new_char_number, user_id))
            await db.execute("DELETE FROM premium_shop_listings WHERE listing_id = ?", (listing_id,))
        await db.commit()
        return "Success", dict(listing)

async def can_trade(user_id: int):
    """Checks if a player is off their trade cooldown."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        player = await (await db.execute("SELECT last_trade FROM players WHERE user_id = ?", (user_id,))).fetchone()
        if not player or not player['last_trade']: return True, 0
        last_trade_time = datetime.fromisoformat(player['last_trade'])
        next_trade_time = last_trade_time + timedelta(seconds=TRADE_COOLDOWN)
        if datetime.now() >= next_trade_time: return True, 0
        else: return False, (next_trade_time - datetime.now()).total_seconds()

async def perform_trade(sender_id: int, receiver_id: int, pc_id: int):
    """Transfers a character from sender to receiver and sets the sender's cooldown."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        async with db.execute("BEGIN TRANSACTION"):
            await get_player(sender_id, "UnknownSender")
            await get_player(receiver_id, "UnknownReceiver")
            await db.execute("UPDATE players SET character_count = character_count + 1 WHERE user_id = ?", (receiver_id,))
            cursor = await db.execute("SELECT character_count FROM players WHERE user_id = ?", (receiver_id,))
            new_char_number = (await cursor.fetchone())[0]
            await db.execute("UPDATE player_characters SET user_id = ?, player_character_number = ? WHERE id = ?", (receiver_id, new_char_number, pc_id))
            await db.execute("DELETE FROM player_teams WHERE user_id = ? AND character_id = ?", (sender_id, pc_id))
            await db.execute("UPDATE players SET character_count = character_count - 1 WHERE user_id = ?", (sender_id,))
            await db.execute("UPDATE players SET last_trade = ? WHERE user_id = ?", (datetime.now().isoformat(), sender_id))
        await db.commit()

async def grant_chat_xp(bot, user: discord.Member, characters_data: dict):
    """Grants XP to the user's selected character for chatting and handles level ups, including XP boosts."""
    now = datetime.now()
    try:
        async with aiosqlite.connect(DATABASE_PATH) as db:
            db.row_factory = aiosqlite.Row
            player_cursor = await db.execute("SELECT selected_character, last_chat_xp, xp_boost_active, xp_boost_multiplier, xp_boost_ends_at FROM players WHERE user_id = ?", (user.id,))
            player = await player_cursor.fetchone()

            if not player or not player['selected_character']: return

            if player['last_chat_xp']:
                last_xp_time = datetime.fromisoformat(player['last_chat_xp'])
                if now - last_xp_time < timedelta(seconds=CHAT_XP_COOLDOWN): return

            await db.execute("UPDATE players SET last_chat_xp = ? WHERE user_id = ?", (now.isoformat(), user.id))
            
            xp_multiplier = 1.0
            if player['xp_boost_active'] and player['xp_boost_ends_at']:
                ends_at = datetime.fromisoformat(player['xp_boost_ends_at'])
                if now < ends_at:
                    xp_multiplier = player['xp_boost_multiplier']
                else:
                    await db.execute("UPDATE players SET xp_boost_active = 0, xp_boost_multiplier = 1.0, xp_boost_ends_at = NULL WHERE user_id = ?", (user.id,))
            
            xp_to_add = int(random.randint(MIN_CHAT_XP, MAX_CHAT_XP) * xp_multiplier)
            pc = await (await db.execute("SELECT * FROM player_characters WHERE id = ?", (player['selected_character'],))).fetchone()
            
            if not pc: return

            new_xp = pc['xp'] + xp_to_add
            xp_needed = calculate_xp_needed(pc['level'])
            
            if new_xp >= xp_needed:
                new_level = pc['level'] + 1
                remaining_xp = new_xp - xp_needed
                await db.execute("UPDATE player_characters SET level = ?, xp = ? WHERE id = ?", (new_level, remaining_xp, pc['id']))
                
                character_base = get_character_by_id(pc['character_id'], characters_data) 
                level_up_embed = create_success_embed("Level Up!", f"Your **{character_base.get('name', 'Unknown')}** has reached **Level {new_level}**!")
                try:
                    await user.send(embed=level_up_embed)
                except discord.Forbidden:
                    pass
            else:
                await db.execute("UPDATE player_characters SET xp = ? WHERE id = ?", (new_xp, pc['id']))
            await db.commit()
    except Exception as e:
        print(f"Error in grant_chat_xp for user {user.id}: {e}")

async def clear_all_player_data(user_id: int):
    """Deletes every record associated with a user_id across all tables."""
    async with aiosqlite.connect(DATABASE_PATH) as db:
        async with db.execute("BEGIN TRANSACTION"):
            cursor = await db.execute("SELECT id FROM player_characters WHERE user_id = ?", (user_id,))
            character_ids = [row[0] for row in await cursor.fetchall()]
            if character_ids:
                await db.executemany("DELETE FROM player_character_movesets WHERE pc_id = ?", [(pc_id,) for pc_id in character_ids])
            await db.execute("DELETE FROM player_characters WHERE user_id = ?", (user_id,))
            await db.execute("DELETE FROM player_inventory WHERE user_id = ?", (user_id,))
            await db.execute("DELETE FROM player_teams WHERE user_id = ?", (user_id,))
            await db.execute("DELETE FROM battle_history WHERE user_id = ?", (user_id,))
            await db.execute("DELETE FROM players WHERE user_id = ?", (user_id,))
        await db.commit()

