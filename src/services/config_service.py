import json
import os
from typing import Any, Dict, List


class ConfigService:
    def __init__(self, config_path: str):
        self.config_path = config_path
        self._config: Dict[str, Any] = {}
        self.reload()

    def reload(self):
        if not os.path.exists(self.config_path):
            raise FileNotFoundError(f"Config file not found: {self.config_path}")
        with open(self.config_path, 'r', encoding='utf-8') as f:
            self._config = json.load(f)

    def save(self):
        # Persist current in-memory config to disk
        os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
        with open(self.config_path, 'w', encoding='utf-8') as f:
            json.dump(self._config, f, ensure_ascii=False, indent=2)

    def set_guild_values(self, guild_id: int, updates: Dict[str, Any]):
        # Update per-guild override values and persist
        if 'default' not in self._config:
            self._config['default'] = {}
        if 'guilds' not in self._config:
            self._config['guilds'] = {}
        gid = str(guild_id)
        g = self._config['guilds'].get(gid) or {}
        g.update(updates)
        self._config['guilds'][gid] = g
        self.save()

    def set_guild_questions(self, guild_id: int, questions: List[Dict[str, Any]]):
        # Normalize to at most 5 valid questions and persist
        norm_questions: List[Dict[str, Any]] = []
        for q in (questions or [])[:5]:
            label = str(q.get('label', '')).strip()
            if not label:
                continue
            style = str(q.get('style', 'short')).lower()
            style = 'paragraph' if style == 'paragraph' else 'short'
            required = bool(q.get('required', False))
            norm_questions.append({'label': label, 'style': style, 'required': required})
        self.set_guild_values(guild_id, {'questions': norm_questions})

    def get_guild_config(self, guild_id: int) -> Dict[str, Any]:
        data = self._config or {}
        default = data.get('default', {})
        guilds = data.get('guilds', {})
        g = guilds.get(str(guild_id), {})
        # Merge default -> guild override
        merged = {**default, **g}
        # Normalize questions
        questions = merged.get('questions', [])
        norm_questions = []
        # Discord modals support up to 5 text inputs
        for q in questions[:5]:
            label = str(q.get('label', '')).strip()
            if not label:
                continue
            style = str(q.get('style', 'short')).lower()
            style = 'paragraph' if style == 'paragraph' else 'short'
            required = bool(q.get('required', False))
            norm_questions.append({
                'label': label,
                'style': style,
                'required': required
            })
        merged['questions'] = norm_questions
        return merged
