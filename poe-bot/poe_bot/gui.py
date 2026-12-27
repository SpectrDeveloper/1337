"""Простий графічний інтерфейс для запуску бота (Tkinter + глобальні хоткеї).

Запуск з кореня poe-bot:

    python -m poe_bot.gui --config config.json

Можливості:
- кнопки Старт / Пауза / Стоп (працюють і з мишки, і з хоткеїв);
- глобальні хоткеї (за замовчуванням F9 — старт, F10 — стоп, F11 — пауза),
  які працюють навіть коли вікно гри активне;
- вибір рутини або запуск усіх рутин, режим циклу із затримкою;
- налаштування порогу схожості (match_threshold), хоткеїв, «поверх інших вікон»;
- журнал подій і помилок;
- збереження налаштувань у config.json.
"""

import argparse
import json
import os
import queue
import threading
import time
import traceback
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

from . import winutils
from .bot import Bot, BotStopped, GameWindowNotActiveError
from .config import Config, save_data
from .hotkeys import HotkeyManager

MIN_THRESHOLD = 0.60

ALL_ROUTINES = "Усі рутини"

STATUS_COLORS = {
    "idle": "#555555",
    "running": "#1a7f37",
    "paused": "#b26a00",
    "error": "#cf222e",
    "ok": "#1a7f37",
}

HOTKEY_ACTIONS = ("start", "stop", "pause")
HOTKEY_LABELS = {"start": "Старт", "stop": "Стоп", "pause": "Пауза"}


class BotGui:
    def __init__(self, root, config_path):
        self.root = root
        self.config_path = os.path.abspath(config_path)

        self.events = queue.Queue()
        self.hotkeys = HotkeyManager()

        self.running = False
        self.paused = False
        self.run_id = 0
        self.worker = None
        self.stop_event = None
        self.pause_event = None
        self._last_hotkey = {}
        self._iconified_on_start = False
        self._game_window = ""

        self.root.title("PoE Bot — керування")
        self.root.geometry("600x680")
        self.root.minsize(540, 580)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        # Змінні інтерфейсу
        self.status_var = tk.StringVar(value="Зупинено")
        self.routine_var = tk.StringVar(value=ALL_ROUTINES)
        self.loop_var = tk.BooleanVar(value=False)
        self.loop_delay_var = tk.DoubleVar(value=1.0)
        self.threshold_var = tk.DoubleVar(value=0.8)
        self.threshold_label_var = tk.StringVar(value="0.80")
        self.topmost_var = tk.BooleanVar(value=True)
        self.minimize_var = tk.BooleanVar(value=True)
        self.hotkey_vars = {a: tk.StringVar(value="") for a in HOTKEY_ACTIONS}

        self._build_ui()
        self._load_config_to_ui()
        self._apply_hotkeys()
        self._refresh_buttons()
        self.root.after(50, self._poll_events)

    # ------------------------------------------------------------------
    # Побудова інтерфейсу
    # ------------------------------------------------------------------

    def _build_ui(self):
        root = self.root
        root.columnconfigure(0, weight=1)
        root.rowconfigure(3, weight=1)

        # --- Керування ---
        ctrl = ttk.LabelFrame(root, text="Керування", padding=10)
        ctrl.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 6))
        ctrl.columnconfigure(0, weight=1)

        status_row = ttk.Frame(ctrl)
        status_row.grid(row=0, column=0, sticky="ew")
        ttk.Label(status_row, text="Статус:").pack(side="left")
        self.status_label = tk.Label(
            status_row, textvariable=self.status_var,
            font=("Segoe UI", 10, "bold"), fg=STATUS_COLORS["idle"],
        )
        self.status_label.pack(side="left", padx=(6, 0))

        buttons = ttk.Frame(ctrl)
        buttons.grid(row=1, column=0, sticky="ew", pady=(8, 8))
        self.start_btn = ttk.Button(buttons, text="▶ Старт", command=self.start_bot)
        self.start_btn.pack(side="left", padx=(0, 6))
        self.pause_btn = ttk.Button(buttons, text="⏸ Пауза", command=self.toggle_pause)
        self.pause_btn.pack(side="left", padx=(0, 6))
        self.stop_btn = ttk.Button(buttons, text="■ Стоп", command=self.stop_bot)
        self.stop_btn.pack(side="left")

        routine_row = ttk.Frame(ctrl)
        routine_row.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(routine_row, text="Рутина:").pack(side="left")
        self.routine_combo = ttk.Combobox(
            routine_row, textvariable=self.routine_var, state="readonly",
            values=[ALL_ROUTINES], width=26,
        )
        self.routine_combo.pack(side="left", padx=(6, 12))
        ttk.Checkbutton(
            routine_row, text="Постійно (цикл)", variable=self.loop_var,
        ).pack(side="left")

        loop_row = ttk.Frame(ctrl)
        loop_row.grid(row=3, column=0, sticky="ew")
        ttk.Label(loop_row, text="Пауза між циклами, с:").pack(side="left")
        self.loop_delay_spin = ttk.Spinbox(
            loop_row, from_=0.0, to=600.0, increment=0.5,
            textvariable=self.loop_delay_var, width=7,
        )
        self.loop_delay_spin.pack(side="left", padx=(6, 0))

        # --- Налаштування ---
        settings = ttk.LabelFrame(root, text="Налаштування", padding=10)
        settings.grid(row=1, column=0, sticky="ew", padx=10, pady=6)
        settings.columnconfigure(1, weight=1)

        ttk.Label(settings, text="Поріг схожості:").grid(row=0, column=0, sticky="w")
        thr_frame = ttk.Frame(settings)
        thr_frame.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        self.threshold_scale = tk.Scale(
            thr_frame, from_=MIN_THRESHOLD, to=0.99, resolution=0.01,
            orient="horizontal", variable=self.threshold_var, showvalue=False,
            length=210, command=self._on_threshold_change,
        )
        self.threshold_scale.pack(side="left")
        ttk.Label(thr_frame, textvariable=self.threshold_label_var, width=5).pack(
            side="left", padx=(8, 0))

        hk_frame = ttk.LabelFrame(settings, text="Хоткеї", padding=8)
        hk_frame.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 6))
        for i, action in enumerate(HOTKEY_ACTIONS):
            ttk.Label(hk_frame, text="%s:" % HOTKEY_LABELS[action]).grid(
                row=i, column=0, sticky="w", pady=2)
            ttk.Entry(hk_frame, textvariable=self.hotkey_vars[action], width=18).grid(
                row=i, column=1, sticky="w", padx=(8, 16), pady=2)
        ttk.Label(
            hk_frame,
            text="Приклади: f9, ctrl+shift+s, alt+q.\n"
                 "Хоткеї працюють, навіть коли вікно гри активне.",
            foreground="#666666", justify="left",
        ).grid(row=0, column=2, rowspan=3, sticky="w")

        top_row = ttk.Frame(settings)
        top_row.grid(row=2, column=0, columnspan=2, sticky="ew")
        ttk.Checkbutton(
            top_row, text="Вікно поверх інших", variable=self.topmost_var,
            command=self._apply_topmost,
        ).pack(side="left")
        ttk.Checkbutton(
            top_row, text="Згортати вікно під час роботи",
            variable=self.minimize_var,
        ).pack(side="left", padx=(12, 0))
        ttk.Label(
            settings,
            text="Поріг нижче 0.70 часто дає хибні спрацювання; "
                 "рекомендовано 0.75–0.85.",
            foreground="#666666",
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(2, 0))

        # --- Журнал ---
        journal = ttk.LabelFrame(root, text="Журнал", padding=8)
        journal.grid(row=3, column=0, sticky="nsew", padx=10, pady=6)
        journal.columnconfigure(0, weight=1)
        journal.rowconfigure(0, weight=1)

        self.log_text = scrolledtext.ScrolledText(
            journal, height=12, state="disabled", wrap="word", font=("Consolas", 9),
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")

        bottom = ttk.Frame(root)
        bottom.grid(row=4, column=0, sticky="ew", padx=10, pady=(0, 10))
        ttk.Button(bottom, text="Зберегти налаштування", command=self.save_settings).pack(
            side="left")
        ttk.Button(bottom, text="Перечитати config.json", command=self.reload_config).pack(
            side="left", padx=(6, 0))
        ttk.Button(bottom, text="Відкрити config.json", command=self.open_config).pack(
            side="left", padx=(6, 0))
        ttk.Button(bottom, text="Очистити журнал", command=self.clear_log).pack(
            side="right")

    # ------------------------------------------------------------------
    # Конфігурація / налаштування
    # ------------------------------------------------------------------

    def _load_config_to_ui(self):
        try:
            config = Config.load(self.config_path)
        except Exception as exc:
            self.log("Помилка читання %s: %s" % (self.config_path, exc))
            return

        self.threshold_var.set(config.threshold)
        self.threshold_label_var.set("%.2f" % config.threshold)

        try:
            delay = float(config.ui.get("loop_delay", 1.0))
        except (TypeError, ValueError):
            delay = 1.0
        self.loop_delay_var.set(max(0.0, delay))

        self.topmost_var.set(bool(config.ui.get("topmost", True)))
        self._apply_topmost()
        self.minimize_var.set(bool(config.ui.get("minimize_on_start", True)))
        self._game_window = config.game_window or ""

        for action in HOTKEY_ACTIONS:
            self.hotkey_vars[action].set(str(config.hotkeys.get(action, "")))

        self._refresh_routines(config)

    def _refresh_routines(self, config=None):
        if config is None:
            config = Config.load(self.config_path)
        current = self.routine_var.get()
        values = [ALL_ROUTINES] + [r["name"] for r in config.routines]
        self.routine_combo.config(values=values)
        if current not in values:
            self.routine_var.set(ALL_ROUTINES)

    def _on_threshold_change(self, value):
        try:
            self.threshold_label_var.set("%.2f" % float(value))
        except (TypeError, ValueError):
            pass

    def _apply_topmost(self):
        try:
            self.root.attributes("-topmost", bool(self.topmost_var.get()))
        except tk.TclError:
            pass

    def _float_value(self, var, default):
        try:
            return float(var.get())
        except (tk.TclError, TypeError, ValueError):
            return default

    def _apply_hotkeys(self):
        all_ok = True
        for action in HOTKEY_ACTIONS:
            combo = self.hotkey_vars[action].get().strip()
            ok = self.hotkeys.bind(
                action, combo,
                lambda a=action: self.events.put(("hotkey", a)),
            )
            if not ok:
                all_ok = False
                self.log("Не вдалося прив'язати хоткей %s: %r" % (
                    HOTKEY_LABELS[action], combo))
        self._refresh_hotkey_labels()
        if all_ok:
            self.log("Хоткеї: старт %s, стоп %s, пауза %s" % (
                self.hotkey_vars["start"].get().upper() or "-",
                self.hotkey_vars["stop"].get().upper() or "-",
                self.hotkey_vars["pause"].get().upper() or "-",
            ))

    def _refresh_hotkey_labels(self):
        def label(base, action):
            combo = self.hotkey_vars[action].get().strip().upper()
            return "%s (%s)" % (base, combo) if combo else base

        self.start_btn.config(text=label("▶ Старт", "start"))
        self.stop_btn.config(text=label("■ Стоп", "stop"))
        self._refresh_buttons()

    def save_settings(self):
        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as exc:
            self.log("Не вдалося прочитати config.json: %s" % exc)
            messagebox.showerror("Помилка", "Не вдалося прочитати config.json:\n%s" % exc)
            return

        threshold = round(max(MIN_THRESHOLD, min(0.99,
            self._float_value(self.threshold_var, 0.8))), 2)
        delay = max(0.0, round(self._float_value(self.loop_delay_var, 1.0), 2))

        data["match_threshold"] = threshold
        data["hotkeys"] = {
            a: self.hotkey_vars[a].get().strip().lower() for a in HOTKEY_ACTIONS
        }
        ui = data.get("ui")
        if not isinstance(ui, dict):
            ui = {}
        ui["loop_delay"] = delay
        ui["topmost"] = bool(self.topmost_var.get())
        ui["minimize_on_start"] = bool(self.minimize_var.get())
        data["ui"] = ui

        try:
            save_data(self.config_path, data)
        except Exception as exc:
            self.log("Не вдалося зберегти config.json: %s" % exc)
            messagebox.showerror("Помилка", "Не вдалося зберегти config.json:\n%s" % exc)
            return

        self.log("Налаштування збережено у config.json")
        self._apply_hotkeys()
        try:
            self._refresh_routines()
        except Exception as exc:
            self.log("Не вдалося перечитати рутини: %s" % exc)

        # Одразу застосувати поріг і затримку до поточних значень
        self.loop_delay_var.set(delay)
        self.threshold_var.set(threshold)
        self.threshold_label_var.set("%.2f" % threshold)

    def reload_config(self):
        try:
            self._load_config_to_ui()
        except Exception as exc:
            self.log("Помилка перечитування config.json: %s" % exc)
            return
        self._apply_hotkeys()
        self.log("config.json перечитано")

    def open_config(self):
        try:
            os.startfile(self.config_path)  # Windows
        except Exception as exc:
            self.log("Не вдалося відкрити config.json: %s" % exc)

    # ------------------------------------------------------------------
    # Журнал і статус
    # ------------------------------------------------------------------

    def log(self, message):
        """Додати повідомлення в журнал (безпечно з будь-якого потоку)."""
        self.events.put(("log", message))

    def _append_log(self, message):
        line = "[%s] %s\n" % (time.strftime("%H:%M:%S"), message)
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line)
        line_count = int(self.log_text.index("end-1c").split(".")[0])
        if line_count > 500:
            self.log_text.delete("1.0", "%d.0" % (line_count - 400))
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _set_status(self, text, kind="idle"):
        self.status_var.set(text)
        self.status_label.config(fg=STATUS_COLORS.get(kind, STATUS_COLORS["idle"]))

    def _poll_events(self):
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "log":
                    self._append_log(event[1])
                elif kind == "hotkey":
                    self._handle_hotkey(event[1])
                elif kind == "status":
                    text, color_kind, run_id = event[1]
                    if run_id == self.run_id:
                        self._set_status(text, color_kind)
                elif kind == "finished":
                    if event[1] == self.run_id:
                        self.running = False
                        self.paused = False
                        self._refresh_buttons()
                        if self._iconified_on_start:
                            self._iconified_on_start = False
                            self._restore_window()
        except queue.Empty:
            pass
        try:
            self.root.after(50, self._poll_events)
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # Керування ботом
    # ------------------------------------------------------------------

    def _refresh_buttons(self):
        if self.running:
            self.start_btn.config(state="disabled")
            self.pause_btn.config(state="normal")
            self.stop_btn.config(state="normal")
            self.routine_combo.config(state="disabled")
        else:
            self.start_btn.config(state="normal")
            self.pause_btn.config(state="disabled")
            self.stop_btn.config(state="disabled")
            self.routine_combo.config(state="readonly")

        pause_combo = self.hotkey_vars["pause"].get().strip().upper()
        suffix = " (%s)" % pause_combo if pause_combo else ""
        if self.paused:
            self.pause_btn.config(text="▶ Продовжити" + suffix)
        else:
            self.pause_btn.config(text="⏸ Пауза" + suffix)

    def _handle_hotkey(self, action):
        now = time.time()
        if now - self._last_hotkey.get(action, 0.0) < 0.4:
            return  # захист від повторів при затиснутій клавіші
        self._last_hotkey[action] = now
        if action == "start":
            self.start_bot()
        elif action == "stop":
            self.stop_bot()
        elif action == "pause":
            self.toggle_pause()

    def _minimize_window(self):
        if not self.running:
            return
        try:
            self.root.iconify()
        except tk.TclError:
            pass

    def _restore_window(self):
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", bool(self.topmost_var.get()))
        except tk.TclError:
            pass

    def _activate_game_window(self):
        """Робить вікно гри активним. Повертає True, якщо все гаразд."""
        if not self._game_window:
            return True
        try:
            if winutils.is_foreground(self._game_window):
                return True
            if winutils.focus_window(self._game_window):
                self.log("Активовано вікно гри '%s'." % self._game_window)
                return True
            current = winutils.get_foreground_title()
        except Exception as exc:
            self.log("Не вдалося перевірити вікно гри: %s" % exc)
            return True
        self.log(
            "Не вдалося активувати вікно гри '%s' (зараз активне: '%s'). "
            "Переконайтеся, що гра запущена і не згорнута, потім спробуйте ще раз."
            % (self._game_window, current or "?"))
        self._set_status("Помилка: вікно гри не знайдено", "error")
        return False

    def start_bot(self):
        if self.running:
            if self.paused:
                self.resume_bot()
            return

        # Перед запуском переконуємось, що активне вікно гри (а не Discord тощо)
        if not self._activate_game_window():
            return

        routine = self.routine_var.get() or ALL_ROUTINES
        loop = bool(self.loop_var.get())
        loop_delay = max(0.0, self._float_value(self.loop_delay_var, 1.0))
        threshold = min(0.99, max(MIN_THRESHOLD,
                                  self._float_value(self.threshold_var, 0.8)))

        self.run_id += 1
        run_id = self.run_id
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.paused = False

        self.worker = threading.Thread(
            target=self._worker,
            args=(run_id, routine, loop, loop_delay, threshold,
                  self.stop_event, self.pause_event),
            daemon=True,
            name="poe-bot-worker-%d" % run_id,
        )
        self.running = True
        self._set_status("Запуск…", "running")
        self._refresh_buttons()
        self.log("Старт: %s%s, поріг %.2f" % (
            routine, " (цикл, пауза %.1f с)" % loop_delay if loop else "", threshold))
        self.worker.start()

        # Згортаємо GUI, щоб він не перекривав гру під час роботи
        if self.minimize_var.get():
            self._iconified_on_start = True
            self.root.after(100, self._minimize_window)
        elif self.topmost_var.get():
            self.log("Увага: вікно GUI 'поверх інших' може перекривати гру — "
                     "згорніть його або вимкніть цю опцію.")

    def _worker(self, run_id, routine_name, loop, loop_delay, threshold,
                stop_event, pause_event):
        def log(message):
            self.events.put(("log", message))

        def status(text, kind):
            self.events.put(("status", (text, kind, run_id)))

        try:
            config = Config.load(self.config_path)
            config.threshold = threshold
            bot = Bot(
                config, stop_event=stop_event, pause_event=pause_event, log=log,
            )

            if routine_name == ALL_ROUTINES:
                names = [r["name"] for r in config.routines]
            else:
                names = [routine_name]
            if not names:
                raise RuntimeError("У конфігурації немає рутин.")

            while not stop_event.is_set():
                for name in names:
                    if stop_event.is_set():
                        raise BotStopped()
                    status("Виконую: %s" % name, "running")
                    bot.run_routine(name)
                if not loop:
                    status("Готово", "ok")
                    break
                bot.sleep(loop_delay)
            else:
                raise BotStopped()

        except BotStopped:
            log("Роботу зупинено.")
            status("Зупинено", "idle")
        except GameWindowNotActiveError as exc:
            log("ПОМИЛКА: %s" % exc)
            status("Помилка: вікно гри не активне", "error")
        except Exception as exc:
            log("ПОМИЛКА: %s" % exc)
            log(traceback.format_exc().rstrip())
            status("Помилка: %s" % exc, "error")
        finally:
            self.events.put(("finished", run_id))

    def toggle_pause(self):
        if not self.running or self.pause_event is None:
            return
        if self.paused:
            self.resume_bot()
        else:
            self.pause_event.set()
            self.paused = True
            self._set_status("Пауза", "paused")
            self.log("Пауза.")
            self._refresh_buttons()

    def resume_bot(self):
        if not self.running or self.pause_event is None or not self.paused:
            return
        self.pause_event.clear()
        self.paused = False
        self._set_status("Продовжено", "running")
        self.log("Продовжено.")
        self._refresh_buttons()

    def stop_bot(self):
        if not self.running or self.stop_event is None:
            return
        self.stop_event.set()
        self._set_status("Зупиняється…", "paused")
        self.log("Зупинка…")

    def on_close(self):
        if self.running and self.stop_event is not None:
            self.stop_event.set()
        try:
            self.hotkeys.unbind_all()
        except Exception:
            pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description="PoE Bot — графічний інтерфейс")
    parser.add_argument("--config", default="config.json",
                        help="Шлях до config.json")
    args = parser.parse_args(argv)

    root = tk.Tk()
    BotGui(root, args.config)
    root.mainloop()


if __name__ == "__main__":
    main()
