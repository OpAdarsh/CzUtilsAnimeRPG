"""
Battle Log Formatter - Provides clean, user-friendly battle logging
"""

class BattleLogFormatter:
    """Formats battle events into clean, organized messages with emojis and structure."""
    
    # Emoji mappings for different battle events
    EMOJIS = {
        # Actions
        'attack': '⚔️',
        'critical': '💥',
        'miss': '❌',
        'faint': '☠️',
        'send_out': '➡️',
        'switch': '🔄',
        
        # Status effects
        'burn': '🔥',
        'poison': '🧪',
        'paralysis': '⚡',
        'sleep': '💤',
        'confusion': '😵',
        'freeze': '🧊',
        'recoil': '💥',
        
        # Stats and effects
        'heal': '💚',
        'buff': '📈',
        'debuff': '📉',
        'ability': '✨',
        'item': '🎒',
        
        # Battle flow
        'turn_start': '🔸',
        'turn_end': '🔹',
        'warning': '⚠️',
        'info': 'ℹ️',
        'victory': '🏆',
        'pp_out': '🔴'
    }
    
    @classmethod
    def format_attack(cls, trainer_name, character_name, move_name, damage, hit_count=1, is_critical=False, is_miss=False):
        """Format an attack line in the requested style."""
        if is_miss:
            return f"{cls.EMOJIS['miss']} {character_name}'s {move_name} missed!"
        
        base_msg = f"{cls.EMOJIS['attack']} {character_name} used **{move_name}**!"
        
        details = []
        if damage > 0:
            details.append(f"Dealt **{damage}** damage")
        if is_critical:
            details.append(f"{cls.EMOJIS['critical']} Critical Hit!")
        if hit_count > 1:
            details.append(f"Hit {hit_count} times!")
            
        if details:
            base_msg += f" ({', '.join(details)})"
            
        return base_msg
    
    @classmethod
    def format_status_inflicted(cls, trainer_name, character_name, status):
        """Format status effect infliction."""
        emoji = cls.EMOJIS.get(status.lower(), '🔸')
        status_names = {
            'burn': 'burned', 'poison': 'poisoned', 'paralysis': 'paralyzed',
            'sleep': 'put to sleep', 'confusion': 'confused', 'freeze': 'frozen'
        }
        status_text = status_names.get(status.lower(), status)
        return f"{emoji} **{character_name}** is now {status_text}!"
    
    @classmethod
    def format_status_damage(cls, trainer_name, character_name, status, damage):
        """Format damage from status effects."""
        emoji = cls.EMOJIS.get(status.lower(), '🔸')
        return f"{emoji} **{character_name}** is hurt by its {status}, taking {damage} damage."
    
    @classmethod
    def format_status_recovery(cls, trainer_name, character_name, status):
        """Format recovery from status effects."""
        return f"{cls.EMOJIS['heal']} **{character_name}** is no longer {status}!"
    
    @classmethod
    def format_healing(cls, trainer_name, character_name, amount, source=""):
        """Format healing messages."""
        source_text = f" from {source}" if source else ""
        return f"{cls.EMOJIS['heal']} **{character_name}** recovered **{amount}** HP{source_text}!"
    
    @classmethod
    def format_stat_change(cls, trainer_name, character_name, stat, stages, is_buff=True):
        """Format stat changes (buffs/debuffs)."""
        emoji = cls.EMOJIS['buff'] if is_buff else cls.EMOJIS['debuff']
        
        stat_names = {
            'attack': 'Attack', 'defense': 'Defense', 'sp_attack': 'Sp. Atk',
            'sp_defense': 'Sp. Def', 'speed': 'Speed', 'accuracy': 'Accuracy', 'evasion': 'Evasion'
        }
        stat_display = stat_names.get(stat.lower(), stat.title())
        
        direction_text = "rose" if is_buff else "fell"
        
        return f"{emoji} **{character_name}**'s {stat_display} {direction_text}!"
    
    @classmethod
    def format_ability_activation(cls, trainer_name, character_name, ability_name, effect_description=""):
        """Format ability activations."""
        effect_text = f": {effect_description}" if effect_description else "!"
        return f"{cls.EMOJIS['ability']} **[{character_name}]**'s **{ability_name}** activated{effect_text}"
    
    @classmethod
    def format_faint(cls, trainer_name, character_name):
        """Format character fainting in requested style."""
        return f"{cls.EMOJIS['faint']} **{character_name}** was defeated!"
    
    @classmethod
    def format_send_out(cls, trainer_name, character_name):
        """Format sending out a character."""
        return f"{cls.EMOJIS['send_out']} **{trainer_name}** sent out **{character_name}**!"
    
    @classmethod
    def format_switch(cls, trainer_name, character_name):
        """Format switching characters."""
        return f"{cls.EMOJIS['switch']} **{trainer_name}** switched to **{character_name}**!"
    
    @classmethod
    def format_pp_depletion(cls, trainer_name, character_name, move_name):
        """Format PP depletion messages."""
        return f"{cls.EMOJIS['pp_out']} **{character_name}** has no PP left for **{move_name}**!"
    
    @classmethod
    def format_turn_separator(cls, turn_number):
        """Format turn separators in requested style."""
        return f"--- Turn {turn_number} ---"
    
    @classmethod
    def format_warning(cls, message):
        """Format warning messages."""
        return f"{cls.EMOJIS['warning']} {message}"
    
    @classmethod
    def format_info(cls, message):
        """Format informational messages."""
        return f"{cls.EMOJIS['info']} {message}"
    
    @classmethod
    def format_victory(cls, winner_name):
        """Format victory message."""
        return f"{cls.EMOJIS['victory']} **{winner_name}** wins the battle!"
    
    @classmethod
    def format_battle_start(cls, player1_name, char1_name, player2_name, char2_name):
        """Format battle start message."""
        return [
            f"{cls.EMOJIS['send_out']} **{player1_name}** sent out **{char1_name}**!",
            f"{cls.EMOJIS['send_out']} **{player2_name}** sent out **{char2_name}**!"
        ]
    
    @classmethod
    def clean_log(cls, log_entries, max_entries=15):
        """Clean and organize log entries, keeping only the most recent important ones."""
        if len(log_entries) <= max_entries:
            return log_entries
        
        priority_keywords = ['was defeated', 'wins the battle', 'sent out', 'Critical Hit', 'activated', '--- Turn ']
        
        recent_entries = log_entries[-5:]
        
        important_entries = []
        for entry in log_entries[:-5]:
            if any(keyword in entry for keyword in priority_keywords):
                important_entries.append(entry)
        
        combined = important_entries + recent_entries
        return combined[-max_entries:]
    
    @classmethod
    def group_similar_events(cls, log_entries):
        """Group similar events to reduce spam (e.g., multiple status damage)."""
        if not log_entries:
            return log_entries
        
        grouped = []
        i = 0
        while i < len(log_entries):
            current = log_entries[i]
            
            if "took" in current and "damage from" in current:
                similar_count = 1
                j = i + 1
                while j < len(log_entries) and similar_count < 3:
                    if "took" in log_entries[j] and "damage from" in log_entries[j]:
                        if log_entries[j].split(" took")[0] == current.split(" took")[0]:
                            similar_count += 1
                            j += 1
                        else:
                            break
                    else:
                        break
                
                if similar_count > 1:
                    character = current.split(" took")[0].split()[-1]
                    status = current.split("damage from ")[1].rstrip("!")
                    grouped.append(f"{cls.EMOJIS.get(status.lower(), '🔸')} {character} continues taking damage from {status}...")
                    i = j
                else:
                    grouped.append(current)
                    i += 1
            else:
                grouped.append(current)
                i += 1
        
        return grouped
