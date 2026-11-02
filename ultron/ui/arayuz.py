"""ULTRON desktop UI - cyber hologram interface."""

from __future__ import annotations

import sys

for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass

import datetime
import math
import os
import subprocess
import threading
import time

import customtkinter as ctk
import psutil
import pystray
from PIL import Image, ImageDraw, ImageTk

from ultron.app.main import set_ui_callback, start_jarvis
from ultron.audio.ses_motoru import speak as ultron_speak
from ultron.audio.ses_motoru import stop_speaking
from ultron.audio.spectrum_monitor import get_spectrum, get_spectrum_monitor
from ultron.health.observability import build_latency_snapshot, build_slo_report
from ultron.integrations.llm_fallback import describe_ai_status
from ultron.plugins.permission_profiles import get_active_permission_profile
from ultron.runtime import clap_trigger, wake_listener
from ultron.runtime.jarvis_runtime import submit_text_command
from ultron.runtime.ui_bridge import TIP_DONE, TIP_PREFIX
from ultron.runtime.wake_listener import get_mic_level
from ultron.ui.dashboard_widgets import GreetingCard, QuickActionsCard, TodoistPanel, VitalsCard, neon_card
from ultron.ui.news_page import build_news_page
from ultron.ui.orb_view import PlasmaOrbView
from ultron.ui.tip_popup import TipPopup
from ultron.ui.ui_hud_effects import (
    add_terminal_corners,
    draw_background_depth,
    draw_equalizer,
    draw_mini_orb,
    draw_waveform,
)
from ultron.ui.ui_log_events import infer_log_kind, normalize_log_event
from ultron.ui.ui_navigation import build_sidebar, refresh_sidebar
from ultron.ui.ui_onboarding import show_onboarding
from ultron.ui.ui_pages import PAGE_TITLES, build_info_page, refresh_info_pages
from ultron.ui.ui_state import get_state_profile, infer_state_from_message
from ultron.ui.ui_theme import PALETTE, font

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("dark-blue")

BG = PALETTE["bg"]
PANEL = PALETTE["surface"]
TERMINAL_BG = PALETTE["surface_glass"]
BLUE = PALETTE["cyan"]
BLUE_DIM = PALETTE["surface_soft"]
SOFT_LINE = PALETTE["line_soft"]
GREEN = PALETTE["green"]
AMBER = PALETTE["amber"]
RED = PALETTE["red"]
TEXT_DIM = PALETTE["text_muted"]
TEXT = PALETTE["text"]
LINE = PALETTE["line"]
STARTUP_GREETING = "Good day. All systems are ready."
MAGENTA = PALETTE["magenta"]
DIRECT_LISTEN_STATUS = "LISTENING - JUST SPEAK"
DIRECT_LISTEN_SUBTITLE = "I'm listening. Just talk to me, no need to say my name."
VOICE_HINTS = (
    "Ultron, what's on my agenda?",
    "What's going on in France?",
    "Latest news on AI agents",
    "Add task call mom tomorrow at 6pm",
    "Mark gym as done",
    "What's the weather?",
)


def _detect_gpu_name() -> str:
    """Best-effort GPU name lookup for the telemetry bar - static, queried once."""

    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_VideoController | Select-Object -First 1).Name"],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        name = result.stdout.strip()
        return name if name else "N/A"
    except (OSError, subprocess.SubprocessError):
        return "N/A"


class JarvisApp(ctk.CTk):
    def __init__(self):
        _set_app_user_model_id()
        super().__init__()

        self.title(WINDOW_TITLE)
        self._set_window_icon()
        self.geometry("1600x900")
        self.minsize(1366, 768)
        self.configure(fg_color=BG)
        self.resizable(True, True)

        self._cmd_count = 0
        self._start_time = time.time()
        self._drag_x = 0
        self._drag_y = 0
        self._jarvis_started = False
        self._runtime_value_labels = {}
        self._runtime_status_label = None
        self._runtime_count_label = None
        self._runtime_latency_label = None
        self._ring_angle = 0
        self._signal_phase = 0.0
        self._mic_level_smoothed = 0.0
        self._mini_orb_phase = 0.0
        self._assistant_state = "BOOTING"
        self._state_profile = get_state_profile("BOOTING")
        self._pages, self._nav_canvases = {}, {}
        self._active_page = "dashboard"
        self._hover_page = None
        self._tray_icon = None
        self._direct_listening = False

        self._build_ui()
        self.set_assistant_state("BOOTING", log_event=False)
        self.after(900, lambda: self.set_assistant_state("STANDBY", log_event=False) if self._assistant_state == "BOOTING" else None)
        self._start_updates()
        self._start_onboarding_or_jarvis()
        self._setup_tray_icon()
        self.protocol("WM_DELETE_WINDOW", self._hide_to_tray)

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._shell = ctk.CTkFrame(self, fg_color=BG, corner_radius=12, border_width=1, border_color=LINE)
        self._shell.grid(row=0, column=0, padx=10, pady=8, sticky="nsew")
        self._shell.grid_columnconfigure(0, weight=1)
        self._shell.grid_rowconfigure(1, weight=1)
        self._build_titlebar()
        self._build_center_stage()
        self._build_bottombar()

    def _build_titlebar(self):
        bar = ctk.CTkFrame(self._shell, fg_color=BG, corner_radius=12, height=68, border_width=1, border_color=SOFT_LINE)
        bar.grid(row=0, column=0, sticky="ew")
        bar.grid_propagate(False)
        bar.grid_columnconfigure(1, weight=1)

        brand = ctk.CTkFrame(bar, fg_color="transparent")
        brand.grid(row=0, column=0, padx=24, pady=8, sticky="w")
        self._draw_mini_orb(brand, size=24).pack(side="left", padx=(0, 12))
        ctk.CTkLabel(
            brand,
            text="ULTRON CYBER INTERFACE",
            font=font("display", 12, "bold"),
            text_color=TEXT,
        ).pack(side="left")

        clock_widget = ctk.CTkFrame(bar, fg_color=PANEL, corner_radius=8, border_width=1, border_color=BLUE, width=240, height=52)
        clock_widget.grid(row=0, column=1, pady=8)
        clock_widget.grid_propagate(False)
        ctk.CTkLabel(clock_widget, text="LOCAL TIME", font=font("mono", 8, "bold"), text_color=TEXT_DIM).pack(pady=(6, 0))
        self._clock_display = ctk.CTkLabel(clock_widget, text="00:00:00", font=font("display", 20, "bold"), text_color=BLUE)
        self._clock_display.pack()
        self._date_label = ctk.CTkLabel(clock_widget, text="INITIALIZING", font=font("mono", 8, "bold"), text_color=TEXT_DIM)
        self._date_label.pack(pady=(0, 6))

        controls = ctk.CTkFrame(bar, fg_color="transparent")
        controls.grid(row=0, column=2, padx=18, pady=6, sticky="e")
        for text, hover, command in [
            ("−", BLUE_DIM, self.iconify),
            ("□", BLUE_DIM, self._toggle_maximize),
            ("✕", "#42165C", self._hide_to_tray),
        ]:
            ctk.CTkButton(
                controls,
                text=text,
                width=36,
                height=28,
                fg_color="#14071C",
                hover_color=hover,
                border_width=1,
                border_color=BLUE,
                corner_radius=5,
                font=font("ui", 13),
                text_color=BLUE,
                command=command,
            ).pack(side="left", padx=5)

        bar.bind("<ButtonPress-1>", self._drag_start)
        bar.bind("<B1-Motion>", self._drag_move)
        for widget in (clock_widget, self._clock_display, self._date_label):
            widget.bind("<ButtonPress-1>", self._drag_start)
            widget.bind("<B1-Motion>", self._drag_move)

    def _build_center_stage(self):
        stage = ctk.CTkFrame(self._shell, fg_color=BG, corner_radius=0)
        stage.grid(row=1, column=0, sticky="nsew")
        stage.grid_columnconfigure(1, weight=1)
        stage.grid_rowconfigure(0, weight=1)

        self._build_sidebar(stage)

        content = ctk.CTkFrame(stage, fg_color=BG, corner_radius=0)
        content.grid(row=0, column=1, sticky="nsew")
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(0, weight=1)
        content.bind("<Configure>", self._draw_background)
        self._background = ctk.CTkCanvas(content, bg=BG, highlightthickness=0)
        self._background.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._content = content
        self._dashboard_page = ctk.CTkFrame(content, fg_color="transparent")
        self._dashboard_page.grid(row=0, column=0, sticky="nsew")
        page = self._dashboard_page
        page.grid_columnconfigure(0, weight=0, minsize=290)
        page.grid_columnconfigure(1, weight=1)
        page.grid_columnconfigure(2, weight=0, minsize=300)
        page.grid_rowconfigure(0, weight=1)

        self._build_left_column(page)
        self._build_core_column(page)
        self._build_right_column(page)

        self._add_log("ULTRON initialized", "info")
        self._add_log("Voice recognition active", "voice")
        self._add_log(STARTUP_GREETING, "ok")
        self._pages["dashboard"] = self._dashboard_page
        self._pages["news"] = build_news_page(content, on_command=self._run_command)
        for page_key in ["system", "modules", "integrations", "security", "settings"]:
            self._pages[page_key] = build_info_page(content, page_key)
        self._show_page("dashboard")

    def _build_left_column(self, page):
        left = ctk.CTkFrame(page, fg_color="transparent", width=290)
        left.grid(row=0, column=0, sticky="nsew", padx=(16, 6), pady=14)
        self._greeting_card = GreetingCard(left)
        self._greeting_card.frame.pack(fill="x")
        self._todoist_panel = TodoistPanel(left, on_log=self._add_log_threadsafe)
        self._todoist_panel.frame.pack(fill="both", expand=True, pady=(12, 0))

    def _build_core_column(self, page):
        core = ctk.CTkFrame(page, fg_color="transparent")
        core.grid(row=0, column=1, sticky="nsew", padx=6, pady=(10, 14))
        core.grid_columnconfigure(0, weight=1)
        core.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(core, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=10)
        ctk.CTkLabel(header, text="U.L.T.R.O.N", font=font("display", 13, "bold"), text_color=TEXT).pack(side="left")
        ctk.CTkFrame(header, fg_color=BLUE, width=36, height=2).pack(side="left", padx=10)
        ctk.CTkLabel(header, text="NEON PLASMA CORE", font=font("mono", 9, "bold"), text_color=TEXT_DIM).pack(side="left")
        self._voice_meter = ctk.CTkLabel(header, text="VOICE 00%", font=font("mono", 9, "bold"), text_color=TEXT_DIM)
        self._voice_meter.pack(side="right")
        ctk.CTkLabel(header, text="CORE READY", font=font("mono", 9, "bold"), text_color=GREEN).pack(side="right", padx=14)

        self._orb = PlasmaOrbView(core, background=BG, size=400, state_getter=lambda: self._assistant_state)
        # Double clap -> clap song on Spotify, only while this window is on screen.
        self._clap_armed = False
        if clap_trigger.start_clap_trigger() is not None:
            self.bind("<Map>", lambda _event: self._sync_clap(), add="+")
            self.bind("<Unmap>", lambda _event: self._sync_clap(), add="+")
        self._orb.canvas.grid(row=1, column=0, sticky="nsew", pady=(4, 0))
        self._orb.canvas.bind("<Button-1>", lambda _event: self._manual_activate(), add="+")
        self._tip_popup = TipPopup(core, background=BG, y=34)

        self._title_label = ctk.CTkLabel(core, text="U L T R O N", font=font("display", 44, "bold"), text_color=BLUE)
        self._title_label.grid(row=2, column=0, pady=(0, 2))
        self._subtitle_label = ctk.CTkLabel(
            core,
            text="I am a virtual assistant ULTRON, how may I help you?",
            font=font("mono", 13),
            text_color=TEXT_DIM,
        )
        self._subtitle_label.grid(row=3, column=0, pady=(0, 12))

        command_bar = ctk.CTkFrame(core, fg_color=PANEL, corner_radius=26, border_width=1, border_color=LINE, height=52)
        command_bar.grid(row=4, column=0, padx=40, pady=(0, 10), sticky="ew")
        command_bar.grid_columnconfigure(1, weight=1)
        self._mic_button = ctk.CTkButton(
            command_bar,
            text="●",
            width=40,
            height=40,
            corner_radius=20,
            fg_color=PALETTE["blue"],
            hover_color=BLUE,
            border_width=2,
            border_color=BLUE,
            font=font("ui", 16),
            text_color=PALETTE["cyan_hot"],
            command=self._manual_activate,
        )
        self._mic_button.grid(row=0, column=0, padx=(6, 8), pady=6)
        self._command_entry = ctk.CTkEntry(
            command_bar,
            placeholder_text="Ask ULTRON anything, or type a command...",
            height=38,
            border_width=0,
            fg_color=PANEL,
            text_color=TEXT,
            placeholder_text_color=PALETTE["text_faint"],
            font=font("ui", 13),
        )
        self._command_entry.grid(row=0, column=1, sticky="ew")
        self._command_entry.bind("<Return>", self._submit_command)
        ctk.CTkButton(
            command_bar,
            text="➤",
            width=40,
            height=40,
            corner_radius=20,
            fg_color="transparent",
            hover_color=BLUE_DIM,
            font=font("ui", 16),
            text_color=BLUE,
            command=self._submit_command,
        ).grid(row=0, column=2, padx=(4, 0))
        self._stop_button = ctk.CTkButton(
            command_bar,
            text="■",
            width=40,
            height=40,
            corner_radius=20,
            fg_color="transparent",
            hover_color="#280A3A",
            border_width=1,
            border_color=SOFT_LINE,
            font=font("ui", 13),
            text_color=TEXT_DIM,
            command=self._manual_stop,
        )
        self._stop_button.grid(row=0, column=3, padx=(4, 6))

        status_line = ctk.CTkFrame(core, fg_color="transparent")
        status_line.grid(row=5, column=0, pady=(0, 8))
        ctk.CTkFrame(status_line, fg_color=LINE, width=58, height=1).pack(side="left", padx=(0, 20), pady=9)
        self._status_label = ctk.CTkLabel(
            status_line,
            text="STANDBY - SAY ULTRON",
            font=font("mono", 11, "bold"),
            text_color=BLUE,
        )
        self._status_label.pack(side="left")
        ctk.CTkFrame(status_line, fg_color=LINE, width=58, height=1).pack(side="left", padx=(20, 0), pady=9)

        log_frame = ctk.CTkFrame(core, fg_color=TERMINAL_BG, corner_radius=10, border_width=1, border_color=LINE)
        log_frame.grid(row=6, column=0, padx=10, sticky="ew")
        log_frame.grid_columnconfigure(0, weight=1)
        log_frame.grid_columnconfigure(1, weight=0)
        add_terminal_corners(log_frame, accent=BLUE)
        self._log_box = ctk.CTkTextbox(
            log_frame,
            height=92,
            fg_color="transparent",
            font=font("mono", 10),
            text_color="#CE7AFF",
            activate_scrollbars=True,
            wrap="word",
        )
        self._log_box.grid(row=0, column=0, padx=12, pady=(22, 8), sticky="ew")
        self._log_box.configure(state="disabled")
        self._equalizer = ctk.CTkCanvas(log_frame, width=190, height=76, bg=TERMINAL_BG, highlightthickness=0)
        self._equalizer.grid(row=0, column=1, padx=(0, 30), pady=18)
        self._draw_equalizer()
        ctk.CTkLabel(log_frame, text="COMMAND STREAM", font=font("mono", 8, "bold"), text_color=TEXT_DIM, fg_color=TERMINAL_BG).place(x=30, y=5)

    def _build_right_column(self, page):
        right = ctk.CTkFrame(page, fg_color="transparent", width=300)
        right.grid(row=0, column=2, sticky="nsew", padx=(6, 16), pady=14)
        QuickActionsCard(right, on_command=self._run_command).frame.pack(fill="x")
        self._vitals = VitalsCard(right)
        self._vitals.frame.pack(fill="x", pady=(12, 0))
        hints, _header = neon_card(right, "TRY SAYING", "VOICE")
        hints.pack(fill="both", expand=True, pady=(12, 0))
        for phrase in VOICE_HINTS:
            chip = ctk.CTkButton(
                hints,
                text=f"“{phrase}”",
                anchor="w",
                height=26,
                corner_radius=8,
                fg_color="transparent",
                hover_color=PALETTE["surface_soft"],
                text_color=TEXT_DIM,
                font=font("ui", 11),
                command=lambda p=phrase: self._run_command(p.removeprefix("Ultron, ")),
            )
            chip.pack(fill="x", padx=10, pady=1)

    def _submit_command(self, _event=None):
        text = self._command_entry.get().strip()
        if text:
            self._command_entry.delete(0, "end")
            self._run_command(text)
        return "break"

    def _run_command(self, command: str):
        """Send a typed or clicked command through the normal command pipeline."""

        if submit_text_command(command):
            self.set_assistant_state("PROCESSING", detail=f"“{command}”", log_event=False)

    def _add_log_threadsafe(self, message: str, kind: str = "info"):
        self.after(0, lambda: self._add_log(message, kind))

    def _build_bottombar(self):
        bar = ctk.CTkFrame(self._shell, fg_color=BG, corner_radius=0, height=84, border_width=1, border_color=LINE)
        bar.grid(row=2, column=0, sticky="ew")
        bar.grid_propagate(False)
        for column, weight in [(0, 0), (1, 0), (2, 1), (3, 0), (4, 0)]:
            bar.grid_columnconfigure(column, weight=weight)

        status = ctk.CTkFrame(bar, fg_color="transparent")
        status.grid(row=0, column=0, padx=24, pady=8, sticky="w")
        ctk.CTkLabel(status, text="+  SYSTEM STATUS", font=font("mono", 8, "bold"), text_color=TEXT_DIM).pack(anchor="w")
        ctk.CTkLabel(status, text="ALL SYSTEMS OPERATIONAL", font=font("mono", 8, "bold"), text_color=BLUE).pack(anchor="w", pady=(6, 0))
        ctk.CTkFrame(bar, fg_color=SOFT_LINE, width=1, height=52).grid(row=0, column=1, sticky="w", pady=14)

        telemetry = ctk.CTkFrame(bar, fg_color="transparent")
        telemetry.grid(row=0, column=1, padx=34, pady=8, sticky="w")
        self._clock_label = self._mini_value(telemetry, "TIME", "00:00:00", BLUE)
        self._cpu_label = self._mini_value(telemetry, "CPU", "--%", AMBER)
        self._ram_label = self._mini_value(telemetry, "MEMORY", "--%", AMBER)
        self._gpu_label = self._mini_value(telemetry, "GPU", "Detecting...", TEXT_DIM)
        self.after(50, self._detect_gpu_async)

        self._wave_canvas = ctk.CTkCanvas(bar, width=230, height=48, bg=BG, highlightthickness=1, highlightbackground=LINE)
        self._wave_canvas.grid(row=0, column=2, padx=20, pady=12)
        self._draw_waveform()
        ctk.CTkFrame(bar, fg_color=SOFT_LINE, width=1, height=52).grid(row=0, column=3, sticky="w", pady=14)

        runtime = ctk.CTkFrame(bar, fg_color="transparent")
        runtime.grid(row=0, column=3, padx=24, pady=8, sticky="e")
        ai_status = describe_ai_status(os.environ)
        permission = get_active_permission_profile(os.environ)
        self._runtime_value_labels["permission_profile"] = self._mini_value(runtime, "PERMISSION", permission["label"], GREEN)
        self._runtime_status_label = self._mini_value(runtime, "POSTURE", build_slo_report()["status"].upper(), GREEN)
        self._runtime_count_label = self._mini_value(runtime, "EVENTS", f"{build_slo_report()['events_seen']}", BLUE)
        self._runtime_latency_label = self._mini_value(runtime, "LATENCY", f"{build_latency_snapshot()['average_ms']}ms", AMBER)
        self._cmd_label = self._mini_value(runtime, "COMMANDS", "0", BLUE)
        self._uptime_label = self._mini_value(runtime, "UPTIME", "00:00:00", AMBER)
        self._runtime_value_labels["ai_provider"] = self._mini_value(runtime, "AI", ai_status["provider"], BLUE)
        self._bottom_orb = self._draw_mini_orb(bar, size=58)
        self._bottom_orb.grid(row=0, column=4, padx=(8, 28), pady=8)
        self._draw_bottom_reactor()

    def _build_sidebar(self, parent):
        build_sidebar(parent, self._nav_canvases, self._show_page, self._set_nav_hover)
        refresh_sidebar(self._nav_canvases, self._active_page, self._hover_page)

    def _show_page(self, page_key: str):
        self._active_page = page_key
        for key, frame in self._pages.items():
            if key == page_key:
                frame.grid(row=0, column=0, sticky="nsew")
            else:
                frame.grid_remove()
        refresh_sidebar(self._nav_canvases, page_key, self._hover_page)
        if page_key != "dashboard":
            title, subtitle = PAGE_TITLES[page_key]
            self._add_log(f"Opened {title.title()} page - {subtitle}", "info")

    def _set_nav_hover(self, page_key: str, active: bool):
        self._hover_page = page_key if active else None
        refresh_sidebar(self._nav_canvases, self._active_page, self._hover_page)

    def _manual_activate(self):
        """Click-to-talk: same effect as saying the wake word, for when
        speaking it isn't convenient or the mic keeps missing it."""

        if wake_listener.active:
            return

        def worker():
            ultron_speak("At your service, sir.")
            wake_listener.active = True

        threading.Thread(target=worker, daemon=True).start()

    def _manual_stop(self):
        """Immediately silence Ultron's current speech."""

        threading.Thread(target=stop_speaking, daemon=True).start()

    def _draw_mini_orb(self, parent, size=32):
        canvas = ctk.CTkCanvas(parent, width=size, height=size, bg=BG, highlightthickness=0)
        draw_mini_orb(canvas, size, palette=PALETTE, phase=self._mini_orb_phase)
        return canvas

    def _update_mic_level_smoothing(self):
        """Ease the shared activity level toward the real captured mic level.

        Uses the live spectrum stream when it is running, so the meters show
        an honest "is it hearing me" signal in every state; otherwise falls
        back to the wake listener's per-phrase level while in STANDBY.
        """

        target = 0.0
        monitor = get_spectrum_monitor()
        if monitor.running:
            target = get_spectrum().level
        elif self._assistant_state == "STANDBY":
            try:
                target = min(1.0, get_mic_level() * 3.0)
            except Exception:
                target = 0.0
        # Ease toward the target so real audio spikes read as a smooth
        # reaction rather than a jump cut every ~2 seconds.
        self._mic_level_smoothed += (target - self._mic_level_smoothed) * 0.25

    def _live_bands(self):
        frame = get_spectrum()
        return frame.bands if frame.level > 0.03 else None

    def _current_activity(self) -> float:
        return max(self._state_profile.signal_activity, self._mic_level_smoothed)

    def _draw_equalizer(self):
        draw_equalizer(self._equalizer, self._signal_phase, palette=PALETTE, activity=self._current_activity(), bands=self._live_bands())
        self._signal_phase = (self._signal_phase + 0.18 * self._state_profile.reactor_speed) % (math.pi * 2)
        self.after(90, self._draw_equalizer)

    def _draw_waveform(self):
        self._update_mic_level_smoothing()
        draw_waveform(self._wave_canvas, self._signal_phase, palette=PALETTE, activity=self._current_activity(), bands=self._live_bands())
        level = int(self._mic_level_smoothed * 100)
        self._voice_meter.configure(text=f"VOICE {level:02d}%", text_color=MAGENTA if level > 35 else BLUE if level > 8 else TEXT_DIM)
        self.after(70, self._draw_waveform)

    def _draw_bottom_reactor(self):
        draw_mini_orb(self._bottom_orb, 58, palette=PALETTE, phase=self._mini_orb_phase)
        self._mini_orb_phase = (self._mini_orb_phase + 0.08) % (math.pi * 2)
        self.after(90, self._draw_bottom_reactor)

    def _draw_background(self, _event=None):
        self.after_idle(lambda: draw_background_depth(self._background, palette=PALETTE))

    def _mini_value(self, parent, label: str, value: str, color: str):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.pack(side="left", padx=8)
        ctk.CTkLabel(frame, text=label, font=font("mono", 8, "bold"), text_color=TEXT_DIM).pack(anchor="w")
        value_label = ctk.CTkLabel(frame, text=value, font=font("mono", 10, "bold"), text_color=color)
        value_label.pack(anchor="w")
        return value_label

    def _detect_gpu_async(self):
        def worker():
            name = _detect_gpu_name()
            short_name = name.replace("(R)", "").replace("(TM)", "").strip()
            if len(short_name) > 18:
                short_name = short_name[:17] + "…"
            self.after(0, lambda: self._gpu_label.configure(text=short_name, text_color=AMBER))

        threading.Thread(target=worker, daemon=True).start()

    def set_assistant_state(self, state: str, detail: str | None = None, *, log_event: bool = True):
        profile = get_state_profile(state)
        self._assistant_state = profile.name
        self._state_profile = profile
        subtitle = detail or profile.subtitle
        status = profile.status
        if profile.name == "STANDBY" and self._direct_listening:
            # Window open: the main loop is already listening, no wake word needed.
            subtitle = detail or DIRECT_LISTEN_SUBTITLE
            status = DIRECT_LISTEN_STATUS
        self._title_label.configure(text=profile.title, text_color=profile.accent)
        self._subtitle_label.configure(text=subtitle)
        self._status_label.configure(text=status, text_color=MAGENTA if status == DIRECT_LISTEN_STATUS else profile.accent)
        if self._runtime_status_label is not None:
            self._runtime_status_label.configure(text=profile.name)
        if log_event:
            self._add_log(f"State changed to {profile.name}", "task")
        self._sync_clap()
    def _add_log(self, message: str, kind: str = "info"):
        event = normalize_log_event(message, kind)

        self._log_box.configure(state="normal")
        self._log_box.insert("end", f"> {event.message}\n")
        end_idx = self._log_box.index("end-1c")
        line_num = int(end_idx.split(".")[0])
        self._log_box.tag_add(event.kind, f"{line_num - 1}.0", f"{line_num}.0")
        self._log_box.tag_config(event.kind, foreground=event.color)
        self._log_box.configure(state="disabled")
        self._log_box.see("end")

        content = self._log_box.get("1.0", "end").split("\n")
        if len(content) > 18:
            self._log_box.configure(state="normal")
            self._log_box.delete("1.0", "2.0")
            self._log_box.configure(state="disabled")

    def _update_ui(self, message: str):
        message = message.strip()
        if not message:
            return
        if message.startswith(TIP_PREFIX):
            tip = message[len(TIP_PREFIX) :]
            self.after(0, lambda: self._tip_popup.show(tip))
            return
        if message == TIP_DONE:
            self.after(0, self._tip_popup.speaking_done)
            return
        lowered = message.lower()
        clean_message = message.replace("JARVIS:", "ULTRON:").strip()
        inferred_state = infer_state_from_message(clean_message)
        if inferred_state:
            self.after(0, lambda: self.set_assistant_state(inferred_state, detail=clean_message, log_event=False))
        log_kind = infer_log_kind(clean_message)
        self.after(0, lambda: self._add_log(clean_message, log_kind))
        if "ultron:" in lowered or "[cmd]" in lowered or "you:" in lowered:
            self.after(0, self._increment_command_count)
        if "ultron:" in lowered:
            self.after(1800, lambda: self.set_assistant_state("STANDBY", log_event=False))
        elif "error" in lowered or "failed" in lowered:
            self.after(2400, lambda: self.set_assistant_state("STANDBY", log_event=False))
        elif inferred_state == "STANDBY":
            self.after(1200, lambda: self.set_assistant_state("STANDBY", log_event=False))

    def _increment_command_count(self):
        self._cmd_count += 1
        self._cmd_label.configure(text=str(self._cmd_count))

    def _start_updates(self):
        self._update_clock()
        self._update_metrics()

    def _update_clock(self):
        now = datetime.datetime.now()
        clock = now.strftime("%H:%M:%S")
        days = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
        months = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
        date_text = f"{days[now.weekday()]}  {now.day} {months[now.month - 1]} {now.year}"

        self._clock_label.configure(text=clock)
        self._clock_display.configure(text=clock)
        self._date_label.configure(text=date_text)

        elapsed = int(time.time() - self._start_time)
        hours = str(elapsed // 3600).zfill(2)
        minutes = str((elapsed % 3600) // 60).zfill(2)
        seconds = str(elapsed % 60).zfill(2)
        self._uptime_label.configure(text=f"{hours}:{minutes}:{seconds}")

        self._sync_direct_listening()
        self._sync_clap()
        self.after(1000, self._update_clock)

    def _window_on_screen(self) -> bool:
        try:
            return self.state() in ("normal", "zoomed") and bool(self.winfo_viewable())
        except Exception:
            return False

    def _sync_clap(self):
        # Window on screen, and not while ULTRON is talking: its own voice
        # through the speakers must never count as claps.
        armed = self._window_on_screen() and getattr(self, "_assistant_state", "STANDBY") != "SPEAKING"
        if armed == getattr(self, "_clap_armed", False):
            return
        self._clap_armed = armed
        clap_trigger.set_clap_armed(armed)
        if armed and clap_trigger.clap_armed() and not getattr(self, "_clap_hint_shown", False):
            self._clap_hint_shown = True
            self._add_log("Clap twice to play your clap song", "voice")

    def _sync_direct_listening(self):
        """Listen without the wake word only while the dashboard is on screen.

        Minimized or hidden in the tray, ULTRON goes back to waiting for its
        name, so it never acts on conversations it isn't visibly part of.
        """

        enabled = self._window_on_screen() and wake_listener.direct_listen_allowed()
        if enabled == self._direct_listening:
            return
        self._direct_listening = enabled
        wake_listener.set_direct_listening(enabled)
        if enabled:
            self._add_log("Window open - listening directly, no wake word needed", "voice")
        else:
            self._add_log('Window hidden - say "Ultron" to wake me', "voice")
        if self._assistant_state == "STANDBY":
            self.set_assistant_state("STANDBY", log_event=False)

    def _update_metrics(self):
        cpu = psutil.cpu_percent()
        ram = psutil.virtual_memory().percent

        self._cpu_label.configure(text=f"{cpu:.0f}%")
        self._ram_label.configure(text=f"{ram:.0f}%")

        cpu_color = RED if cpu > 80 else AMBER if cpu > 60 else BLUE
        ram_color = RED if ram > 85 else AMBER if ram > 70 else BLUE
        self._cpu_label.configure(text_color=cpu_color)
        self._ram_label.configure(text_color=ram_color)
        self._refresh_runtime_labels()
        self._vitals.update()
        refresh_info_pages(self._pages)

        self.after(2000, self._update_metrics)

    def _start_jarvis(self):
        if self._jarvis_started:
            return
        self._jarvis_started = True
        set_ui_callback(self._update_ui)
        thread = threading.Thread(target=start_jarvis, daemon=True)
        thread.start()

    def _start_onboarding_or_jarvis(self):
        def launch():
            self._start_jarvis()

        wizard = show_onboarding(self, on_complete=launch)
        if wizard is None:
            self._start_jarvis()

    def _refresh_runtime_labels(self):
        permission = get_active_permission_profile(os.environ)
        if "permission_profile" in self._runtime_value_labels:
            self._runtime_value_labels["permission_profile"].configure(text=permission["label"], text_color=AMBER if permission["id"] == "safe" else GREEN)
        ai_status = describe_ai_status(os.environ)
        if "ai_provider" in self._runtime_value_labels:
            self._runtime_value_labels["ai_provider"].configure(text=ai_status["provider"])
        runtime_report = build_slo_report()
        if self._runtime_status_label is not None:
            self._runtime_status_label.configure(
                text=runtime_report["status"].upper(),
                text_color=GREEN if runtime_report["status"] == "healthy" else AMBER if runtime_report["status"] == "watch" else RED,
            )
        if self._runtime_count_label is not None:
            self._runtime_count_label.configure(text=f"{runtime_report['events_seen']}")
        if self._runtime_latency_label is not None:
            latency = build_latency_snapshot()
            self._runtime_latency_label.configure(text=f"{latency['average_ms']}ms")

    def _drag_start(self, event):
        self._drag_x = event.x_root - self.winfo_x()
        self._drag_y = event.y_root - self.winfo_y()

    def _drag_move(self, event):
        x = event.x_root - self._drag_x
        y = event.y_root - self._drag_y
        self.geometry(f"+{x}+{y}")

    def _toggle_maximize(self):
        if self.state() == "zoomed":
            self.state("normal")
        else:
            self.state("zoomed")

    def _set_window_icon(self):
        icon_path = os.path.join(os.path.dirname(__file__), "assets", "icon.ico")

        try:
            with Image.open(icon_path) as icon:
                icon.size = (256, 256)
                photo_source = icon.convert("RGBA")
            # Large + small renditions so the taskbar and Alt-Tab stay crisp.
            self._icon_photos = [ImageTk.PhotoImage(photo_source.resize((size, size), Image.LANCZOS)) for size in (256, 48, 32, 16)]
        except Exception as exc:
            self._icon_photos = []
            print(f"[WARN] Failed to load window icon image: {exc}")

        def apply():
            try:
                self.iconbitmap(icon_path)
                if self._icon_photos:
                    self.iconphoto(True, *self._icon_photos)
            except Exception as exc:
                print(f"[WARN] Failed to set window icon: {exc}")

        # customtkinter re-applies its own window styling shortly after
        # startup on Windows, which resets an icon set during __init__ -
        # (re)apply it after that settles, and once more for good measure.
        apply()
        self.after(300, apply)
        self.after(1000, apply)

    def _build_tray_image(self):
        size = 64
        icon_path = os.path.join(os.path.dirname(__file__), "assets", "icon.ico")
        try:
            with Image.open(icon_path) as icon:
                return icon.convert("RGBA").resize((size, size), Image.LANCZOS)
        except OSError:
            pass
        image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.ellipse((2, 2, size - 2, size - 2), fill="#100815", outline=BLUE, width=3)
        draw.text((size / 2, size / 2), "U", fill=BLUE, anchor="mm")
        return image

    def _setup_tray_icon(self):
        menu = pystray.Menu(
            pystray.MenuItem("Show Ultron", self._show_from_tray, default=True),
            pystray.MenuItem("Quit Ultron", self._quit_app),
        )
        self._tray_icon = pystray.Icon("ultron", self._build_tray_image(), "U.L.T.R.O.N", menu)
        threading.Thread(target=self._tray_icon.run, daemon=True).start()

    def _hide_to_tray(self):
        self.withdraw()
        self._add_log("Minimized to system tray. Say \"ultron\" any time.", "info")

    def _show_from_tray(self, *_args):
        self.after(0, self._restore_window)

    def _restore_window(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def destroy(self):
        orb = getattr(self, "_orb", None)
        if orb is not None:
            orb.stop()
        super().destroy()

    def _quit_app(self, *_args):
        get_spectrum_monitor().stop()
        if self._tray_icon is not None:
            self._tray_icon.stop()
        self.after(0, self.destroy)

WINDOW_TITLE = "ULTRON Neon Interface"
APP_USER_MODEL_ID = "OpenJarvis.Ultron.Desktop"


def _set_app_user_model_id() -> None:
    """Give ULTRON its own taskbar identity.

    Without this Windows groups the window under python.exe and shows the
    Python logo on the taskbar instead of ULTRON's icon.
    """

    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass
_SINGLE_INSTANCE_MUTEX = "Local\\UltronDesktopSingleInstance"
_instance_handle = None


def acquire_single_instance() -> bool:
    """Return False if another ULTRON window is already running (Windows only).

    Two copies would fight over the microphone and show two tray icons, so a
    second launch hands focus to the running window and exits instead.
    """

    global _instance_handle
    if os.name != "nt":
        return True
    import ctypes

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    _instance_handle = kernel32.CreateMutexW(None, False, _SINGLE_INSTANCE_MUTEX)
    already_running = kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS
    if already_running:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
    return not already_running


def main() -> int:
    if not acquire_single_instance():
        print("ULTRON is already running - showing the existing window.")
        return 0
    app = JarvisApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
