"""Робота з вікнами Windows: перевірка та активація вікна гри.

Використовує ctypes (без додаткових залежностей). Призначено для Windows;
на інших ОС функції можуть кидати винятки — виклики обгорнуті в try/except.
"""

import ctypes
import time
from ctypes import wintypes

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

SW_RESTORE = 9
SW_MINIMIZE = 6
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002
_EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _window_title(hwnd):
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def get_foreground_title():
    """Заголовок активного (foreground) вікна."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ""
    return _window_title(hwnd)


def find_window(title_part):
    """Знаходить перше видиме вікно, заголовок якого містить title_part
    (без урахування регістру). Повертає HWND або None."""
    title_part = (title_part or "").strip().lower()
    if not title_part:
        return None
    found = []

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        if title_part in _window_title(hwnd).lower():
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(_EnumWindowsProc(callback), 0)
    return found[0] if found else None


def is_foreground(title_part):
    """Чи активне зараз вікно, заголовок якого містить title_part."""
    title_part = (title_part or "").strip().lower()
    if not title_part:
        return True
    return title_part in get_foreground_title().lower()


def _set_foreground(hwnd):
    """Одна спроба зробити вікно активним (кілька відомих прийомів)."""
    try:
        user32.ShowWindow(hwnd, SW_RESTORE)
    except Exception:
        pass
    # Прийом 1: імітувати натискання Alt, щоб Windows дозволила зміну фокусу
    try:
        user32.keybd_event(VK_MENU, 0, 0, 0)
        user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    except Exception:
        pass
    try:
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    if is_foreground(_window_title(hwnd)):
        return True
    # Прийом 2: приєднатися до потоку активного вікна
    try:
        fg = user32.GetForegroundWindow()
        cur_thread = kernel32.GetCurrentThreadId()
        fg_thread = user32.GetWindowThreadProcessId(fg, None)
        if fg_thread and fg_thread != cur_thread:
            user32.AttachThreadInput(cur_thread, fg_thread, True)
            try:
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
            finally:
                user32.AttachThreadInput(cur_thread, fg_thread, False)
    except Exception:
        pass
    if is_foreground(_window_title(hwnd)):
        return True
    # Прийом 3: згорнути й відновити вікно
    try:
        user32.ShowWindow(hwnd, SW_MINIMIZE)
        time.sleep(0.05)
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    return is_foreground(_window_title(hwnd))


def focus_window(title_part, wait=0.6):
    """Відновлює (якщо згорнуте) та активує вікно гри.

    Повертає True, якщо вікно знайдено і воно стало активним.
    """
    hwnd = find_window(title_part)
    if not hwnd:
        return False
    if is_foreground(title_part):
        return True
    deadline = time.time() + max(0.0, wait)
    while True:
        if _set_foreground(hwnd):
            return True
        if time.time() >= deadline:
            return is_foreground(title_part)
        time.sleep(0.1)
