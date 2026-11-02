"""News page: live French and AI headlines, click to open the full article."""

from __future__ import annotations

import webbrowser

import customtkinter as ctk

from ultron.integrations import news
from ultron.integrations.url_safety import normalize_web_url
from ultron.ui.dashboard_widgets import _run_async, neon_card
from ultron.ui.ui_theme import PALETTE, font

REFRESH_MS = 10 * 60 * 1000
COLUMNS = (
    ("france", "FRANCE", "franceinfo · Le Monde", "what's going on in france"),
    ("ai", "ARTIFICIAL INTELLIGENCE", "MIT Technology Review · The Verge · TechCrunch", "latest ai news"),
)


class NewsColumn:
    def __init__(self, parent, topic_key: str, title: str, credits: str, voice_command: str, on_command):
        self.topic_key = topic_key
        self.frame, header = neon_card(parent, title, "LIVE")
        ctk.CTkButton(
            header, text="⟳", width=26, height=22, corner_radius=6, fg_color="transparent", hover_color=PALETTE["surface_soft"],
            text_color=PALETTE["text_muted"], font=font("ui", 13), command=lambda: self.refresh(force=True),
        ).pack(side="right")
        ctk.CTkButton(
            header, text="🔊 READ ALOUD", height=22, corner_radius=6, fg_color=PALETTE["blue"], hover_color=PALETTE["cyan"],
            text_color=PALETTE["text"], font=font("mono", 8, "bold"), command=lambda: on_command(voice_command),
        ).pack(side="right", padx=(0, 6))
        self._status = ctk.CTkLabel(self.frame, text=f"Sources: {credits}", font=font("mono", 8), text_color=PALETTE["text_faint"], anchor="w")
        self._status.pack(fill="x", padx=18, pady=(0, 6))
        self._credits = credits
        self._list = ctk.CTkScrollableFrame(
            self.frame, fg_color="transparent", scrollbar_button_color=PALETTE["line"], scrollbar_button_hover_color=PALETTE["line_soft"],
        )
        self._list.pack(fill="both", expand=True, padx=8, pady=(0, 12))
        self._title_labels: list[ctk.CTkLabel] = []
        self._wrap = 440
        self._list.bind("<Configure>", self._on_resize)

    def _on_resize(self, event) -> None:
        wrap = max(220, event.width - 40)
        if abs(wrap - self._wrap) < 12:
            return
        self._wrap = wrap
        for label in self._title_labels:
            if label.winfo_exists():
                label.configure(wraplength=wrap)

    def refresh(self, force: bool = False) -> None:
        self._status.configure(text=f"Sources: {self._credits}  ·  updating...")
        _run_async(self.frame, lambda: news.fetch_topic(self.topic_key, force=force), self._render)

    def _render(self, result, error) -> None:
        for child in self._list.winfo_children():
            child.destroy()
        self._title_labels = []
        if error is not None:
            self._status.configure(text=f"Sources: {self._credits}")
            ctk.CTkLabel(self._list, text=str(error), font=font("ui", 12), text_color=PALETTE["red"], wraplength=420, justify="left").pack(anchor="w", padx=8, pady=10)
            return
        headlines, failed = result
        note = f"  ·  unavailable: {', '.join(failed)}" if failed else ""
        self._status.configure(text=f"Sources: {self._credits}{note}")
        for headline in headlines[:25]:
            self._row(headline)

    def _row(self, headline: news.Headline) -> None:
        row = ctk.CTkFrame(self._list, fg_color="transparent", corner_radius=8, cursor="hand2")
        row.pack(fill="x", pady=2)
        meta = ctk.CTkLabel(
            row, text=f"{headline.source.upper()}  ·  {headline.age_label()}", font=font("mono", 8, "bold"),
            text_color=PALETTE["cyan_soft"], anchor="w", cursor="hand2",
        )
        meta.pack(anchor="w", padx=10, pady=(6, 0))
        title = ctk.CTkLabel(
            row, text=headline.title, font=font("ui", 13), text_color=PALETTE["text"], wraplength=self._wrap, justify="left", anchor="w", cursor="hand2",
        )
        title.pack(anchor="w", fill="x", padx=10, pady=(0, 6))
        self._title_labels.append(title)
        url = normalize_web_url(headline.link)

        def open_article(_event=None):
            if url:
                webbrowser.open(url)

        for widget in (row, meta, title):
            widget.bind("<Button-1>", open_article)
            widget.bind("<Enter>", lambda _e: (row.configure(fg_color=PALETTE["surface_soft"]), title.configure(text_color=PALETTE["cyan_hot"])))
            widget.bind("<Leave>", lambda _e: (row.configure(fg_color="transparent"), title.configure(text_color=PALETTE["text"])))


def build_news_page(parent, *, on_command) -> ctk.CTkFrame:
    frame = ctk.CTkFrame(parent, fg_color="transparent")
    frame.grid_columnconfigure((0, 1), weight=1, uniform="news")
    frame.grid_rowconfigure(1, weight=1)
    header = ctk.CTkFrame(frame, fg_color="transparent")
    header.grid(row=0, column=0, columnspan=2, padx=40, pady=(34, 14), sticky="ew")
    ctk.CTkLabel(header, text="NEWS BRIEFING", font=font("display", 26, "bold"), text_color=PALETTE["cyan"]).pack(anchor="w")
    ctk.CTkLabel(
        header,
        text="Headlines straight from the newsrooms' official feeds. Click a story to read the full article.",
        font=font("mono", 11),
        text_color=PALETTE["text_muted"],
    ).pack(anchor="w", pady=(6, 0))
    columns = []
    for index, (key, title, credits, command) in enumerate(COLUMNS):
        column = NewsColumn(frame, key, title, credits, command, on_command)
        column.frame.grid(row=1, column=index, padx=(40 if index == 0 else 10, 10 if index == 0 else 40), pady=(0, 30), sticky="nsew")
        columns.append(column)

    def refresh_all(force: bool = False):
        for column in columns:
            column.refresh(force=force)

    def schedule():
        refresh_all()
        frame.after(REFRESH_MS, schedule)

    frame.after(200, schedule)
    frame._news_columns = columns  # type: ignore[attr-defined]
    return frame


__all__ = ["build_news_page"]
