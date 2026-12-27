"""Збір координат предметів зі скріншотів-шаблонів.

Запускається з кореня poe-bot:

    python -m poe_bot.calibrate

Для кожного PNG у папці templates/ знаходить зразок на поточному
екрані (через cv2.matchTemplate) і виводить JSON розкладу:

    {
      "Scroll of Wisdom": {"type": "point", "x": 640, "y": 360},
      ...
    }

Цей JSON можна вставити в config.json у розділ "elements".
"""

import argparse
import glob
import json
import os
import time

from . import detect, screen


def find_center(path, timeout=10.0, threshold=0.8):
    """Шукає зразок у path на екрані. Повертає центр (x, y) або
    викликає TimeoutError."""
    template = detect.load_template(path)
    deadline = time.time() + timeout
    while time.time() < deadline:
        frame = screen.capture_gray()
        center = detect.find_template(frame, template, threshold=threshold)
        if center is not None:
            return center
        time.sleep(0.2)
    raise TimeoutError("Зразок не знайдено: %s" % path)


def calibrate(templates_dir="templates", threshold=0.8):
    """Для кожного PNG у templates_dir повертає схему point-елементів."""
    results = {}
    paths = sorted(glob.glob(os.path.join(templates_dir, "*.png")))
    for path in paths:
        name = os.path.splitext(os.path.basename(path))[0]
        x, y = find_center(path, threshold=threshold)
        results[name] = {"type": "point", "x": int(x), "y": int(y)}
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description="Calibrate item positions")
    parser.add_argument("--templates", default="templates",
                        help="Папка з шаблонами (за замовчуванням templates)")
    args = parser.parse_args(argv)
    results = calibrate(args.templates)
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
