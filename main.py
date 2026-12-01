"""
Clicker - an auto-clicker that clicks pictures you choose.

How it works:
  1. You take a picture (a "target") of something in your game,
     for example the golden cookie in Cookie Clicker.
  2. The program looks at your screen a couple of times per second.
  3. When it sees something that looks like one of your targets, it clicks it.

Everything is controlled from the Clicker window. These keys also work,
even while your game is the active window:
  F8  = take a new picture (drag a box around the thing, Esc to cancel)
  F9  = start / stop
  F10 = quit

Emergency stop: push your mouse into the TOP-LEFT corner of the screen.

Your pictures are deleted when the program closes, so you start fresh
each time (see DELETE_PICTURES_ON_EXIT below to change this).
"""

import atexit
import queue
import shutil
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# Windows display-scaling fix.
# Many Windows computers "zoom" the screen to 125% or 150%. Without this fix
# the program would see the screen at one size and click at another, so the
# clicks would land in the wrong place. It has to run before anything else.
# ---------------------------------------------------------------------------
if sys.platform == "win32":
    import ctypes

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

# These libraries are not built into Python. If one is missing, explain how
# to install them instead of showing a confusing error.
try:
    import cv2  # OpenCV: finds one picture inside another
    import numpy as np  # fast maths on pictures
    import pyautogui  # moves and clicks the mouse
    from PIL import Image, ImageGrab, ImageTk  # opens, saves and grabs pictures
    from pynput import keyboard  # listens for F8 / F9 / F10 anywhere
except ImportError as error:
    print(f"A library is missing: {error.name}")
    print("Install everything with:  python -m pip install -r requirements.txt")
    sys.exit(1)

# Built into Python: used for the Clicker window and the "take a picture" screen.
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk


# ---------------------------------------------------------------------------
# Settings - the starting values. Most can also be changed in the window.
# ---------------------------------------------------------------------------

def program_folder():
    """The folder this program lives in - works for main.py and Clicker.exe."""
    if getattr(sys, "frozen", False):  # running as an .exe
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


# Folder where your target pictures are kept (next to this file / the .exe).
TARGETS_FOLDER = program_folder() / "targets"

# How similar something on screen must be to a target before it is clicked.
# 1.0 = exactly the same. Lower it (e.g. 0.75) if targets are missed,
# raise it (e.g. 0.92) if the program clicks the wrong things.
MATCH_THRESHOLD = 0.85

# How often to look at the screen, in seconds.
SCAN_EVERY_SECONDS = 0.5

# After a click, wait this long so the same thing is not clicked twice.
WAIT_AFTER_CLICK_SECONDS = 1.0

# Put the mouse back where it was after clicking (True) or leave it (False).
MOVE_MOUSE_BACK = True

# Delete the targets folder (all your saved pictures) every time the program
# closes (True), or keep your pictures for next time (False).
DELETE_PICTURES_ON_EXIT = True

# The keys that control the program.
KEY_NEW_TARGET = keyboard.Key.f8
KEY_START_STOP = keyboard.Key.f9
KEY_QUIT = keyboard.Key.f10

# Pause between mouse actions (pyautogui's own setting). Small is fine.
pyautogui.PAUSE = 0.05


# ---------------------------------------------------------------------------
# Finding pictures on the screen
# ---------------------------------------------------------------------------


def load_targets():
    """Load every picture in the targets folder.

    Returns a list of (file name, picture, mask). The mask says which pixels
    to compare: see-through (transparent) parts of a PNG are background and
    are ignored. mask is None when the whole picture should be compared.
    """
    TARGETS_FOLDER.mkdir(exist_ok=True)
    targets = []
    for path in sorted(TARGETS_FOLDER.iterdir()):
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".bmp"):
            continue
        try:
            with Image.open(path) as image:  # "with" closes the file afterwards
                rgba = np.array(image.convert("RGBA"))
        except Exception as error:
            print(f"  Could not open {path.name}: {error}")
            continue
        picture = np.ascontiguousarray(rgba[:, :, :3])
        visible = rgba[:, :, 3] > 127
        # A picture that is one flat colour would "match" everywhere.
        if visible.sum() < 25 or picture[visible].std() < 1:
            print(f"  Skipping {path.name}: too small or all one colour.")
            continue
        mask = None
        if not visible.all():
            mask = cv2.merge([visible.astype(np.uint8) * 255] * 3)
        targets.append((path.name, picture, mask))
    return targets


def cut_out_background(screen, left, top, right, bottom):
    """Guess which pixels inside the box are the pop-up and which are background.

    Uses OpenCV's GrabCut: it learns the background colours from just outside
    the box, then works out which pixels inside the box look different.
    Returns a mask the size of the box: 255 = pop-up, 0 = background.

    Why: a pop-up can appear anywhere, on top of different backgrounds. If
    the background inside the box were compared too, the pop-up would look
    "different" in every new spot and could be missed.
    """
    width, height = right - left, bottom - top
    whole_box = np.full((height, width), 255, np.uint8)

    # Work on a small area around the box only (fast).
    pad = 20
    x1, y1 = max(0, left - pad), max(0, top - pad)
    x2, y2 = min(screen.shape[1], right + pad), min(screen.shape[0], bottom + pad)
    area = np.ascontiguousarray(screen[y1:y2, x1:x2, ::-1])  # GrabCut wants BGR colours
    marks = np.zeros(area.shape[:2], np.uint8)
    try:
        cv2.grabCut(area, marks, (left - x1, top - y1, width, height),
                    np.zeros((1, 65)), np.zeros((1, 65)), 5, cv2.GC_INIT_WITH_RECT)
    except cv2.error:
        return whole_box

    keep = np.isin(marks, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8) * 255
    keep = np.ascontiguousarray(keep[top - y1:bottom - y1, left - x1:right - x1])
    # Shave 2 pixels off the edge of the pop-up, where it blends into the background.
    keep = cv2.erode(keep, np.ones((3, 3), np.uint8), iterations=2)

    # If almost nothing is left, the guess went wrong - use the whole box.
    if (keep > 0).mean() < 0.15:
        return whole_box
    return keep


def take_screenshot():
    """Take a screenshot of the main monitor."""
    return ImageGrab.grab().convert("RGB")


def grab_screen():
    """Take a screenshot as a picture we can search."""
    return np.array(take_screenshot())


def find_on_screen(screen, target, mask=None, threshold=MATCH_THRESHOLD):
    """Look for `target` inside `screen`, ignoring pixels where `mask` is 0.

    Returns (x, y, score) for the centre of the best match, or None if
    nothing is similar enough. `score` goes from 0 (no match) to 1 (perfect).
    """
    target_height, target_width = target.shape[:2]
    if target_height > screen.shape[0] or target_width > screen.shape[1]:
        return None

    # matchTemplate slides the target over the screen and gives every
    # position a similarity score. minMaxLoc then picks the best one.
    if mask is None:
        scores = cv2.matchTemplate(screen, target, cv2.TM_CCOEFF_NORMED)
    else:
        scores = cv2.matchTemplate(screen, target, cv2.TM_CCOEFF_NORMED, mask=mask)
    # Flat, single-colour areas of the screen can give nonsense scores
    # (infinity or "not a number"). Treat those as "no match".
    scores = np.nan_to_num(scores, nan=0.0, posinf=0.0, neginf=0.0)
    _, best_score, _, best_spot = cv2.minMaxLoc(scores)

    if best_score < threshold:
        return None
    left, top = best_spot
    return left + target_width // 2, top + target_height // 2, best_score


def blank_out(screen, area):
    """Paint `area` (x, y, width, height) of the screenshot black.

    Used to hide the Clicker window itself, so its small picture previews
    are never mistaken for the real thing.
    """
    if area is None:
        return
    x, y, width, height = area
    left, top = max(0, x), max(0, y)
    right, bottom = max(0, x + width), max(0, y + height)
    screen[top:bottom, left:right] = 0


# ---------------------------------------------------------------------------
# Deleting the pictures when the program closes
# ---------------------------------------------------------------------------


def delete_pictures_folder(folder=None):
    """Delete the targets folder and every picture in it."""
    folder = folder or TARGETS_FOLDER
    if folder.exists():
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            print("Deleted the pictures folder.")


# When Clicker is started from a terminal (python main.py), Windows calls
# this if that terminal window is closed, the user logs off or the computer
# shuts down. Those skip Python's normal way of closing.
_windows_close_handler = None


def watch_for_terminal_closing():
    """Ask Windows to tell us when the terminal window is closed."""
    global _windows_close_handler
    if sys.platform != "win32":
        return

    window_closed, logged_off, shutting_down = 2, 5, 6

    def on_close(event):
        if event in (window_closed, logged_off, shutting_down):
            delete_pictures_folder()
        return 0  # 0 = let Windows carry on closing as normal

    from ctypes import wintypes

    handler_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
    # Keep a reference, or Python would throw the handler away.
    _windows_close_handler = handler_type(on_close)
    ctypes.windll.kernel32.SetConsoleCtrlHandler(_windows_close_handler, True)


def set_up_auto_delete():
    """Make sure the pictures are deleted however the program is closed."""
    if not DELETE_PICTURES_ON_EXIT:
        return
    # Leftovers from last time, in case it did not close properly
    # (e.g. the computer lost power).
    delete_pictures_folder()
    # Normal closing and errors.
    atexit.register(delete_pictures_folder)
    # Closing the terminal window it was started from (Windows).
    watch_for_terminal_closing()


# ---------------------------------------------------------------------------
# The watcher: runs in the background, looking and clicking.
# It never touches the window directly; it sends messages to it instead.
# ---------------------------------------------------------------------------


class Watcher:
    def __init__(self, messages):
        self.messages = messages  # queue of messages for the window
        self.targets = load_targets()
        self.lock = threading.Lock()  # stops two threads using targets at once
        self.watching = threading.Event()  # "on" while we should click things
        self.stopping = threading.Event()  # "on" when the program is closing
        self.thread = threading.Thread(target=self.run, daemon=True)

        # Settings the window can change while running.
        self.threshold = MATCH_THRESHOLD
        self.scan_every = SCAN_EVERY_SECONDS
        self.move_mouse_back = MOVE_MOUSE_BACK
        self.ignore_area = None  # where the Clicker window is: (x, y, w, h)

        self.click_counts = {}  # picture name -> number of clicks

    def reload_targets(self):
        with self.lock:
            self.targets = load_targets()

    def target_names(self):
        with self.lock:
            return [name for name, _, _ in self.targets]

    def run(self):
        while not self.stopping.is_set():
            if not self.watching.is_set():
                time.sleep(0.1)
                continue
            try:
                self.scan_once()
            except pyautogui.FailSafeException:
                self.watching.clear()
                self.messages.put(("stopped", "Emergency stop: the mouse was in the "
                                              "top-left corner."))
            except Exception as error:
                self.messages.put(("log", f"Something went wrong while scanning: {error}"))
                time.sleep(1)
            self.stopping.wait(self.scan_every)

    def scan_once(self):
        with self.lock:
            targets = list(self.targets)
        if not targets:
            return

        screen = grab_screen()
        blank_out(screen, self.ignore_area)
        for name, picture, mask in targets:
            found = find_on_screen(screen, picture, mask, self.threshold)
            if found is None:
                continue
            if not self.watching.is_set():  # stopped while we were searching
                return
            x, y, score = found
            self.click(x, y)
            self.click_counts[name] = self.click_counts.get(name, 0) + 1
            self.messages.put(("clicked", name))
            self.messages.put(("log", f"Clicked {nice_name(name)} ({score:.0%} match)"))
            time.sleep(WAIT_AFTER_CLICK_SECONDS)
            # The screen has changed after a click, so take a fresh
            # screenshot (next loop) before clicking anything else.
            return

    def click(self, x, y):
        old_x, old_y = pyautogui.position()
        pyautogui.click(x, y)
        if self.move_mouse_back:
            pyautogui.moveTo(old_x, old_y)


def nice_name(file_name):
    """'picture_3.png' -> 'Picture 3'"""
    stem = Path(file_name).stem.replace("_", " ")
    return stem[:1].upper() + stem[1:]


def next_picture_name():
    """The next free file name: picture_1.png, picture_2.png, ..."""
    used = set()
    for path in TARGETS_FOLDER.glob("picture_*.png"):
        number = path.stem.split("_")[-1]
        if number.isdigit():
            used.add(int(number))
    number = 1
    while number in used:
        number += 1
    return f"picture_{number}.png"


# ---------------------------------------------------------------------------
# The Clicker window
# ---------------------------------------------------------------------------

GREEN = "#2e9d4f"
GREY = "#8a8a8a"
HINT = "#666666"


class ScrollableList(ttk.Frame):
    """A box with a scroll bar that can hold any number of rows."""

    def __init__(self, parent, height):
        super().__init__(parent)
        background = ttk.Style().lookup("TFrame", "background") or None
        self.canvas = tk.Canvas(self, height=height, highlightthickness=0,
                                borderwidth=0, background=background)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.inner = ttk.Frame(self.canvas)
        item = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        # Keep the scroll area and the row width in step with the window size.
        self.inner.bind("<Configure>", lambda event: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda event: self.canvas.itemconfigure(
            item, width=event.width))
        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    def clear(self):
        for child in self.inner.winfo_children():
            child.destroy()


class App:
    def __init__(self):
        # Messages from the keyboard listener and the watcher arrive in this
        # queue; the window picks them up (see handle_messages). Only the
        # main thread may change the window.
        self.messages = queue.Queue()
        self.watcher = Watcher(self.messages)

        self.root = tk.Tk()
        self.root.title("Clicker")
        self.root.protocol("WM_DELETE_WINDOW", self.quit)  # the X button
        # Windows asks this when the user logs off or shuts down.
        self.root.protocol("WM_SAVE_YOURSELF", self.quit)

        self.picture_window = None
        self.was_watching = False
        self.thumbnails = {}  # keeps picture previews alive (Tkinter needs this)
        self.count_labels = {}
        self.listener = None

        self.build_window()
        self.refresh_pictures()
        self.update_status()

    # ----- building the window ---------------------------------------------

    def build_window(self):
        big = tkfont.nametofont("TkDefaultFont").copy()
        big.configure(size=14, weight="bold")
        bold = tkfont.nametofont("TkDefaultFont").copy()
        bold.configure(weight="bold")
        small = tkfont.nametofont("TkDefaultFont").copy()
        small.configure(size=max(7, bold.cget("size") - 1))
        self.fonts = (big, bold, small)  # keep them alive

        style = ttk.Style()
        style.configure("Big.TButton", padding=(12, 6))

        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)

        # Status: a coloured dot, "Running"/"Stopped" and a hint below.
        status = ttk.Frame(main)
        status.pack(fill="x")
        background = style.lookup("TFrame", "background") or None
        self.dot_canvas = tk.Canvas(status, width=18, height=18, highlightthickness=0,
                                    background=background)
        self.dot = self.dot_canvas.create_oval(3, 3, 16, 16, fill=GREY, outline="")
        self.dot_canvas.pack(side="left", padx=(0, 6))
        self.status_label = ttk.Label(status, text="Stopped", font=big)
        self.status_label.pack(side="left")
        self.hint_label = ttk.Label(main, text="", foreground=HINT, wraplength=380)
        self.hint_label.pack(fill="x", pady=(2, 10))

        # The two main buttons.
        buttons = ttk.Frame(main)
        buttons.pack(fill="x", pady=(0, 12))
        self.add_button = ttk.Button(buttons, text="+  Add picture  (F8)", style="Big.TButton",
                                     command=self.start_taking_picture)
        self.add_button.pack(side="left", expand=True, fill="x", padx=(0, 6))
        self.start_button = ttk.Button(buttons, text="▶  Start  (F9)", style="Big.TButton",
                                       command=self.start_or_stop)
        self.start_button.pack(side="left", expand=True, fill="x")

        # The pictures to click.
        pictures = ttk.LabelFrame(main, text="Pictures to click", padding=8)
        pictures.pack(fill="both", expand=True)
        self.picture_list = ScrollableList(pictures, height=150)
        self.picture_list.pack(fill="both", expand=True)

        # Settings.
        settings = ttk.LabelFrame(main, text="Settings", padding=8)
        settings.pack(fill="x", pady=(10, 0))
        settings.columnconfigure(1, weight=1)

        ttk.Label(settings, text="Match strictness").grid(row=0, column=0, sticky="w")
        self.strictness = tk.IntVar(value=round(MATCH_THRESHOLD * 100))
        ttk.Scale(settings, from_=60, to=98, variable=self.strictness,
                  command=self.on_strictness).grid(row=0, column=1, sticky="ew", padx=8)
        self.strictness_label = ttk.Label(settings, width=5)
        self.strictness_label.grid(row=0, column=2, sticky="e")
        ttk.Label(settings, font=small, foreground=HINT, wraplength=360,
                  text="Lower it if pop-ups are missed. Raise it if the wrong things "
                       "get clicked.").grid(row=1, column=0, columnspan=3, sticky="w",
                                            pady=(0, 6))

        ttk.Label(settings, text="Check the screen every").grid(row=2, column=0, sticky="w")
        self.speed = tk.StringVar(value=f"{SCAN_EVERY_SECONDS:g} s")
        speed_box = ttk.Combobox(settings, textvariable=self.speed, state="readonly",
                                 width=7, values=["0.25 s", "0.5 s", "1 s", "2 s"])
        speed_box.grid(row=2, column=1, sticky="w", padx=8, pady=2)
        speed_box.bind("<<ComboboxSelected>>", self.on_speed)

        self.move_back = tk.BooleanVar(value=MOVE_MOUSE_BACK)
        ttk.Checkbutton(settings, text="Move the mouse back after clicking",
                        variable=self.move_back, command=self.on_move_back).grid(
            row=3, column=0, columnspan=3, sticky="w", pady=(4, 0))
        self.on_strictness()

        # Activity log.
        activity = ttk.LabelFrame(main, text="Activity", padding=8)
        activity.pack(fill="both", expand=True, pady=(10, 0))
        self.log_box = tk.Text(activity, height=7, width=48, wrap="word", font=small,
                               state="disabled", relief="flat", borderwidth=0)
        log_scroll = ttk.Scrollbar(activity, orient="vertical", command=self.log_box.yview)
        self.log_box.configure(yscrollcommand=log_scroll.set)
        self.log_box.tag_configure("time", foreground=GREY)
        self.log_box.pack(side="left", fill="both", expand=True)
        log_scroll.pack(side="right", fill="y")

        # Help line at the bottom.
        help_text = ("Keys: F8 add picture · F9 start/stop · F10 quit\n"
                     "Emergency stop: push the mouse into the top-left corner.")
        if DELETE_PICTURES_ON_EXIT:
            help_text += "\nYour pictures are deleted when you close Clicker."
        ttk.Label(main, text=help_text, font=small, foreground=HINT,
                  justify="left").pack(fill="x", pady=(10, 0))

        # Put the window at the right-hand side of the screen, out of the way.
        self.root.update_idletasks()
        width = self.root.winfo_reqwidth()
        self.root.minsize(width, 560)
        x = max(0, self.root.winfo_screenwidth() - width - 40)
        self.root.geometry(f"+{x}+60")

    # ----- starting and stopping -------------------------------------------

    def run(self):
        self.log("Welcome! Click \"Add picture\" (or press F8) and drag a box "
                 "around the thing you want clicked. Then click Start.")
        self.watcher.thread.start()
        self.listener = keyboard.Listener(on_press=self.on_key)
        self.listener.start()
        self.root.after(100, self.handle_messages)
        try:
            self.root.mainloop()
        finally:
            self.shut_down()

    def quit(self):
        self.shut_down()
        self.root.destroy()

    def shut_down(self):
        self.watcher.watching.clear()
        self.watcher.stopping.set()
        if self.listener is not None:
            self.listener.stop()
        if DELETE_PICTURES_ON_EXIT:
            delete_pictures_folder()

    def on_key(self, key):
        # Runs in the keyboard thread: only pass a message on.
        if key == KEY_NEW_TARGET:
            self.messages.put(("key", "new picture"))
        elif key == KEY_START_STOP:
            self.messages.put(("key", "start/stop"))
        elif key == KEY_QUIT:
            self.messages.put(("key", "quit"))

    def handle_messages(self):
        while True:
            try:
                kind, value = self.messages.get_nowait()
            except queue.Empty:
                break
            if kind == "key" and value == "quit":
                self.quit()
                return
            if kind == "key" and value == "start/stop":
                self.start_or_stop()
            elif kind == "key" and value == "new picture":
                self.start_taking_picture()
            elif kind == "log":
                self.log(value)
            elif kind == "clicked":
                self.update_count(value)
            elif kind == "stopped":
                self.log(value)
                self.update_status()

        self.remember_window_area()
        self.root.after(100, self.handle_messages)

    def remember_window_area(self):
        """Tell the watcher where this window is, so it is never searched."""
        if self.root.state() == "normal":
            self.watcher.ignore_area = (self.root.winfo_rootx(), self.root.winfo_rooty(),
                                        self.root.winfo_width(), self.root.winfo_height())
        else:
            self.watcher.ignore_area = None

    def start_or_stop(self):
        if self.picture_window is not None:
            return  # busy taking a picture
        if self.watcher.watching.is_set():
            self.watcher.watching.clear()
            self.log("Stopped.")
        elif not self.watcher.target_names():
            self.log("Add a picture first: click \"Add picture\" or press F8.")
        else:
            self.watcher.watching.set()
            self.log("Started. Watching the screen...")
        self.update_status()

    def update_status(self):
        count = len(self.watcher.target_names())
        if self.watcher.watching.is_set():
            self.dot_canvas.itemconfigure(self.dot, fill=GREEN)
            self.status_label.configure(text="Running")
            self.start_button.configure(text="■  Stop  (F9)")
            self.hint_label.configure(text="Clicking your pictures whenever they appear.")
        else:
            self.dot_canvas.itemconfigure(self.dot, fill=GREY)
            self.status_label.configure(text="Stopped")
            self.start_button.configure(text="▶  Start  (F9)")
            if count == 0:
                self.hint_label.configure(text="Step 1: add a picture of the thing "
                                               "you want clicked.")
            else:
                self.hint_label.configure(text="Ready. Click Start (or press F9) "
                                               "to begin.")

    # ----- settings ---------------------------------------------------------

    def on_strictness(self, value=None):
        percent = round(float(self.strictness.get()))
        self.strictness_label.configure(text=f"{percent}%")
        self.watcher.threshold = percent / 100

    def on_speed(self, event=None):
        self.watcher.scan_every = float(self.speed.get().split()[0])

    def on_move_back(self):
        self.watcher.move_mouse_back = self.move_back.get()

    # ----- the activity log -------------------------------------------------

    def log(self, text):
        print(text)  # also shown in the terminal, if there is one
        clock = datetime.now().strftime("%H:%M:%S")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", clock + "  ", "time")
        self.log_box.insert("end", text + "\n")
        # Keep only the last 300 lines.
        lines = int(self.log_box.index("end-1c").split(".")[0])
        if lines > 300:
            self.log_box.delete("1.0", f"{lines - 300}.0")
        self.log_box.configure(state="disabled")
        self.log_box.see("end")

    # ----- the list of pictures ---------------------------------------------

    def refresh_pictures(self):
        """Load the pictures again and redraw the list."""
        self.watcher.reload_targets()
        names = self.watcher.target_names()
        self.picture_list.clear()
        self.thumbnails.clear()
        self.count_labels.clear()

        if not names:
            ttk.Label(self.picture_list.inner, foreground=HINT, wraplength=330,
                      text="No pictures yet.\nClick \"Add picture\", then drag a box "
                           "around the thing you want Clicker to click.").pack(
                anchor="w", padx=4, pady=8)

        for name in names:
            row = ttk.Frame(self.picture_list.inner, padding=(2, 3))
            row.pack(fill="x")
            try:
                with Image.open(TARGETS_FOLDER / name) as image:
                    preview = image.convert("RGBA")
                preview.thumbnail((40, 40))
                self.thumbnails[name] = ImageTk.PhotoImage(preview)
                ttk.Label(row, image=self.thumbnails[name], width=6).pack(side="left")
            except Exception:
                ttk.Label(row, text="?", width=6).pack(side="left")
            ttk.Label(row, text=nice_name(name)).pack(side="left", padx=6)
            ttk.Button(row, text="✕", width=3,
                       command=lambda n=name: self.remove_picture(n)).pack(side="right")
            label = ttk.Label(row, foreground=HINT)
            label.pack(side="right", padx=8)
            self.count_labels[name] = label
            self.update_count(name)

        # Nothing left to click: stop.
        if not names and self.watcher.watching.is_set():
            self.watcher.watching.clear()
            self.log("Stopped: there are no pictures to look for.")
        self.update_status()

    def update_count(self, name):
        label = self.count_labels.get(name)
        if label is not None:
            count = self.watcher.click_counts.get(name, 0)
            label.configure(text=f"{count} click" + ("" if count == 1 else "s"))

    def remove_picture(self, name):
        try:
            (TARGETS_FOLDER / name).unlink()
        except OSError as error:
            self.log(f"Could not remove {nice_name(name)}: {error}")
        self.log(f"Removed {nice_name(name)}.")
        self.refresh_pictures()

    # ----- taking a picture of a target ------------------------------------

    def start_taking_picture(self):
        if self.picture_window is not None:
            return  # already open
        # Stop clicking while the user is choosing a picture, and hide this
        # window so it is not in the screenshot.
        self.was_watching = self.watcher.watching.is_set()
        self.watcher.watching.clear()
        self.root.withdraw()
        # Wait a moment so the window is gone and any click has finished.
        self.root.after(350, self.open_picture_window)

    def open_picture_window(self):
        # Freeze the screen: take a screenshot and show it full-screen.
        try:
            self.screenshot = take_screenshot()
        except Exception as error:
            self.close_picture_window(f"Could not take a screenshot: {error}")
            return
        width, height = self.screenshot.size

        window = tk.Toplevel(self.root)
        window.overrideredirect(True)  # no title bar or borders
        window.geometry(f"{width}x{height}+0+0")
        window.attributes("-topmost", True)

        canvas = tk.Canvas(window, width=width, height=height,
                           highlightthickness=0, cursor="crosshair")
        canvas.pack()
        # Keep a reference to the photo, or Tkinter throws it away.
        self.photo = ImageTk.PhotoImage(self.screenshot)
        canvas.create_image(0, 0, image=self.photo, anchor="nw")
        canvas.create_rectangle(0, 0, width, 50, fill="black", outline="")
        canvas.create_text(width // 2, 25, fill="yellow", font=("Arial", 16, "bold"),
                           text="Drag a box around the thing to click.   "
                                "Esc or right-click = cancel")

        self.canvas = canvas
        self.box = None
        self.box_start = None
        canvas.bind("<ButtonPress-1>", self.box_begin)
        canvas.bind("<B1-Motion>", self.box_drag)
        canvas.bind("<ButtonRelease-1>", self.box_end)
        canvas.bind("<Button-3>", lambda event: self.close_picture_window("Cancelled."))
        window.bind("<Escape>", lambda event: self.close_picture_window("Cancelled."))

        self.picture_window = window
        window.focus_force()

    def box_begin(self, event):
        self.box_start = (event.x, event.y)
        if self.box is not None:
            self.canvas.delete(self.box)
        self.box = self.canvas.create_rectangle(event.x, event.y, event.x, event.y,
                                                outline="red", width=2)

    def box_drag(self, event):
        if self.box is not None:
            x0, y0 = self.box_start
            self.canvas.coords(self.box, x0, y0, event.x, event.y)

    def box_end(self, event):
        if self.box_start is None:
            return
        x0, y0 = self.box_start
        left, right = sorted((x0, event.x))
        top, bottom = sorted((y0, event.y))
        if right - left < 5 or bottom - top < 5:
            return  # too small - probably a click; let the user try again

        # Cut the chosen area out of the frozen screenshot. The background
        # around the pop-up is made see-through so it is ignored later.
        picture = self.screenshot.crop((left, top, right, bottom))
        keep = cut_out_background(np.array(self.screenshot), left, top, right, bottom)
        picture.putalpha(Image.fromarray(keep))
        TARGETS_FOLDER.mkdir(exist_ok=True)
        name = next_picture_name()
        picture.save(TARGETS_FOLDER / name)

        kept = (keep > 0).mean()
        if kept == 1:
            detail = "the whole box is used"
        else:
            detail = f"{kept:.0%} of the box is the pop-up; the background is ignored"
        self.close_picture_window(f"Added {nice_name(name)} ({detail}).")

    def close_picture_window(self, message):
        if self.picture_window is not None:
            self.picture_window.destroy()
            self.picture_window = None
        self.root.deiconify()
        self.log(message)
        self.refresh_pictures()
        # Carry on clicking if we were clicking before.
        if self.was_watching and self.watcher.target_names():
            self.watcher.watching.set()
        self.update_status()


# ---------------------------------------------------------------------------
# Self-test: checks everything works (used by the GitHub build)
# ---------------------------------------------------------------------------


def self_test(report):
    """Quick check that everything works. Run with:  python main.py --self-test"""
    screen = grab_screen()
    report(f"Screenshot OK: {screen.shape[1]}x{screen.shape[0]} pixels")

    # Hide a patch of random dots in a copy of the screen, then find it.
    patch = np.random.default_rng(1).integers(0, 256, (40, 40, 3), dtype=np.uint8)
    test_screen = screen.copy()
    test_screen[100:140, 200:240] = patch
    found = find_on_screen(test_screen, patch)
    if found is None or found[:2] != (220, 120):
        raise RuntimeError(f"Picture search failed: {found}")
    report("Picture search OK")

    # Same again, but only a round middle part is the "pop-up"; its corners
    # show whatever background is there (random dots that differ).
    round_patch = np.random.default_rng(3).integers(0, 256, (40, 40, 3), dtype=np.uint8)
    circle = np.zeros((40, 40), np.uint8)
    cv2.circle(circle, (20, 20), 18, 255, -1)
    mask = cv2.merge([circle] * 3)
    corners = np.random.default_rng(2).integers(0, 256, (40, 40, 3), dtype=np.uint8)
    test_screen[300:340, 500:540] = np.where(mask > 0, round_patch, corners)
    found = find_on_screen(test_screen, round_patch, mask)
    if found is None or found[:2] != (520, 320):
        raise RuntimeError(f"See-through picture search failed: {found}")
    report("See-through picture search OK")

    # The Clicker window's own area must be ignored when searching.
    blank_out(test_screen, (480, 280, 100, 100))
    if find_on_screen(test_screen, round_patch, mask) is not None:
        raise RuntimeError("The Clicker window's own area was not ignored")
    report("Ignoring the Clicker window OK")

    listener = keyboard.Listener(on_press=lambda key: None)
    listener.start()
    listener.stop()
    report("Keyboard listener OK")

    # Build the real window, show it briefly, then close it.
    app = App()
    app.log("Self-test")
    app.root.update()
    if not app.root.winfo_viewable():
        raise RuntimeError("The Clicker window did not appear")
    app.root.destroy()
    report("Clicker window OK")

    # Deleting a pictures folder (a test folder, not the real one).
    test_folder = program_folder() / "self_test_pictures"
    test_folder.mkdir(exist_ok=True)
    (test_folder / "picture.png").write_bytes(b"test")
    delete_pictures_folder(test_folder)
    if test_folder.exists():
        raise RuntimeError("Could not delete the test pictures folder")
    report("Deleting pictures OK")
    report("Self-test passed.")


def run_self_test():
    """Run the self-test and also write the results to self_test_log.txt
    (the .exe has no terminal to print to)."""
    lines = []

    def report(text):
        print(text)
        lines.append(text)

    exit_code = 0
    try:
        self_test(report)
    except Exception:
        report(traceback.format_exc())
        report("Self-test FAILED.")
        exit_code = 1
    (program_folder() / "self_test_log.txt").write_text("\n".join(lines) + "\n")
    sys.exit(exit_code)


def show_error_and_exit():
    """Something went badly wrong: show the error in a message box."""
    details = traceback.format_exc()
    print(details)
    try:
        messagebox.showerror("Clicker - something went wrong", details[-1500:])
    except Exception:
        pass
    sys.exit(1)


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        run_self_test()
    else:
        try:
            set_up_auto_delete()
            App().run()
        except Exception:
            show_error_and_exit()
