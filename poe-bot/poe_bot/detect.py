"""Пошук елементів UI за шаблонами.

Елементи можуть бути:
- template  — знаходимо зразком (cv2.matchTemplate, схожість >= threshold);
- point     — точка з координатами (x, y) усього екрану.

Шаблони можуть бути збережені як скріншот із білим тлом (елемент у кутку):
load_template() автоматично обрізає такі поля (crop_template), тому
порівнюється лише сам елемент.

Додаткові можливості шаблонів (усі необов'язкові):
- crop        — [x0, y0, x1, y1] у координатах уже обрізаного шаблону:
                порівнювати лише цю частину (наприклад, рядок тексту без
                рамки, яка змінює колір у вибраному/невибраному стані);
- preprocess  — підготовка зображення перед порівнянням:
                  "red"  — «червоність»: clip(R - max(G, B), 0, 255);
                           сірі/білі/сині пікселі стають 0, лишається тільки
                           червоний текст (наприклад, «XVI» на іконках карт);
                  "warm" — «теплість»: clip(R - G, 0, 255);
                           виділяє золотисто-жовті/помаранчеві написи
                           (наприклад, цифри на підвкладках);
                None/відсутнє — звичайний grayscale;
- region      — [x0, y0, x1, y1] у координатах усього екрана: шукати зразок
                лише в цьому вікні (швидше і менше хибних збігів).

Функції нижче працюють із BGR-кадрами (скріншот екрана) або вже
підготовленими одноканальними зображеннями.
"""

import cv2
import numpy as np

WHITE_LEVEL = 235
WINDOW_PADDING = 1

PREPROCESS_MODES = (None, "", "gray", "red", "warm")


def crop_template(img, white_level=WHITE_LEVEL, min_component_ratio=0.05):
    """Обрізає зайве майже біле тло навколо елемента-зразка.

    Знаходить зв'язні області не-білих пікселів, відкидає дрібні сторонні
    пікселі/позначки (менші за min_component_ratio від найбільшої області)
    і повертає прямокутник навколо решти елементів (+1 px відступу).
    Якщо тла немає — повертає зображення без змін.
    """
    if img is None:
        return None
    if img.ndim == 3:
        mask = np.any(img < white_level, axis=2).astype(np.uint8)
    else:
        mask = (img < white_level).astype(np.uint8)
    if int(mask.sum()) == 0:
        return img

    num, _labels, stats, _centroids = cv2.connectedComponentsWithStats(
        mask, connectivity=8)
    if num <= 1:
        return img

    areas = stats[1:, cv2.CC_STAT_AREA]
    max_area = int(areas.max())
    min_area = max(30, int(max_area * min_component_ratio))
    keep = [i + 1 for i in range(len(areas)) if int(areas[i]) >= min_area]
    if not keep:
        return img

    x0 = min(int(stats[i, cv2.CC_STAT_LEFT]) for i in keep)
    y0 = min(int(stats[i, cv2.CC_STAT_TOP]) for i in keep)
    x1 = max(int(stats[i, cv2.CC_STAT_LEFT] + stats[i, cv2.CC_STAT_WIDTH]) for i in keep)
    y1 = max(int(stats[i, cv2.CC_STAT_TOP] + stats[i, cv2.CC_STAT_HEIGHT]) for i in keep)

    h, w = img.shape[:2]
    x0 = max(0, x0 - WINDOW_PADDING)
    y0 = max(0, y0 - WINDOW_PADDING)
    x1 = min(w, x1 + WINDOW_PADDING)
    y1 = min(h, y1 + WINDOW_PADDING)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return img
    if x0 == 0 and y0 == 0 and x1 == w and y1 == h:
        return img
    return img[y0:y1, x0:x1]


def _to_gray(img):
    if img is not None and img.ndim == 3:
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return img


def to_feature(img, preprocess=None):
    """Перетворює BGR/сіре зображення у одноканальну ознаку для порівняння.

    preprocess: None/"gray" — grayscale; "red" — R - max(G, B);
    "warm" — R - G. Результат завжди uint8 (0..255).
    """
    if img is None:
        return None
    if preprocess not in PREPROCESS_MODES:
        raise ValueError("Невідомий режим preprocess: %r" % (preprocess,))
    if preprocess in (None, "", "gray"):
        return _to_gray(img)
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    b, g, r = cv2.split(img)
    b = b.astype(np.int16)
    g = g.astype(np.int16)
    r = r.astype(np.int16)
    if preprocess == "red":
        value = r - np.maximum(g, b)
    else:  # "warm"
        value = r - g
    return np.clip(value, 0, 255).astype(np.uint8)


def load_template(path, trim=True, crop=None, preprocess=None):
    """Завантажує зразок з файлу PNG і повертає його як одноканальне
    зображення-ознаку (grayscale або результат preprocess).

    trim=True  — обрізає білі поля навколо елемента (crop_template).
    crop       — [x0, y0, x1, y1] у координатах обрізаного шаблону.
    preprocess — "red" / "warm" / None (див. docstring модуля).
    """
    img = cv2.imread(path, cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError("Не знайдено шаблон: %s" % path)
    if trim:
        img = crop_template(img)
    if crop is not None:
        try:
            x0, y0, x1, y1 = [int(v) for v in crop]
        except Exception:
            raise ValueError("Некоректний crop шаблону %s: %r" % (path, crop))
        h, w = img.shape[:2]
        x0 = max(0, min(x0, w))
        x1 = max(0, min(x1, w))
        y0 = max(0, min(y0, h))
        y1 = max(0, min(y1, h))
        if x1 - x0 < 2 or y1 - y0 < 2:
            raise ValueError("Порожній crop %r для шаблону %s (розмір %dx%d)" % (
                crop, path, w, h))
        img = img[y0:y1, x0:x1]
    return to_feature(img, preprocess)


def _clamp_region(region, frame_shape):
    """Обмежує region [x0, y0, x1, y1] межами кадру. Повертає (x0, y0, x1, y1)."""
    fh, fw = frame_shape[:2]
    x0, y0, x1, y1 = [int(v) for v in region]
    x0 = max(0, min(x0, fw))
    y0 = max(0, min(y0, fh))
    x1 = max(x0, min(x1, fw))
    y1 = max(y0, min(y1, fh))
    return x0, y0, x1, y1


def best_match(frame, template, region=None, preprocess=None):
    """Шукає найсхожіше місце зразка у кадрі.

    frame      — BGR-скріншот або одноканальне зображення.
    template   — зразок, уже підготовлений load_template() з тим самим
                 preprocess (одноканальне зображення-ознака).
    region     — [x0, y0, x1, y1] у координатах кадру (необов'язково).
    preprocess — те саме перетворення, що застосоване до шаблону
                 (для None/"gray" кадр переводиться в grayscale).

    Повертає (center, score, top_left): центр знайденої області (x, y)
    у координатах УСЬОГО кадру, схожість (0..1) та лівий верхній кут
    найкращого збігу (також у координатах усього кадру).
    Якщо зразок більший за кадр/region — (None, 0.0, None).
    """
    if frame is None or template is None:
        return None, 0.0, None
    off_x = off_y = 0
    if region is not None:
        x0, y0, x1, y1 = _clamp_region(region, frame.shape)
        frame = frame[y0:y1, x0:x1]
        off_x, off_y = x0, y0
    if frame.size == 0:
        return None, 0.0, None
    frame_f = to_feature(frame, preprocess)
    template_f = template if template.ndim == 2 else _to_gray(template)
    if frame_f.shape[0] < template_f.shape[0] or frame_f.shape[1] < template_f.shape[1]:
        return None, 0.0, None
    result = cv2.matchTemplate(frame_f, template_f, cv2.TM_CCOEFF_NORMED)
    if result is None or result.size == 0:
        return None, 0.0, None
    # minMaxLoc повертає (minVal, maxVal, minLoc, maxLoc)
    _min_val, max_val, _min_loc, max_loc = cv2.minMaxLoc(result)
    h, w = template_f.shape[:2]
    top_left = (int(max_loc[0] + off_x), int(max_loc[1] + off_y))
    center = (int(top_left[0] + w // 2), int(top_left[1] + h // 2))
    return center, float(max_val), top_left


def find_template(frame, template, threshold=0.8, region=None, preprocess=None):
    """Шукає найсхожіший зразок у кадрі.

    Повертає центр знайденої області (x, y) або None, якщо схожість
    нижче threshold.
    """
    center, score, _loc = best_match(frame, template, region=region,
                                     preprocess=preprocess)
    if center is None or score < threshold:
        return None
    return center
