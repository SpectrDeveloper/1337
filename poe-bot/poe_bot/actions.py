"""Дії з інтерфейсу: кліки, клавіатура, очікування.

Потрібні залежності: pyautogui.
"""

import time

import pyautogui


def click(x, y, button="left"):
    """Клік по точці (x, y) екранної координати."""
    pyautogui.click(x, y, button=button)


def press(key):
    """Натиснення клавіші (например, 'space')."""
    pyautogui.press(key)


def hotkey(*keys):
    """Натиснути комбінацію клавіш (наприклад, hotkey('ctrl', 'f'))."""
    if len(keys) == 1:
        pyautogui.press(keys[0])
    elif keys:
        pyautogui.hotkey(*keys)


def typewrite(text):
    """Введення тексту в поточне поле."""
    pyautogui.typewrite(text)


def wait(seconds):
    """Пауза на заданий час."""
    time.sleep(seconds)


def mouse_down(button="left"):
    """Натиснути кнопку миші."""
    pyautogui.mouseDown(button=button)


def mouse_move_to(x, y, duration=0.2):
    """Перемістити курсор до (x, y)."""
    pyautogui.moveTo(x, y, duration=duration)


def mouse_position():
    """Повернути поточну позицію курсора (x, y)."""
    return pyautogui.position()


def mouse_up(button="left"):
    """Відпустити кнопку миші."""
    pyautogui.mouseUp(button=button)


def drag(x1, y1, x2, y2, duration=0.3):
    """Перетягнути предмет з (x1, y1) до (x2, y2)."""
    mouse_down()
    mouse_move_to(x2, y2, duration=duration)
    mouse_up()
