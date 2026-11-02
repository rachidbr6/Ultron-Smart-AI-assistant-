"""Home-screen cards for the ULTRON dashboard.

Greeting + weather, Todoist agenda, quick actions and live system vitals.
Every network call runs on a worker thread; widgets are only touched from
the Tk main loop via ``after``.
"""

from __future__ import annotations

import datetime as dt
import math
import os
import threading
import time
import tkinter as tk
import webbrowser

import customtkinter as ctk
import psutil

from ultron.integrations import todoist
from ultron.ui.ui_theme import PALETTE, font

CARD_BG = PALETTE["surface_glass"]
CARD_BORDER = PALETTE["line"]
ACCENT = PALETTE["cyan"]
TODOIST_SETTINGS_URL = "https://app.todoist.com/app/settings/integrations/developer"

PRIORITY_COLORS = {1: PALETTE["red"], 2: PALETTE["amber"], 3: PALETTE["indigo"], 4: PALETTE["line_soft"]}


def _run_async(widget, work, on_done) -> None:
    """Run ``work()`` on a thread and deliver ``(result, error)`` on the Tk thread."""

    def worker():
        try:
            result, error = work(), None
        except Exception as exc:  # noqa: BLE001 - shown to the user in the card
            result, error = None, exc
        try:
            widget.after(0, lambda: on_done(result, error))
        except (RuntimeError, tk.TclError):
            pass  # window closed meanwhile

    threading.Thread(target=worker, daemon=True).start()


def neon_card(parent, title: str, tag: str = "") -> tuple[ctk.CTkFrame, ctk.CTkFrame]:
    """A dark glass card with a neon header. Returns (card, header)."""

    card = ctk.CTkFrame(parent, fg_color=CARD_BG, corner_radius=12, border_width=1, border_color=CARD_BORDER)
    header = ctk.CTkFrame(card, fg_color="transparent")
    header.pack(fill="x", padx=16, pady=(14, 6))
    ctk.CTkFrame(header, fg_color=ACCENT, width=3, height=16, corner_radius=2).pack(side="left", padx=(0, 9))
    ctk.CTkLabel(header, text=title, font=font("display", 11, "bold"), text_color=PALETTE["text"]).pack(side="left")
    if tag:
        ctk.CTkLabel(header, text=tag, font=font("mono", 8, "bold"), text_color=PALETTE["text_faint"]).pack(side="left", padx=(8, 0))
    return card, header


# ------------------------------------------------------------- greeting ---


def greeting_for_hour(hour: int) -> str:
    if 5 <= hour < 12:
        return "GOOD MORNING"
    if 12 <= hour < 18:
        return "GOOD AFTERNOON"
    if 18 <= hour < 23:
        return "GOOD EVENING"
    return "LATE NIGHT"


class GreetingCard:
    WEATHER_REFRESH_MS = 30 * 60 * 1000

    def __init__(self, parent):
        self.frame = ctk.CTkFrame(parent, fg_color=CARD_BG, corner_radius=12, border_width=1, border_color=CARD_BORDER)
        self._greeting = ctk.CTkLabel(self.frame, text="", font=font("display", 17, "bold"), text_color=PALETTE["cyan_soft"])
        self._greeting.pack(anchor="w", padx=18, pady=(16, 0))
        self._welcome = ctk.CTkLabel(self.frame, text="Welcome back, sir.", font=font("ui", 13), text_color=PALETTE["text"])
        self._welcome.pack(anchor="w", padx=18, pady=(2, 8))
        ctk.CTkFrame(self.frame, fg_color=PALETTE["line"], height=1).pack(fill="x", padx=18)
        row = ctk.CTkFrame(self.frame, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=(10, 14))
        self._temp = ctk.CTkLabel(row, text="--°", font=font("display", 26, "bold"), text_color=PALETTE["text"])
        self._temp.pack(side="left")
        details = ctk.CTkFrame(row, fg_color="transparent")
        details.pack(side="left", padx=(14, 0))
        self._condition = ctk.CTkLabel(details, text="Fetching weather...", font=font("ui", 11), text_color=PALETTE["text_muted"], anchor="w")
        self._condition.pack(anchor="w")
        self._range = ctk.CTkLabel(details, text="", font=font("mono", 9), text_color=PALETTE["text_faint"], anchor="w")
        self._range.pack(anchor="w")
        self.refresh_greeting()
        self.refresh_weather()

    def refresh_greeting(self) -> None:
        self._greeting.configure(text=greeting_for_hour(dt.datetime.now().hour))
        self.frame.after(60_000, self.refresh_greeting)

    def refresh_weather(self) -> None:
        from ultron.integrations.weather import fetch_current_weather

        def done(weather, error):
            if weather:
                self._temp.configure(text=f"{weather['temperature']}°")
                self._condition.configure(text=f"{weather['condition'].capitalize()} · {weather['location']}")
                self._range.configure(text=f"H {weather['high']}°  L {weather['low']}°  WIND {weather['wind_kph']} KM/H")
            else:
                self._condition.configure(text="Weather unavailable")
            self.frame.after(self.WEATHER_REFRESH_MS, self.refresh_weather)

        _run_async(self.frame, fetch_current_weather, done)


# -------------------------------------------------------------- todoist ---


class TodoistPanel:
    REFRESH_MS = 5 * 60 * 1000

    def __init__(self, parent, *, on_log=None):
        self._on_log = on_log or (lambda message, kind="info": None)
        self.frame, header = neon_card(parent, "TODAY", "TODOIST")
        self._refresh_btn = ctk.CTkButton(
            header, text="⟳", width=26, height=22, corner_radius=6, fg_color="transparent", hover_color=PALETTE["surface_soft"],
            text_color=PALETTE["text_muted"], font=font("ui", 13), command=lambda: self.refresh(force=True),
        )
        self._refresh_btn.pack(side="right")
        self._badges = ctk.CTkFrame(self.frame, fg_color="transparent")
        self._badges.pack(fill="x", padx=16, pady=(0, 6))
        self._due_badge = self._badge(self._badges, "-- DUE", ACCENT)
        self._overdue_badge = self._badge(self._badges, "0 OVERDUE", PALETTE["red"])
        self._list = ctk.CTkScrollableFrame(
            self.frame, fg_color="transparent", scrollbar_button_color=PALETTE["line"], scrollbar_button_hover_color=PALETTE["line_soft"],
        )
        self._list.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        add_row = ctk.CTkFrame(self.frame, fg_color="transparent")
        add_row.pack(fill="x", padx=14, pady=(4, 14))
        self._entry = ctk.CTkEntry(
            add_row, placeholder_text="Add a task... e.g. gym tomorrow 6pm", height=32, corner_radius=8,
            fg_color=PALETTE["bg"], border_color=PALETTE["line_soft"], text_color=PALETTE["text"],
            placeholder_text_color=PALETTE["text_faint"], font=font("ui", 11),
        )
        self._entry.pack(side="left", fill="x", expand=True)
        self._entry.bind("<Return>", lambda _event: self._add_task())
        self._add_btn = ctk.CTkButton(
            add_row, text="+", width=32, height=32, corner_radius=8, fg_color=PALETTE["blue"], hover_color=ACCENT,
            font=font("ui", 16, "bold"), text_color=PALETTE["text"], command=self._add_task,
        )
        self._add_btn.pack(side="left", padx=(6, 0))
        self._busy = False
        todoist.add_change_listener(lambda: self.frame.after(0, lambda: self.refresh(force=True)))
        self.refresh()
        self._schedule()

    @staticmethod
    def _badge(parent, text: str, color: str) -> ctk.CTkLabel:
        label = ctk.CTkLabel(
            parent, text=text, font=font("mono", 8, "bold"), text_color=color, fg_color=PALETTE["surface_soft"], corner_radius=8, height=20,
        )
        label.pack(side="left", padx=(0, 6), ipadx=6)
        return label

    def _schedule(self) -> None:
        self.frame.after(self.REFRESH_MS, lambda: (self.refresh(), self._schedule()))

    def _clear(self) -> None:
        for child in self._list.winfo_children():
            child.destroy()

    def _message(self, title: str, body: str, button: tuple[str, object] | None = None) -> None:
        self._clear()
        ctk.CTkLabel(self._list, text=title, font=font("display", 10, "bold"), text_color=PALETTE["cyan_soft"]).pack(anchor="w", padx=8, pady=(10, 2))
        ctk.CTkLabel(
            self._list, text=body, font=font("ui", 11), text_color=PALETTE["text_muted"], wraplength=230, justify="left", anchor="w",
        ).pack(anchor="w", padx=8)
        if button:
            ctk.CTkButton(
                self._list, text=button[0], height=32, corner_radius=8, fg_color=PALETTE["blue"], hover_color=ACCENT,
                border_width=1, border_color=ACCENT, font=font("display", 10, "bold"), text_color=PALETTE["text"], command=button[1],
            ).pack(anchor="w", padx=8, pady=(12, 4))

    def refresh(self, force: bool = False) -> None:
        if not todoist.todoist_configured():
            self._due_badge.configure(text="NOT CONNECTED")
            self._overdue_badge.pack_forget()
            self._entry.configure(state="disabled")
            self._message(
                "CONNECT YOUR TASKS",
                "Link Todoist so ULTRON can read your agenda, add tasks by voice and check them off.",
                ("CONNECT TODOIST", self.open_connect_dialog),
            )
            return
        self._entry.configure(state="normal")
        if not self._overdue_badge.winfo_ismapped():
            self._overdue_badge.pack(side="left", padx=(0, 6), ipadx=6)
        self._refresh_btn.configure(text="···")
        _run_async(self.frame, lambda: todoist.get_tasks(force=force), self._render)

    def _render(self, tasks, error) -> None:
        self._refresh_btn.configure(text="⟳")
        if error is not None:
            self._message("TODOIST UNREACHABLE", str(error), ("RECONNECT", self.open_connect_dialog) if "token" in str(error).lower() else None)
            return
        today = dt.date.today()
        agenda = todoist.tasks_for_today(tasks, today)
        overdue = sum(1 for task in agenda if task.is_overdue(today))
        self._due_badge.configure(text=f"{len(agenda) - overdue} DUE TODAY")
        self._overdue_badge.configure(text=f"{overdue} OVERDUE")
        self._clear()
        if not agenda:
            ctk.CTkLabel(self._list, text="✦ All clear for today", font=font("ui", 12), text_color=PALETTE["green"]).pack(anchor="w", padx=8, pady=(10, 6))
            upcoming = [task for task in todoist.sort_tasks(tasks, today) if task.due_date][:4]
            if upcoming:
                ctk.CTkLabel(self._list, text="UPCOMING", font=font("mono", 8, "bold"), text_color=PALETTE["text_faint"]).pack(anchor="w", padx=8, pady=(6, 2))
            for task in upcoming:
                self._task_row(task, today, dim=True)
            return
        for task in agenda[:30]:
            self._task_row(task, today)

    def _task_row(self, task: todoist.TodoistTask, today: dt.date, dim: bool = False) -> None:
        row = ctk.CTkFrame(self._list, fg_color="transparent", corner_radius=8)
        row.pack(fill="x", pady=1)
        color = PRIORITY_COLORS.get(task.display_priority, PALETTE["line_soft"])
        check = ctk.CTkButton(
            row, text="", width=18, height=18, corner_radius=9, fg_color="transparent", hover_color=color,
            border_width=2, border_color=color, command=lambda: self._complete(task, row),
        )
        check.pack(side="left", padx=(6, 10), pady=6, anchor="n")
        text_box = ctk.CTkFrame(row, fg_color="transparent")
        text_box.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(
            text_box, text=task.content, font=font("ui", 12), text_color=PALETTE["text_muted"] if dim else PALETTE["text"],
            wraplength=200, justify="left", anchor="w",
        ).pack(anchor="w", fill="x")
        meta = []
        if task.is_overdue(today):
            meta.append(f"OVERDUE · {task.due_string or task.due_date}")
        elif task.due_time:
            meta.append(task.due_time)
        elif dim and task.due_date:
            meta.append(task.due_string or task.due_date)
        if task.is_recurring:
            meta.append("↻")
        if task.project and task.project.lower() != "inbox":
            meta.append(f"# {task.project}")
        if meta:
            ctk.CTkLabel(
                text_box, text="  ".join(meta), font=font("mono", 8), anchor="w",
                text_color=PALETTE["red"] if task.is_overdue(today) else PALETTE["text_faint"],
            ).pack(anchor="w")
        row.bind("<Enter>", lambda _e: row.configure(fg_color=PALETTE["surface_soft"]))
        row.bind("<Leave>", lambda _e: row.configure(fg_color="transparent"))

    def _complete(self, task: todoist.TodoistTask, row) -> None:
        row.configure(fg_color=PALETTE["surface_soft"])
        for child in row.winfo_children():
            if isinstance(child, ctk.CTkButton):
                child.configure(fg_color=PALETTE["green"], border_color=PALETTE["green"], state="disabled")

        def done(_result, error):
            if error is not None:
                self._on_log(f"Todoist: {error}", "error")
                self.refresh(force=True)
            else:
                self._on_log(f"Completed task: {task.content}", "ok")

        _run_async(self.frame, lambda: todoist.complete_task(task.id), done)

    def _add_task(self) -> None:
        text = self._entry.get().strip()
        if not text or not todoist.todoist_configured():
            return
        content, due = todoist.split_due_phrase(text)
        self._entry.delete(0, "end")

        def done(_result, error):
            if error is not None:
                self._on_log(f"Todoist: {error}", "error")
            else:
                self._on_log(f"Added task: {content}" + (f" (due {due})" if due else ""), "ok")

        _run_async(self.frame, lambda: todoist.add_task(content, due_string=due), done)

    def open_connect_dialog(self) -> None:
        TodoistConnectDialog(self.frame.winfo_toplevel(), on_connected=lambda: self.refresh(force=True), on_log=self._on_log)


class TodoistConnectDialog(ctk.CTkToplevel):
    def __init__(self, master, *, on_connected, on_log):
        super().__init__(master)
        self.title("Connect Todoist")
        self.geometry("460x330")
        self.resizable(False, False)
        self.configure(fg_color=PALETTE["bg"])
        self.transient(master)
        self.after(50, self.grab_set)
        self._on_connected = on_connected
        self._on_log = on_log

        ctk.CTkLabel(self, text="CONNECT TODOIST", font=font("display", 16, "bold"), text_color=ACCENT).pack(anchor="w", padx=24, pady=(22, 6))
        steps = (
            "1. Open Todoist → Settings → Integrations → Developer.\n"
            "2. Copy your personal API token.\n"
            "3. Paste it below. It's saved only in your local .env file."
        )
        ctk.CTkLabel(self, text=steps, font=font("ui", 12), text_color=PALETTE["text_muted"], justify="left").pack(anchor="w", padx=24)
        ctk.CTkButton(
            self, text="Open Todoist settings ↗", height=28, fg_color="transparent", hover_color=PALETTE["surface_soft"],
            text_color=PALETTE["cyan_soft"], font=font("ui", 11), command=lambda: webbrowser.open(TODOIST_SETTINGS_URL),
        ).pack(anchor="w", padx=18, pady=(6, 10))
        self._entry = ctk.CTkEntry(
            self, show="•", placeholder_text="API token", height=36, corner_radius=8, fg_color=PALETTE["surface"],
            border_color=PALETTE["line_soft"], text_color=PALETTE["text"], font=font("mono", 11),
        )
        self._entry.pack(fill="x", padx=24)
        self._entry.bind("<Return>", lambda _e: self._save())
        self._status = ctk.CTkLabel(self, text="", font=font("ui", 11), text_color=PALETTE["text_muted"], wraplength=400, justify="left")
        self._status.pack(anchor="w", padx=24, pady=(8, 0))
        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.pack(fill="x", padx=24, pady=(10, 18), side="bottom")
        self._save_btn = ctk.CTkButton(
            buttons, text="CONNECT", height=36, corner_radius=8, fg_color=PALETTE["blue"], hover_color=ACCENT,
            border_width=1, border_color=ACCENT, font=font("display", 11, "bold"), command=self._save,
        )
        self._save_btn.pack(side="right")
        ctk.CTkButton(
            buttons, text="Cancel", height=36, width=90, corner_radius=8, fg_color="transparent", hover_color=PALETTE["surface_soft"],
            text_color=PALETTE["text_muted"], command=self.destroy,
        ).pack(side="right", padx=(0, 8))
        self.after(120, self._entry.focus_set)

    def _save(self) -> None:
        token = self._entry.get().strip()
        if not token:
            self._status.configure(text="Paste your token first.", text_color=PALETTE["amber"])
            return
        self._save_btn.configure(state="disabled", text="CHECKING...")
        self._status.configure(text="Verifying with Todoist...", text_color=PALETTE["text_muted"])

        def verify():
            tasks = todoist.TodoistClient(token).fetch_active_tasks()
            todoist.save_todoist_token(token)
            return len(tasks)

        def done(count, error):
            if not self.winfo_exists():
                return
            if error is not None:
                self._save_btn.configure(state="normal", text="CONNECT")
                self._status.configure(text=str(error), text_color=PALETTE["red"])
                return
            self._on_log(f"Todoist connected - {count} active tasks found", "ok")
            self._on_connected()
            self.destroy()

        _run_async(self, verify, done)


# --------------------------------------------------------- quick actions ---

QUICK_ACTIONS = (
    ("☀", "WEATHER", "what's the weather"),
    ("◷", "BRIEFING", "daily briefing"),
    ("✓", "MY TASKS", "what are my tasks for today"),
    ("▣", "SCREENSHOT", "take screenshot"),
    ("◉", "READ SCREEN", "describe my screen"),
    ("❐", "CLIPBOARD", "summarize clipboard"),
    ("♫", "PLAY MUSIC", "play music"),
    ("»", "NEXT SONG", "next song"),
    ("✎", "MY NOTES", "read notes"),
    ("▤", "FR NEWS", "what's going on in france"),
    ("✧", "AI NEWS", "latest ai news"),
    ("⏻", "LOCK PC", "lock screen"),
)


class QuickActionsCard:
    def __init__(self, parent, *, on_command, columns: int = 3):
        self.frame, _header = neon_card(parent, "QUICK ACTIONS", "ONE TAP")
        grid = ctk.CTkFrame(self.frame, fg_color="transparent")
        grid.pack(fill="x", padx=12, pady=(2, 14))
        for col in range(columns):
            grid.grid_columnconfigure(col, weight=1, uniform="qa")
        for index, (glyph, label, command) in enumerate(QUICK_ACTIONS):
            tile = ctk.CTkFrame(grid, width=84, height=58, corner_radius=10, fg_color=PALETTE["surface"], border_width=1, border_color=PALETTE["line"])
            tile.grid(row=index // columns, column=index % columns, padx=3, pady=3, sticky="ew")
            tile.pack_propagate(False)
            icon = ctk.CTkLabel(tile, text=glyph, font=font("ui", 17), text_color=PALETTE["cyan_soft"], height=22)
            icon.pack(pady=(7, 0))
            text = ctk.CTkLabel(tile, text=label, font=font("mono", 8, "bold"), text_color=PALETTE["text_muted"], height=14)
            text.pack()
            self._wire_tile(tile, icon, text, lambda c=command: on_command(c))

    @staticmethod
    def _wire_tile(tile, icon, text, action) -> None:
        def enter(_event):
            tile.configure(border_color=ACCENT, fg_color=PALETTE["surface_soft"])
            icon.configure(text_color=PALETTE["magenta"])
            text.configure(text_color=PALETTE["cyan_hot"])

        def leave(_event):
            tile.configure(border_color=PALETTE["line"], fg_color=PALETTE["surface"])
            icon.configure(text_color=PALETTE["cyan_soft"])
            text.configure(text_color=PALETTE["text_muted"])

        def click(_event):
            tile.configure(border_color=PALETTE["magenta"])
            action()

        for widget in (tile, icon, text):
            widget.bind("<Enter>", enter)
            widget.bind("<Leave>", leave)
            widget.bind("<Button-1>", click)
            widget.configure(cursor="hand2")


# ---------------------------------------------------------------- vitals ---


def draw_ring_gauge(canvas, cx: float, cy: float, radius: float, value: float, label: str, text: str, color: str) -> None:
    """A neon ring gauge: dim track, glowing value arc, centered readout."""

    value = max(0.0, min(1.0, value))
    box = (cx - radius, cy - radius, cx + radius, cy + radius)
    canvas.create_oval(*box, outline=PALETTE["line"], width=5)
    if value > 0.005:
        extent = -359.9 * value
        glow = (cx - radius - 2, cy - radius - 2, cx + radius + 2, cy + radius + 2)
        canvas.create_arc(*glow, start=90, extent=extent, style="arc", outline=PALETTE["blue"], width=9)
        canvas.create_arc(*box, start=90, extent=extent, style="arc", outline=color, width=4)
        angle = math.radians(90 + extent)
        tip_x, tip_y = cx + radius * math.cos(angle), cy - radius * math.sin(angle)
        canvas.create_oval(tip_x - 3, tip_y - 3, tip_x + 3, tip_y + 3, fill=PALETTE["cyan_hot"], outline="")
    canvas.create_text(cx, cy - 1, text=text, fill=PALETTE["text"], font=font("display", 10, "bold"))
    canvas.create_text(cx, cy + radius + 13, text=label, fill=PALETTE["text_muted"], font=font("mono", 7, "bold"))


def _gauge_color(value: float) -> str:
    if value > 0.85:
        return PALETTE["red"]
    if value > 0.65:
        return PALETTE["amber"]
    return PALETTE["cyan_soft"]


def _rate(bytes_per_second: float) -> str:
    for unit in ("B/s", "KB/s", "MB/s"):
        if bytes_per_second < 1024:
            return f"{bytes_per_second:.0f} {unit}"
        bytes_per_second /= 1024
    return f"{bytes_per_second:.1f} GB/s"


class VitalsCard:
    def __init__(self, parent):
        self.frame, _header = neon_card(parent, "SYSTEM VITALS", "LIVE")
        self.canvas = tk.Canvas(self.frame, height=96, bg=CARD_BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="x", padx=10, pady=(4, 0))
        self._net = ctk.CTkLabel(self.frame, text="NET  ↓ --   ↑ --", font=font("mono", 9, "bold"), text_color=PALETTE["text_muted"])
        self._net.pack(anchor="w", padx=18, pady=(2, 12))
        self._last_net = psutil.net_io_counters()
        self._last_time = time.time()
        self.canvas.bind("<Configure>", lambda _e: self.update())

    def update(self) -> None:
        cpu = psutil.cpu_percent() / 100
        ram = psutil.virtual_memory().percent / 100
        try:
            disk = psutil.disk_usage(os.path.abspath(os.sep)).percent / 100
        except OSError:
            disk = 0.0
        battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        gauges = [("CPU", cpu, f"{cpu * 100:.0f}%"), ("RAM", ram, f"{ram * 100:.0f}%"), ("DISK", disk, f"{disk * 100:.0f}%")]
        if battery is not None:
            gauges.append(("POWER" if battery.power_plugged else "BATTERY", battery.percent / 100, f"{battery.percent:.0f}%"))
        width = max(self.canvas.winfo_width(), 240)
        self.canvas.delete("all")
        slot = width / len(gauges)
        for index, (label, value, text) in enumerate(gauges):
            if label in ("BATTERY", "POWER"):
                color = PALETTE["red"] if value < 0.2 else PALETTE["green"]
            else:
                color = _gauge_color(value)
            draw_ring_gauge(self.canvas, slot * index + slot / 2, 40, 26, value, label, text, color)

        now = time.time()
        net = psutil.net_io_counters()
        elapsed = max(now - self._last_time, 0.001)
        down = (net.bytes_recv - self._last_net.bytes_recv) / elapsed
        up = (net.bytes_sent - self._last_net.bytes_sent) / elapsed
        self._last_net, self._last_time = net, now
        self._net.configure(text=f"NET  ↓ {_rate(down)}   ↑ {_rate(up)}")


__all__ = [
    "GreetingCard",
    "QUICK_ACTIONS",
    "QuickActionsCard",
    "TodoistConnectDialog",
    "TodoistPanel",
    "VitalsCard",
    "draw_ring_gauge",
    "greeting_for_hour",
    "neon_card",
]
