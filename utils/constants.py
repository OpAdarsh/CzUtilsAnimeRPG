# Database configuration
DATABASE_PATH = "anime_rpg.db"
MARKET_DB_PATH = "db_market.db"

# Default bot settings
DEFAULT_PULL_COOLDOWN = 300  # 5 minutes in seconds
DEFAULT_STARTING_BALANCE = 1000

# -- PULLING AND IV CONFIG --

# Pull rates (percentages)
PULL_RATES = {
    'Common': 49.55,  # Increased
    'Rare': 32.9,   # Increased
    'Epic': 16.9,
    'Legendary': 0.5,   # Decreased
    'Mythic': 0.1,    # Decreased
    'Divine': 0.05   # Significantly Decreased
}

# Coin rewards for pulls
PULL_COIN_REWARDS = {
    'Common': 0,
    'Rare': 2,
    'Epic': 2,
    'Legendary': 3,
    'Mythic': 5,
    'Divine': 10
}

# IV generation tiers. Key is the CUMULATIVE chance.
# The default (unlisted) chance is for a character with 5-19% IVs.
IV_TIERS = [
    # TIER NAME: CHANCE, (MIN_IV, MAX_IV)
    {'name': 'God Tier',      'chance': 0.1,  'range': (97.0, 100.0)},
    {'name': 'Mythic',        'chance': 0.5,  'range': (94.0, 96.99)},
    {'name': 'Excellent',     'chance': 0.8,  'range': (91.0, 93.99)},
    {'name': 'Great',         'chance': 1.0,  'range': (88.0, 90.99)},
    {'name': 'Good',          'chance': 3.0,  'range': (84.0, 87.99)},
    {'name': 'Above Average', 'chance': 10.0, 'range': (79.0, 83.99)},
    {'name': 'Average',       'chance': 49.6, 'range': (49.0, 78.99)},
    {'name': 'Below Average', 'chance': 30.0, 'range': (10.0, 48.99)},
    {'name': 'Common',        'chance': 5.0,  'range': (1.0, 9.99)},
]

# -- GAMEPLAY MECHANICS --

# Level scaling
XP_PER_LEVEL_BASE = 100

# Chat XP settings
CHAT_XP_COOLDOWN = 5  # seconds between XP gains
MIN_CHAT_XP = 10
MAX_CHAT_XP = 25

# Trade settings
TRADE_COOLDOWN = 86400 # 24 hours in seconds

# -- PREMIUM SHOP CONFIG --

# Diamond prices for characters based on IV percentage.
# The system checks from highest to lowest.
PREMIUM_SHOP_PRICES = {
    95: 300,  # Price for characters with 95%+ IV
    90: 250,  # Price for characters with 90-94.99% IV
    85: 180,  # Price for characters with 85-89.99% IV
    80: 120,   # Price for characters with 80-84.99% IV
    75: 50    # Price for characters with 75-79.99% IV
}

# Diamond prices for items in the premium store
PREMIUM_ITEM_PRICES = {
    # Rarity: Price in Diamonds
    'Epic': 75,
    'Mythic': 125,
    'Legendary': 200
}


# -- EMBED AND DISPLAY SETTINGS --

# Embed colors used across the bot
RARITY_COLORS = {
    'Common': 0x95a5a6,
    'Rare': 0x2ecc71,
    'Epic': 0x9b59b6,
    'Legendary': 0xf1c40f,
    'Mythic': 0xe74c3c,
    'Divine': 0x3498db
}

# Rarity emojis for display
RARITY_EMOJIS = {
    'Common': '⚪',
    'Rare': '🟢',
    'Epic': '🟣',
    'Legendary': '🟡',
    'Mythic': '🔴',
    'Divine': '🌟'
}

# Status emojis for embeds
STATUS_EMOJIS = {
    'SUCCESS': '✅',
    'ERROR': '❌',
}

