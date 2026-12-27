"""Завантаження та збереження конфігурації бота (JSON)."""

import json


DEFAULT_HOTKEYS = {"start": "f9", "stop": "f10", "pause": "f11"}
DEFAULT_UI = {"loop_delay": 1.0, "topmost": True, "minimize_on_start": True}


class Config:
    """Тривалі, складені з конфігураційного файлу.

    Атрибути:
      game_window   -- заголовок вікна гри (не використовується, але зберігається)
      threshold     -- поріг схожості шаблону (0..1)
      elements      -- схема елементів UI
      items         -- список назв предметів (для колекції)
      routines      -- список руотин (name -> steps)
      hotkeys       -- гарячі клавіші інтерфейсу: start / stop / pause
      ui            -- налаштування інтерфейсу: loop_delay, topmost
    """

    def __init__(self, data):
        self.data = data
        self.game_window = data.get("game_window", "")
        self.threshold = float(data.get("match_threshold", 0.8))
        self.elements = data.get("elements", {}) or {}
        self.items = data.get("items", []) or []
        self.routines = data.get("routines", []) or []

        hotkeys = dict(DEFAULT_HOTKEYS)
        hotkeys.update(data.get("hotkeys") or {})
        self.hotkeys = hotkeys

        ui = dict(DEFAULT_UI)
        ui.update(data.get("ui") or {})
        self.ui = ui

    @classmethod
    def load(cls, path):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return cls(data)


def save_data(path, data):
    """Записує словник у JSON-файл (UTF-8, з відступами)."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
