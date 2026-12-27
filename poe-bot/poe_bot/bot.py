"""Головний клас бота: виконує рутини кроками.

Кроки рутини (dict) можуть мати ключі:
- "wait": <сек>                 -- пауза
- "find": <name>               -- чекати, поки елемент UI з'явиться
- "click": <name>             -- знайти елемент і клікнути по йому центру
- "goto": <tab>               -- клаціти по вкладці, щоб перейти на неї
- "drag": {"from": <item>, "to": <target>} -- перетягнути предмет
                                  з місця "from" на місце "to"
- "take": <item_name>         -- обібрати предмет (клик по ньому)
- "use": <item_name>          -- обібрати предмет і використати його
- "collect": true             -- зібрати всі предмети зі списку "items"
- "watch": ["Item1", ...]   -- слідкувати у реальному часі за появою
                                предметів зі списку; якщо
                                з'явиться — бере їх (take)
- "type": "<текст>"           -- ввести текст
- "press": "<клавіша>"        -- натиснути клавішу (наприклад, "t", "i")
- "hotkey": ["ctrl", "f"]    -- натиснути комбінацію клавіш
- "run": <routine name>       -- запустити окрему рутину
- "return_held": {"tab": "map", "item": "Map", "held": "Held Map"}
                              -- якщо на курсорі висить предмет (перевіряється
                                 елементом "held" біля курсора), перейти на
                                 вкладку "tab" і покласти предмет у те місце,
                                 звідки його брали (останній клік по "item")

Елементи (elements у config.json):
- {"type": "template", "path": "templates/button.png"} -- пошук за зразком
- {"type": "point", "x": 100, "y": 200}         -- точка на екрані (кліки без пошуку)
Необов'язкові поля template-елемента:
- "threshold": 0.75   -- власний поріг схожості (замість match_threshold)
- "trim": false       -- вимкнути автоматичне обрізання білого тла шаблону
- "crop": [x0, y0, x1, y1] -- порівнювати лише цю частину обрізаного шаблону
- "preprocess": "red" | "warm" -- підготовка зображення (див. detect.py):
                       "red"  — лише червоні елементи (наприклад, текст "XVI");
                       "warm" — лише теплі/золотисті елементи (цифри підвкладок)
- "region": [x0, y0, x1, y1] -- шукати шаблон лише в цьому вікні екрана
- "park": [x, y]      -- у ui: куди відводити курсор після кліку (щоб підказки
                       гри не перекривали наступні елементи)

Після кожного успішного кліку бот записує координати в self._last_click
(використовується кроком "return_held").

Керування виконанням:
Bot(config, stop_event=..., pause_event=..., log=...) — якщо передати
threading.Event, бот реагує на stop()/pause()/resume() під час роботи
(між кроками та в циклах очікування) і кидає BotStopped при зупинці.
"""

import os
import time

import cv2

from . import actions, detect, screen
from .config import Config


class ElementNotFoundError(Exception):
    """Елемент UI не знайдено за вказаний час."""


class BotStopped(Exception):
    """Виконання бота зупинено користувачем."""


class GameWindowNotActiveError(Exception):
    """Активне вікно не є вікном гри — дії заблоковано для безпеки."""


class Bot:
    def __init__(self, config, stop_event=None, pause_event=None, log=None):
        self.config = config
        self.threshold = config.threshold
        self.stop_event = stop_event
        self.pause_event = pause_event
        self._log_callback = log
        self._paused_total = 0.0
        self.game_window = getattr(config, "game_window", "") or ""
        self._last_click = {}

    # ------------------------------------------------------------------
    # Керування виконанням (стоп / пауза)
    # ------------------------------------------------------------------

    def log(self, message):
        if self._log_callback is not None:
            self._log_callback(message)

    def is_stopped(self):
        return self.stop_event is not None and self.stop_event.is_set()

    def is_paused(self):
        return self.pause_event is not None and self.pause_event.is_set()

    def stop(self):
        if self.stop_event is not None:
            self.stop_event.set()

    def pause(self):
        if self.pause_event is not None:
            self.pause_event.set()

    def resume(self):
        if self.pause_event is not None:
            self.pause_event.clear()

    def check_control(self):
        """Перевіряє стоп/паузу: кидає BotStopped або чекає, поки пауза."""
        while True:
            if self.is_stopped():
                raise BotStopped()
            if not self.is_paused():
                return
            started = time.time()
            time.sleep(0.05)
            self._paused_total += time.time() - started

    def _active_elapsed(self, started, paused_at_start):
        """Скільки секунд минуло з started без урахування часу на паузі."""
        return time.time() - started - (self._paused_total - paused_at_start)

    def _ensure_game_window(self):
        """Перевіряє, що активне вікно — гра (щоб не клікати по інших програмах)."""
        if not self.game_window:
            return
        try:
            from . import winutils
        except Exception:
            return
        try:
            active = winutils.is_foreground(self.game_window)
            current = "" if active else winutils.get_foreground_title()
        except Exception:
            return
        if not active:
            raise GameWindowNotActiveError(
                "Вікно гри '%s' не активне (зараз активне: '%s'). "
                "Перемкніться у вікно гри і запустіть бота знову." % (
                    self.game_window, current or "?"))

    def sleep(self, seconds):
        """Пауза, яка реагує на стоп/паузу (пауза не з'їдає час очікування)."""
        seconds = max(0.0, float(seconds))
        started = time.time()
        paused_at_start = self._paused_total
        while True:
            self.check_control()
            elapsed = self._active_elapsed(started, paused_at_start)
            if elapsed >= seconds:
                return
            time.sleep(min(0.05, seconds - elapsed))

    # ------------------------------------------------------------------
    # Робота з елементами
    # ------------------------------------------------------------------

    def _point_of(self, name):
        """Для point-елемента повертає координати (x, y), інакше None."""
        element = self.config.elements.get(name)
        if element is not None and element.get("type") == "point":
            return (int(element["x"]), int(element["y"]))
        return None

    def _load_element_template(self, name, element):
        """Завантажує шаблон елемента з урахуванням trim/crop/preprocess."""
        path = element.get("path")
        if not path:
            raise ElementNotFoundError("Елемент без шаблону: %s" % name)
        trim = bool(element.get("trim", True))
        crop = element.get("crop")
        preprocess = element.get("preprocess")
        return detect.load_template(path, trim=trim, crop=crop,
                                    preprocess=preprocess)

    def find_element(self, name, timeout=10.0):
        """Шукає елемент. Для template чекає зображення зразка,
        для point повертає координати одразу.

        Повертає (x, y) центру елемента або викликає ElementNotFoundError.
        """
        point = self._point_of(name)
        if point is not None:
            self.check_control()
            return point

        element = self.config.elements.get(name)
        if element is None:
            raise ElementNotFoundError("Невідомий елемент: %s" % name)
        path = element.get("path")
        if not path:
            raise ElementNotFoundError("Елемент без шаблону: %s" % name)
        threshold = float(element.get("threshold", self.threshold))
        region = element.get("region")
        preprocess = element.get("preprocess")
        template = self._load_element_template(name, element)
        started = time.time()
        paused_at_start = self._paused_total
        last_score = 0.0
        last_loc = None
        while True:
            self.check_control()
            frame = screen.capture_bgr()
            center, last_score, last_loc = detect.best_match(
                frame, template, region=region, preprocess=preprocess)
            if center is not None and last_score >= threshold:
                self.log("Знайдено '%s': %.2f @ (%d, %d)" % (
                    name, last_score, center[0], center[1]))
                return center
            if self._active_elapsed(started, paused_at_start) >= timeout:
                detail = "шаблон %s (%dx%d), найкраща схожість %.2f < %.2f" % (
                    path, template.shape[1], template.shape[0],
                    last_score, threshold,
                )
                if region:
                    detail += ", region %s" % (region,)
                if preprocess:
                    detail += ", preprocess %s" % preprocess
                if timeout >= 1.0:
                    debug_path = self._save_debug_miss(
                        name, template, last_score, last_loc)
                    if debug_path:
                        detail += ", скриншот: %s" % debug_path
                    self.log("Не знайдено елемент '%s': %s" % (name, detail))
                raise ElementNotFoundError(
                    "Елемент не знайдено: %s (%s)" % (name, detail))
            self.sleep(0.2)

    def _save_debug_miss(self, name, template, score, loc):
        """Зберігає скриншот екрана з позначкою найкращого збігу
        у папку debug/ (допомагає зрозуміти, чому шаблон не знайдено)."""
        try:
            frame = screen.capture_bgr()
            annotated = frame.copy()
            if loc is not None:
                h, w = template.shape[:2]
                x, y = int(loc[0]), int(loc[1])
                cv2.rectangle(annotated, (x, y), (x + w, y + h), (0, 0, 255), 2)
                cv2.putText(annotated, "%.2f" % score, (x, max(15, y - 5)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
            debug_dir = os.path.join(os.getcwd(), "debug")
            os.makedirs(debug_dir, exist_ok=True)
            safe = "".join(
                c if (c.isalnum() or c in " -_.") else "_" for c in name
            ).strip() or "element"
            filename = "miss_%s.png" % safe
            cv2.imwrite(os.path.join(debug_dir, filename), annotated)
            return os.path.join("debug", filename)
        except Exception:
            return None

    def wait_for_element(self, name, timeout=10.0):
        """Чекати, поки елемент UI з'явиться (без кліку)."""
        self.find_element(name, timeout=timeout)

    def park_mouse(self):
        """Відводить курсор у безпечне місце з config.ui.park (якщо задано),
        щоб підказки гри не перекривали наступні елементи."""
        park = self.config.ui.get("park")
        if not park:
            return
        try:
            px, py = int(park[0]), int(park[1])
        except Exception:
            return
        try:
            if tuple(actions.mouse_position()) != (px, py):
                actions.mouse_move_to(px, py, duration=0.0)
        except Exception:
            pass

    def click_element(self, name, timeout=10.0):
        """Знайти елемент і клікнути по його центру."""
        x, y = self.find_element(name, timeout=timeout)
        self.check_control()
        self._ensure_game_window()
        actions.click(x, y)
        self._last_click[name] = (int(x), int(y))
        self.log("Клік '%s' у (%d, %d)" % (name, x, y))
        self.park_mouse()

    def goto(self, name, timeout=10.0):
        """Перейти на вкладку (клік по її елементу)."""
        self.click_element(name, timeout=timeout)

    def drag_item(self, from_name, to_name, timeout=10.0):
        """Перетягнути предмет з місця "from" на місце "to"."""
        x1, y1 = self.find_element(from_name, timeout=timeout)
        x2, y2 = self.find_element(to_name, timeout=timeout)
        self.check_control()
        self._ensure_game_window()
        actions.drag(x1, y1, x2, y2)
        self.log("Перетягнуто '%s' (%d, %d) -> '%s' (%d, %d)" % (
            from_name, x1, y1, to_name, x2, y2))
        self.park_mouse()

    # ------------------------------------------------------------------
    # Предмет на курсорі (після обміну в слоті)
    # ------------------------------------------------------------------

    def is_holding(self, held_name, cursor_radius=45):
        """Перевіряє, чи висить предмет на курсорі.

        Шукає шаблон елемента held_name у вікні навколо поточної позиції
        курсора (іконка предмета на курсорі малюється прямо під ним).
        Повертає (holding, score).
        """
        element = self.config.elements.get(held_name)
        if element is None or not element.get("path"):
            raise ElementNotFoundError("Невідомий елемент: %s" % held_name)
        threshold = float(element.get("threshold", self.threshold))
        preprocess = element.get("preprocess")
        template = self._load_element_template(held_name, element)
        pos = actions.mouse_position()
        cx, cy = int(pos[0]), int(pos[1])
        r = int(cursor_radius)
        region = [cx - r, cy - r, cx + r, cy + r]
        frame = screen.capture_bgr()
        _center, score, _loc = detect.best_match(
            frame, template, region=region, preprocess=preprocess)
        return score >= threshold, float(score)

    def return_held_item(self, tab_name, item_name, held_name="Held Map",
                         settle=0.3):
        """Повертає предмет, що висить на курсорі (наприклад, старий предмет
        зі слота після обміну), у вкладку tab_name на місце останнього кліку
        по елементу item_name. Якщо курсор порожній — нічого не робить."""
        self.park_mouse()
        self.sleep(settle)
        holding, score = self.is_holding(held_name)
        if not holding:
            self.log("Курсор порожній (%.2f) — повертати нічого" % score)
            return False
        origin = self._last_click.get(item_name)
        if origin is None:
            self.log("Увага: невідомо, звідки брався '%s' — не можу повернути"
                     % item_name)
            return False
        self.log("На курсорі предмет (%.2f) — повертаю у '%s' (%d, %d)" % (
            score, tab_name, origin[0], origin[1]))
        self.goto(tab_name)
        self.sleep(0.7)
        self.check_control()
        self._ensure_game_window()
        actions.click(origin[0], origin[1])
        self._last_click[item_name] = origin
        self.log("Клік у (%d, %d) — повернення '%s'" % (
            origin[0], origin[1], item_name))
        self.park_mouse()
        self.sleep(0.6)
        still, score2 = self.is_holding(held_name)
        if still:
            self.log("Увага: предмет досі на курсорі (%.2f) — повернення "
                     "не вдалося" % score2)
            return False
        return True

    # ------------------------------------------------------------------
    # Предмети (items)
    # ------------------------------------------------------------------

    def take_item(self, name, timeout=10.0):
        """Обирає предмет (клік по ньому) — зібрати з землі
        або вибрати з інвентаря."""
        self.click_element(name, timeout=timeout)

    def use_item(self, name, timeout=10.0):
        """Обирає предмет і використовує його: клік по предмету,
        потім клік по елементу "<name>_use" (якщо він заданий)."""
        self.click_element(name, timeout=timeout)
        use_name = "%s_use" % name
        if use_name in self.config.elements:
            self.click_element(use_name, timeout=timeout)

    def collect_all(self, timeout=10.0, ignore_missing=True):
        """Збирає всі предмети зі списку config["items"]:
        для кожного шукає елемент і клікає по ньому (take)."""
        for name in self.config.items:
            self.check_control()
            try:
                self.take_item(name, timeout=timeout)
            except ElementNotFoundError:
                if not ignore_missing:
                    raise
        return

    def watch_items(self, names, timeout=30.0, interval=0.5):
        """Слідкувати у реальному часі за появою предметів зі списку names.

        Для кожного предмета, який з'явиться на екрані, виконує
        take_item (клік по ньому). Повертає список не знайдених
        предметів після timeout."""
        started = time.time()
        paused_at_start = self._paused_total
        pending = list(names)
        while pending and self._active_elapsed(started, paused_at_start) < timeout:
            self.check_control()
            for name in list(pending):
                self.check_control()
                try:
                    self.take_item(name, timeout=interval)
                    pending.remove(name)
                    self.log("Знайдено предмет: %s" % name)
                except ElementNotFoundError:
                    pass
            self.sleep(interval)
        return pending

    # ------------------------------------------------------------------
    # Виконання кроків і руотин
    # ------------------------------------------------------------------

    def run_step(self, step):
        self.check_control()
        if "wait" not in step and "run" not in step:
            self._ensure_game_window()
        if "wait" in step:
            self.sleep(float(step["wait"]))
        elif "find" in step:
            self.wait_for_element(step["find"])
        elif "click" in step:
            self.click_element(step["click"])
        elif "goto" in step:
            self.goto(step["goto"])
        elif "drag" in step:
            spec = step["drag"]
            self.drag_item(spec["from"], spec["to"])
        elif "take" in step:
            self.take_item(step["take"])
        elif "use" in step:
            self.use_item(step["use"])
        elif "collect" in step and step["collect"]:
            self.collect_all()
        elif "watch" in step:
            spec = step["watch"]
            if isinstance(spec, dict):
                names = spec.get("items", [])
                timeout = float(spec.get("timeout", 30.0))
            else:
                names = spec
                timeout = 30.0
            self.watch_items(names, timeout=timeout)
        elif "type" in step:
            self.check_control()
            actions.typewrite(step["type"])
        elif "press" in step:
            self.check_control()
            actions.press(step["press"])
        elif "hotkey" in step:
            self.check_control()
            keys = step["hotkey"]
            if isinstance(keys, str):
                keys = [k.strip() for k in keys.split("+") if k.strip()]
            actions.hotkey(*keys)
        elif "return_held" in step:
            spec = step["return_held"]
            if isinstance(spec, str):
                spec = {"tab": spec, "item": "Map"}
            self.return_held_item(
                spec["tab"], spec["item"],
                held_name=spec.get("held", "Held Map"),
                settle=float(spec.get("settle", 0.3)),
            )
        elif "run" in step:
            self.run_routine(step["run"])
        else:
            raise ValueError("Невідомий крок: %r" % (step,))

    def _routine_by_name(self, name):
        for r in self.config.routines:
            if r["name"] == name:
                return r
        raise KeyError("Routine not found: %s" % name)

    def run_routine(self, name):
        routine = self._routine_by_name(name)
        self.check_control()
        self.log("Рутина: %s" % name)
        for step in routine["steps"]:
            self.check_control()
            self.run_step(step)
        self.log("Рутину завершено: %s" % name)

    def run_all(self):
        for r in self.config.routines:
            self.check_control()
            self.run_routine(r["name"])


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="Bot for Path of Exile")
    parser.add_argument("--config", default="config.json", help="Шлях до config.json")
    parser.add_argument("--routine", help="Запустити одну рутину за назвою")
    parser.add_argument("--loop", action="store_true", help="Повторювати всі рутини постійно")
    args = parser.parse_args(argv)

    config = Config.load(args.config)
    bot = Bot(config)
    if config.game_window:
        try:
            from . import winutils
            winutils.focus_window(config.game_window)
        except Exception:
            pass

    if args.routine:
        bot.run_routine(args.routine)
    elif args.loop:
        try:
            while True:
                for r in config.routines:
                    bot.run_routine(r["name"])
                time.sleep(1.0)
        except KeyboardInterrupt:
            pass
    else:
        if not config.routines:
            print("У конфігурації немає жодних рутизин.")
            return
        for r in config.routines:
            bot.run_routine(r["name"])


if __name__ == "__main__":
    main()
