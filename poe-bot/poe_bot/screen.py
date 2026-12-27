"""Захоплення скриншотів гри.

Потрібні залежності: mss (замість pyautogui для скріншотів) + numpy + opencv-python.

Після заміни на mss скріншоти працюють на Python 3.15, де pyscreeze/Pillow
для pyautogui.screenshot() не підходять.
"""

import cv2
import numpy as np
import mss


def capture_bgr():
    """Повертає поточний скриншот усього екрану як BGR numpy-масив."""
    with mss.mss() as sct:
        # monitors[0] — весь віртуальний екран (все монітори разом)
        monitor = sct.monitors[0]
        shot = sct.grab(monitor)
    return np.array(shot)[:, :, :3]  # BGRA -> BGR


def capture_gray():
    """Завантажує поточний скриншот екрану і повертає його як grayscale numpy-массив."""
    frame = capture_bgr()
    if frame.ndim == 3:
        frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return frame
