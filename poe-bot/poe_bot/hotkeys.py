"""Глобальні гарячі клавіші (працюють навіть коли вікно гри активне).

Потрібна залежність: keyboard (pip install keyboard).

Приклад:
    hk = HotkeyManager()
    hk.bind("start", "f9", on_start)
    hk.bind("stop", "f10", on_stop)
    ...
    hk.unbind_all()
"""

import keyboard


class HotkeyManager:
    """Прив'язує комбінації клавіш до дій і коректно їх знімає."""

    def __init__(self):
        self._handles = {}
        self.combos = {}

    def bind(self, action, combo, callback):
        """Прив'язати combo (наприклад, 'f9', 'ctrl+shift+s') до callback.

        Повертає True, якщо вдалося. Попередня прив'язка для цієї дії
        знімається автоматично.
        """
        self.unbind(action)
        combo = (combo or "").strip().lower()
        if not combo:
            return False
        try:
            handle = keyboard.add_hotkey(combo, callback)
        except Exception:
            return False
        self._handles[action] = handle
        self.combos[action] = combo
        return True

    def unbind(self, action):
        """Зняти прив'язку для дії."""
        handle = self._handles.pop(action, None)
        self.combos.pop(action, None)
        if handle is not None:
            try:
                keyboard.remove_hotkey(handle)
            except Exception:
                pass

    def unbind_all(self):
        """Зняти всі прив'язки, зроблені цим менеджером."""
        for action in list(self._handles):
            self.unbind(action)
