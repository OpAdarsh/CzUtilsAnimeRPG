import discord
from datetime import datetime
from utils.helpers import format_number, get_rarity_color, get_character_by_id, calculate_character_stats, calculate_xp_needed, ITEMS_BY_ID

def create_move_info_embed(move_data, character_name):
    """Creates a professional embed for displaying move information."""
    
    move_type = move_data.get('type', 'Normal')
    type_emoji = {'Physical': '⚔️', 'Special': '✨'}.get(move_type, '❓')
    
    embed = discord.Embed(
        title=f"{type_emoji} {move_data.get('name', 'Unknown Move')}",
        description=f"_{move_data.get('description', 'No description available.')}_",
        color=0x2ecc71 if move_type == 'Physical' else 0x3498db
    )
    
    embed.add_field(name="Power", value=f"**{move_data.get('power', '—')}**", inline=True)
    embed.add_field(name="Accuracy", value=f"**{move_data.get('accuracy', '—')}%**", inline=True)
    embed.add_field(name="Unlock Level", value=f"**Lv. {move_data.get('level_required', 1)}**", inline=True)
    
    embed.set_footer(text=f"Learned by: {character_name}")
    
    return embed

def create_pull_embed(character, rarity, coins_earned, level, iv_percentage, individual_ivs):
    """Create embed for character pull results"""
    color = get_rarity_color(rarity)
    embed = discord.Embed(
        title=f"Pulled a Level {level} {character.get('name', 'Unknown')}!",
        color=color
    )

    final_stats = calculate_character_stats(character, level, individual_ivs, equipped_item_id=None)

    stats_text = (
        f"**HP:** {final_stats['hp']} ({individual_ivs.get('hp_iv', 0)}/31)\n"
        f"**ATK:** {final_stats['atk']} ({individual_ivs.get('attack_iv', 0)}/31)\n"
        f"**DEF:** {final_stats['def']} ({individual_ivs.get('defense_iv', 0)}/31)\n"
        f"**SP.ATK:** {final_stats['sp_atk']} ({individual_ivs.get('sp_attack_iv', 0)}/31)\n"
        f"**SP.DEF:** {final_stats['sp_def']} ({individual_ivs.get('sp_defense_iv', 0)}/31)\n"
        f"**SPD:** {final_stats['spd']} ({individual_ivs.get('speed_iv', 0)}/31)"
    )
    
    embed.add_field(
        name=f"Stats (Total IV: {iv_percentage:.2f}%)",
        value=stats_text,
        inline=False
    )

    image_url = character.get('image_url')
    if image_url and isinstance(image_url, str) and image_url.startswith('http'):
        embed.set_image(url=image_url)
    
    return embed

def create_error_embed(title, description):
    """Create standardized error embed"""
    return discord.Embed(title=f"❌ {title}", description=description, color=0xe74c3c)

def create_success_embed(title, description):
    """Create standardized success embed"""
    return discord.Embed(title=f"✅ {title}", description=description, color=0x2ecc71)

def create_purchase_embed(item, quantity, total_cost, rewards=None):
    """Create purchase confirmation embed"""
    embed = discord.Embed(
        title="Purchase Successful!",
        description=f"You bought **{quantity}x {item['name']}** for **{format_number(total_cost)}** coins.",
        color=0x2ecc71
    )
    if rewards:
        reward_text = "\n".join([f"• {r['name']} ({r['rarity']})" for r in rewards])
        embed.add_field(name="🎁 Item Box Rewards", value=reward_text, inline=False)
    embed.set_footer(text="Items have been added to your inventory!")
    return embed

def create_character_info_embed(character, level, current_xp, xp_needed, iv_percentage, individual_ivs, equipped_item_id, abilities_data, character_id=None):
    """Create detailed character information embed for a player's specific character."""
    rarity = character.get('Rarity', 'Common')
    color = get_rarity_color(rarity)
    
    embed = discord.Embed(
        title=f"#{character.get('id')} {character.get('name', 'Unknown')}",
        description=f"**{rarity}** • Level {level} • **{iv_percentage:.2f}%** IV",
        color=color
    )

    stats = calculate_character_stats(character, level, individual_ivs, equipped_item_id)
    
    # --- FIX: Group stats into two fields for better mobile layout ---
    physical_stats_value = (
        f"**HP:** {stats['hp']} `({individual_ivs.get('hp_iv', 0)}/31)`\n"
        f"**ATK:** {stats['atk']} `({individual_ivs.get('attack_iv', 0)}/31)`\n"
        f"**DEF:** {stats['def']} `({individual_ivs.get('defense_iv', 0)}/31)`"
    )
    embed.add_field(name="Physical Stats", value=physical_stats_value, inline=True)

    special_stats_value = (
        f"**SP.ATK:** {stats['sp_atk']} `({individual_ivs.get('sp_attack_iv', 0)}/31)`\n"
        f"**SP.DEF:** {stats['sp_def']} `({individual_ivs.get('sp_defense_iv', 0)}/31)`\n"
        f"**SPD:** {stats['spd']} `({individual_ivs.get('speed_iv', 0)}/31)`"
    )
    embed.add_field(name="Special & Speed", value=special_stats_value, inline=True)
    
    xp_bar = '🟩' * int((current_xp/xp_needed)*10) + '⬛' * (10 - int((current_xp/xp_needed)*10)) if xp_needed > 0 else '🟩' * 10
    embed.add_field(name="Experience", value=f"{xp_bar}\n{format_number(current_xp)} / {format_number(xp_needed)} XP", inline=False)
    
    ability_text = character.get('Ability')
    if ability_text:
        embed.add_field(name="Ability", value=ability_text, inline=False)

    if equipped_item_id:
        item = ITEMS_BY_ID.get(equipped_item_id)
        if item:
            stat = item.get('stat', 'Stat').upper()
            value = item.get('value', 0)
            embed.add_field(
                name="Equipped Item",
                value=f"• **{item['name']}** (+{value}% {stat})",
                inline=False
            )

    image_url = character.get('image_url')
    if image_url and isinstance(image_url, str) and image_url.startswith('http'):
        embed.set_image(url=image_url)

    return embed

def create_base_character_info_embed(character, abilities_data):
    """Create a stat card showing the character's raw base stats from the JSON."""
    rarity = character.get('Rarity', 'Common')
    color = get_rarity_color(rarity)
    embed = discord.Embed(
        title=f"#{character.get('id')} {character.get('name', 'Unknown')}",
        description=f"**{rarity}** • Total Base Stats: **{character.get('BaseStats', 'N/A')}**",
        color=color
    )

    # --- FIX: Group stats into two fields for better mobile layout ---
    physical_stats_value = (
        f"**HP:** {character.get('HP', 0)}\n"
        f"**ATK:** {character.get('ATK', 0)}\n"
        f"**DEF:** {character.get('DEF', 0)}"
    )
    embed.add_field(name="Base Physical Stats", value=physical_stats_value, inline=True)

    special_stats_value = (
        f"**SP.ATK:** {character.get('SP_ATK', 0)}\n"
        f"**SP.DEF:** {character.get('SP_DEF', 0)}\n"
        f"**SPD:** {character.get('SPD', 0)}"
    )
    embed.add_field(name="Base Special & Speed", value=special_stats_value, inline=True)


    ability_text = character.get('Ability')
    if ability_text:
        embed.add_field(name="Ability", value=ability_text, inline=False)
    
    image_url = character.get('image_url')
    if image_url and isinstance(image_url, str) and image_url.startswith('http'):
        embed.set_image(url=image_url)
    
    return embed

def create_profile_embed(user, player_data, char_count, rank_info):
    """Creates a simplified, clean player profile embed."""
    embed = discord.Embed(title=f"👤 {user.display_name}'s Profile", color=0x9b59b6)
    embed.set_thumbnail(url=user.display_avatar.url)

    embed.add_field(name="Total Characters", value=str(char_count), inline=True)
    
    rank_display = f"{rank_info['icon']} {rank_info['name']}\n{format_number(player_data['rank_points'])} RP"
    embed.add_field(name="🏆 Rank", value=rank_display, inline=True)
    
    created_at_val = player_data['created_at']
    if isinstance(created_at_val, str):
        try: 
            created_at = datetime.fromisoformat(created_at_val)
        except (ValueError, TypeError): 
            created_at = datetime.now()
    else: 
        created_at = datetime.now()

    embed.add_field(name="📅 Joined", value=created_at.strftime("%B %d, %Y"), inline=False)
    
    return embed

def create_help_embed():
    """Create main help embed for the button-based help system."""
    embed = discord.Embed(
        title="CZutils",
        description="Welcome to the ultimate anime character collection game!\nUse the buttons below to explore command categories.",
        color=0x3498db
    )
    embed.add_field(
        name="Quick Start",
        value="• Use `!pull` to get your first character\n"
              "• Use `!select <id>` to set your active character\n"
              "• Use `!shop` to buy items and upgrades",
        inline=False
    )
    return embed

def create_battle_embed(player1, player2, log, title="⚔️ BATTLE ⚔️", color=0x9b59b6):
    """Creates a standardized battle embed with status and stat stage display."""
    embed = discord.Embed(title=title, color=color)
    
    p1_char, p2_char = player1.active_character, player2.active_character

    def get_character_field_value(c):
        if c.max_hp <= 0: hp_bar = '🟥' * 10
        else:
            current_hp_display = max(0, c.current_hp)
            filled_percentage = current_hp_display / c.max_hp
            filled_blocks = int(filled_percentage * 10)
            hp_bar = '🟩' * filled_blocks + '🟥' * (10 - filled_blocks)
        
        value = f"{hp_bar} {max(0, c.current_hp)}/{c.max_hp}"

        status_parts = []
        status_emoji_map = {'burn': '🔥', 'poison': '🧪', 'paralyze': '⚡', 'sleep': '💤', 'freeze': '🧊'}
        if c.status_condition:
            emoji = status_emoji_map.get(c.status_condition, '❗')
            status_parts.append(f"[{emoji}]")

        stage_map = {'attack': 'ATK', 'defense': 'DEF', 'sp_attack': 'SP.A', 'sp_defense': 'SP.D', 'speed': 'SPD'}
        for stat, stage in c.stat_stages.items():
            if stage > 0:
                status_parts.append(f"{stage_map.get(stat, '')}↑{stage}")
            elif stage < 0:
                status_parts.append(f"{stage_map.get(stat, '')}↓{abs(stage)}")
        
        if status_parts:
            value += f"\n`{' '.join(status_parts)}`"
            
        return value

    p1_name = player1.member.display_name if hasattr(player1.member, 'display_name') else str(player1.member)
    p2_name = player2.member.display_name if hasattr(player2.member, 'display_name') else str(player2.member)
    
    embed.add_field(
        name=f"{p1_name}'s {p1_char.name} (Lv. {p1_char.level})",
        value=get_character_field_value(p1_char),
        inline=True
    )
    embed.add_field(
        name=f"{p2_name}'s {p2_char.name} (Lv. {p2_char.level})",
        value=get_character_field_value(p2_char),
        inline=True
    )

    log_text = "\n".join(log[-8:])
    embed.add_field(
        name="📜 Battle Log",
        value=f"```\n{log_text}\n```" if log_text else "```\nThe battle is starting!\n```",
        inline=False
    )
    return embed

def create_matchup_embed(player1, player2):
    """Creates a generic embed showing the teams before a battle."""
    embed = discord.Embed(title="⚔️ Battle Matchup ⚔️", color=0x3498db)
    
    p1_name = player1.member.display_name if hasattr(player1.member, 'display_name') else str(player1.member)
    p2_name = player2.member.display_name if hasattr(player2.member, 'display_name') else str(player2.member)

    player1_team_text = "\n".join([f"• Lvl {c.level} {c.name}" for c in player1.team])
    embed.add_field(name=f"{p1_name}'s Team", value=player1_team_text, inline=True)
    
    player2_team_text = "\n".join([f"• Lvl {c.level} {c.name}" for c in player2.team])
    embed.add_field(name=f"{p2_name}'s Team", value=player2_team_text, inline=True)
    
    embed.set_footer(text="The battle will begin shortly...")
    return embed

