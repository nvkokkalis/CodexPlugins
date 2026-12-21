"""Read-only, live checklist for a single Codex conversation."""

import sqlite3
import tkinter as tk
from collections import Counter
from tkinter import font, ttk

import board


BG, SURFACE, RULE = "#111419", "#171b22", "#2a313c"
TEXT, MUTED = "#f2f5fa", "#abb6c6"
GREEN, CYAN, GOLD = "#70dca6", "#78d8ff", "#ffcb75"
STATES = {
    "done": ("✓", GREEN),
    "active": ("▶", CYAN),
    "pending": ("○", MUTED),
    "blocked": ("!", GOLD),
    "skipped": ("−", "#929eb1"),
}


def progress(snapshot):
    """Match the terminal's completion denominator. A skipped task never counts as done."""
    counts = Counter(task["status"] for task in snapshot["tasks"])
    total = len(snapshot["tasks"]) - counts["skipped"]
    done = counts["done"]
    label = f"{done} of {total} completed" if total else "All tasks skipped"
    if snapshot["paused"]:
        label = "Paused  ·  " + label
    elif counts["blocked"] and done + counts["blocked"] == total:
        label = "Blocked  ·  " + label
    return counts, label, done / total if total else 0


def _fit(text, width, measure):
    """Keep long goals from pushing the scrollable list out of the window."""
    if measure(text) <= width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if measure(text[:mid] + "…") <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…"


def _focus_offset(top, height, start, end):
    if start >= top and end <= top + height:
        return top
    # Give the focus a little context, but always show the start of a very tall task.
    return max(0, start - min(height // 4, max(0, height - (end - start))))


class TaskViewer:
    def __init__(self, root: tk.Tk, thread_id: str):
        self.root, self.thread_id = root, thread_id
        self.snapshot = None
        self._failed = False
        self._following = True
        self._scale = root.winfo_fpixels("1i") / 96
        px = self._px
        root.title(f"Codex Todo · {thread_id[-8:]}")
        root.configure(background=BG)
        root.minsize(px(400), px(290))
        root.geometry(f"{px(540)}x{min(px(540), round(root.winfo_screenheight() * .8))}")
        self.heading = font.Font(root=root, family="Segoe UI", size=15, weight="bold")
        self.normal = ("Segoe UI", 11)
        self.small = ("Segoe UI", 10)
        self.bold = (*self.normal, "bold")

        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Todo.Vertical.TScrollbar", troughcolor=BG, background="#394353",
                        bordercolor=BG, arrowcolor=MUTED, darkcolor=BG, lightcolor=BG,
                        arrowsize=px(12))
        style.map("Todo.Vertical.TScrollbar", background=[("active", "#566478")])
        self.header = tk.Canvas(root, height=px(96), bg=SURFACE, highlightthickness=0)
        self.header.pack(fill="x")
        self.footer = tk.Canvas(root, height=px(44), bg=SURFACE, highlightthickness=0)
        self.footer.pack(fill="x", side="bottom")
        self.canvas = tk.Canvas(root, bg=BG, highlightthickness=0, yscrollincrement=1)
        scrollbar = ttk.Scrollbar(root, style="Todo.Vertical.TScrollbar", command=self._scroll)
        scrollbar.pack(side="right", fill="y")
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self._draw)
        root.bind("<Escape>", lambda _: root.destroy())
        root.bind("<MouseWheel>", self._wheel)
        for key in ("Up", "Down", "Prior", "Next", "Home", "End", "f", "F"):
            root.bind(f"<{key}>", self._key)
        self._tick()

    def _px(self, units):
        return round(units * self._scale)

    def _tick(self):
        self.refresh()
        self.root.after(1000, self._tick)

    def refresh(self):
        try:
            snapshot = board.read(self.thread_id)
        except (sqlite3.Error, OSError, ValueError):
            snapshot, failed = None, True
        else:
            failed = False
        if self.snapshot == snapshot and self._failed == failed:
            return
        if not self.snapshot and snapshot:
            self._following = True
        self.snapshot, self._failed = snapshot, failed
        self._draw()

    def _scroll(self, *args):
        self._following = False
        self.canvas.yview(*args)

    def _wheel(self, event):
        self._scroll("scroll", round(-event.delta * self._px(52) / 120), "units")

    def _key(self, event):
        key = event.keysym
        if key in ("Home", "End"):
            self._scroll("moveto", int(key == "End"))
        elif key in ("Prior", "Next"):
            self._scroll("scroll", -1 if key == "Prior" else 1, "pages")
        elif key in ("Up", "Down"):
            self._scroll("scroll", self._px(-32 if key == "Up" else 32), "units")
        else:
            self._following = True
            self._draw()
        return "break"

    def _draw(self, _event=None):
        canvas, px = self.canvas, self._px
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width <= px(110) or height <= 1:
            return
        top = canvas.canvasy(0)
        for area in (canvas, self.header, self.footer):
            area.delete("all")
        if not self.snapshot:
            message = "Checklist unavailable" if self._failed else "No tasks yet"
            detail = "Retrying automatically…" if self._failed else "Tasks for this conversation will appear here."
            self.header.create_text(px(20), px(48), text="Codex Todo", anchor="w",
                                    fill=TEXT, font=self.heading)
            self.footer.create_text(px(20), px(22), text="Esc   Close", anchor="w",
                                    fill=MUTED, font=("Segoe UI", 9))
            canvas.create_text(width / 2, height / 2 - px(16), text=message, fill=TEXT, font=self.heading)
            canvas.create_text(width / 2, height / 2 + px(16), text=detail, fill=MUTED, font=self.small)
            canvas.configure(scrollregion=(0, 0, width, height))
            return

        self._draw_progress()
        y, active = 0, None
        for task in self.snapshot["tasks"]:
            start = y
            y = self._draw_task(task, y, width)
            if task["status"] == "active":
                active = (start, y)
        extent = max(height, y)
        canvas.configure(scrollregion=(0, 0, width, extent))
        if self._following and active:
            top = _focus_offset(top, height, *active)
        canvas.yview_moveto(top / extent)

    def _draw_progress(self):
        head, foot, px = self.header, self.footer, self._px
        width = head.winfo_width()
        x, right = px(20), width - px(20)
        counts, label, ratio = progress(self.snapshot)
        title = _fit(self.snapshot["goal"], right - x, self.heading.measure)
        head.create_text(x, px(26), text=title, fill=TEXT, font=self.heading, anchor="w")
        head.create_text(x, px(56), text=label, fill=MUTED, font=self.small, anchor="w")
        total = len(self.snapshot["tasks"]) - counts["skipped"]
        if total:
            percentage = counts["done"] * 100 // total
            head.create_text(right, px(56), text=f"{percentage}%", fill=GREEN, anchor="e",
                             font=(*self.small, "bold"))
        for length, color in ((1, RULE), (ratio, GREEN)):
            if length:
                head.create_line(x, px(76), x + (right - x) * length, px(76),
                                 fill=color, width=px(4), capstyle="round")
        for name, (_, color) in STATES.items():
            if counts[name]:
                item = foot.create_text(x, px(22), text=f"{counts[name]} {name}",
                                        fill=color, font=("Segoe UI", 9), anchor="w")
                x = foot.bbox(item)[2] + px(12)
        if counts["active"] and x < right - px(70):
            foot.create_text(right, px(22), text="F   Focus", fill=MUTED,
                             anchor="e", font=("Segoe UI", 9))

    def _draw_task(self, task, y, width):
        canvas, px = self.canvas, self._px
        status = task["status"]
        icon, color = STATES[status]
        active = status == "active"
        canvas.create_text(px(26), y + px(24), text=icon, fill=color,
                           font=("Segoe UI Symbol", 12), anchor="center")
        canvas.create_text(width - px(10), y + px(24), text=f"#{task['id']}",
                           fill=CYAN if active else MUTED, font=("Consolas", 10),
                           anchor="e", tags="task-id")
        title = canvas.create_text(px(48), y + px(14), width=width - px(110),
                                   text=task["title"], font=self.bold if active else self.normal,
                                   fill=MUTED if status in ("done", "skipped") else TEXT,
                                   anchor="nw", tags="task-title")
        bottom = canvas.bbox(title)[3]
        if task.get("note"):
            note = canvas.create_text(px(48), bottom + px(4), width=width - px(70),
                                      text=task["note"], font=self.small, anchor="nw",
                                      fill=GOLD if status == "blocked" else MUTED,
                                      tags="task-note")
            bottom = canvas.bbox(note)[3]
        end = bottom + px(14)
        if active:
            highlight = canvas.create_rectangle(0, y, width, end, fill="#192d3d", outline="")
            canvas.tag_lower(highlight)
            canvas.create_rectangle(0, y, px(3), end, fill=CYAN, outline="")
        canvas.create_line(0, end - 1, width, end - 1, fill=RULE)
        return end
