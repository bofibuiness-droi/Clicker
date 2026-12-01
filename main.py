"""
Clicker - an auto-clicker that clicks pictures you choose.

How it works:
  1. You take a picture (a "target") of something in your game,
     for example the golden cookie in Cookie Clicker.
  2. The program looks at your screen a couple of times per second.
  3. When it sees something that looks like one of your targets, it clicks it.

Keys (they work even while your game is the active window):
  F8  = take a new picture (drag a box around the thing, Esc to cancel)
  F9  = start / pause watching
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

import tkinter as tk  # built into Python: used for the "take a picture" screen


# ---------------------------------------------------------------------------
# Settings - change these to tune the program.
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
KEY_START_PAUSE = keyboard.Key.f9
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


def find_on_screen(screen, target, mask=None):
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

    if best_score < MATCH_THRESHOLD:
        return None
    left, top = best_spot
    return left + target_width // 2, top + target_height // 2, best_score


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


# Windows calls this when the black window is closed with its X button, when
# the user logs off, or when the computer shuts down. Those skip Python's
# normal way of closing, so "atexit" alone would not catch them.
_windows_close_handler = None


def watch_for_window_closing():
    """Ask Windows to tell us when the program's window is closed.

    Returns True if that worked (always False on Mac/Linux).
    """
    global _windows_close_handler
    if sys.platform != "win32":
        return False

    window_closed, logged_off, shutting_down = 2, 5, 6

    def on_close(event):
        if event in (window_closed, logged_off, shutting_down):
            delete_pictures_folder()
        return 0  # 0 = let Windows carry on closing as normal

    from ctypes import wintypes

    handler_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
    # Keep a reference, or Python would throw the handler away.
    _windows_close_handler = handler_type(on_close)
    return bool(ctypes.windll.kernel32.SetConsoleCtrlHandler(_windows_close_handler, True))


def set_up_auto_delete():
    """Make sure the pictures are deleted however the program is closed."""
    if not DELETE_PICTURES_ON_EXIT:
        return
    # Leftovers from last time, in case it did not close properly
    # (e.g. the computer lost power).
    delete_pictures_folder()
    # Normal closing: F10, or an error.
    atexit.register(delete_pictures_folder)
    # Closing the window with X, logging off, shutting down (Windows).
    watch_for_window_closing()


# ---------------------------------------------------------------------------
# The watcher: runs in the background, looking and clicking.
# ---------------------------------------------------------------------------


class Watcher:
    def __init__(self):
        self.targets = load_targets()
        self.lock = threading.Lock()  # stops two threads using targets at once
        self.watching = threading.Event()  # "on" while we should click things
        self.stopping = threading.Event()  # "on" when the program is closing
        self.thread = threading.Thread(target=self.run, daemon=True)

    def reload_targets(self):
        with self.lock:
            self.targets = load_targets()

    def target_count(self):
        with self.lock:
            return len(self.targets)

    def run(self):
        while not self.stopping.is_set():
            if not self.watching.is_set():
                time.sleep(0.1)
                continue
            try:
                self.scan_once()
            except pyautogui.FailSafeException:
                self.watching.clear()
                print("EMERGENCY STOP (mouse in the top-left corner). "
                      "Press F9 to start again.")
            except Exception as error:
                print(f"Something went wrong while scanning: {error}")
                time.sleep(1)
            self.stopping.wait(SCAN_EVERY_SECONDS)

    def scan_once(self):
        with self.lock:
            targets = list(self.targets)
        if not targets:
            return

        screen = grab_screen()
        for name, picture, mask in targets:
            found = find_on_screen(screen, picture, mask)
            if found is None:
                continue
            if not self.watching.is_set():  # paused while we were searching
                return
            x, y, score = found
            self.click(x, y)
            clock = datetime.now().strftime("%H:%M:%S")
            print(f"[{clock}] Clicked {name} at ({x}, {y}) - {score:.0%} match")
            time.sleep(WAIT_AFTER_CLICK_SECONDS)
            # The screen has changed after a click, so take a fresh
            # screenshot (next loop) before clicking anything else.
            return

    def click(self, x, y):
        old_x, old_y = pyautogui.position()
        pyautogui.click(x, y)
        if MOVE_MOUSE_BACK:
            pyautogui.moveTo(old_x, old_y)


# ---------------------------------------------------------------------------
# The app: handles the keys and the "take a picture" screen.
# ---------------------------------------------------------------------------


class App:
    def __init__(self):
        self.watcher = Watcher()
        # The keyboard listener runs in its own thread, but windows may only
        # be opened from the main thread. So key presses are put in this
        # queue, and the main thread picks them up (see check_commands).
        self.commands = queue.Queue()

        self.root = tk.Tk()
        self.root.withdraw()  # no main window needed; the terminal shows messages

        self.picture_window = None
        self.was_watching = False

    # ----- starting and stopping -------------------------------------------

    def run(self):
        print(__doc__)
        count = self.watcher.target_count()
        print(f"Target pictures loaded: {count} (folder: {TARGETS_FOLDER})")
        if DELETE_PICTURES_ON_EXIT:
            print("Pictures are deleted when the program closes.")
        if count == 0:
            print("Press F8 to take your first picture.")
        else:
            print("Press F9 to start watching.")

        self.watcher.thread.start()
        listener = keyboard.Listener(on_press=self.on_key)
        listener.start()

        self.root.after(100, self.check_commands)
        try:
            self.root.mainloop()
        finally:
            listener.stop()
            self.watcher.stopping.set()

    def on_key(self, key):
        # Runs in the keyboard thread: only pass a message on.
        if key == KEY_NEW_TARGET:
            self.commands.put("new target")
        elif key == KEY_START_PAUSE:
            self.commands.put("start/pause")
        elif key == KEY_QUIT:
            self.commands.put("quit")

    def check_commands(self):
        while True:
            try:
                command = self.commands.get_nowait()
            except queue.Empty:
                break
            if command == "quit":
                print("Bye!")
                self.watcher.watching.clear()
                self.root.destroy()
                return
            if command == "start/pause":
                self.start_or_pause()
            elif command == "new target":
                self.start_taking_picture()
        self.root.after(100, self.check_commands)

    def start_or_pause(self):
        if self.picture_window is not None:
            return  # busy taking a picture
        if self.watcher.watching.is_set():
            self.watcher.watching.clear()
            print("Paused. Press F9 to start again.")
            return
        count = self.watcher.target_count()
        if count == 0:
            print("No target pictures yet. Press F8 to take one first.")
            return
        self.watcher.watching.set()
        print(f"Watching for {count} target(s)... Press F9 to pause.")

    # ----- taking a picture of a target ------------------------------------

    def start_taking_picture(self):
        if self.picture_window is not None:
            return  # already open
        # Stop clicking while the user is choosing a picture.
        self.was_watching = self.watcher.watching.is_set()
        self.watcher.watching.clear()
        print("Taking a picture: drag a box around the thing to click "
              "(Esc or right-click to cancel).")
        # Wait a moment so any click in progress finishes first.
        self.root.after(300, self.open_picture_window)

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
            print("That box is too small - try again.")
            return

        # Cut the chosen area out of the frozen screenshot. The background
        # around the pop-up is made see-through so it is ignored later.
        picture = self.screenshot.crop((left, top, right, bottom))
        keep = cut_out_background(np.array(self.screenshot), left, top, right, bottom)
        picture.putalpha(Image.fromarray(keep))
        TARGETS_FOLDER.mkdir(exist_ok=True)
        name = datetime.now().strftime("target_%Y%m%d_%H%M%S.png")
        picture.save(TARGETS_FOLDER / name)

        kept = (keep > 0).mean()
        if kept == 1:
            detail = "the whole box is used"
        else:
            detail = f"{kept:.0%} is the pop-up, the rest is background and will be ignored"
        self.close_picture_window(f"Saved {name} ({right - left}x{bottom - top} pixels: {detail}).")
        self.watcher.reload_targets()
        if not self.watcher.watching.is_set():
            print("Press F9 to start watching.")

    def close_picture_window(self, message):
        if self.picture_window is not None:
            self.picture_window.destroy()
            self.picture_window = None
        print(message)
        # Carry on clicking if we were clicking before.
        if self.was_watching:
            self.watcher.watching.set()
            print("Watching again...")


def self_test():
    """Quick check that everything works. Run with:  python main.py --self-test"""
    screen = grab_screen()
    print(f"Screenshot OK: {screen.shape[1]}x{screen.shape[0]} pixels")

    # Hide a patch of random dots in a copy of the screen, then find it.
    patch = np.random.default_rng(1).integers(0, 256, (40, 40, 3), dtype=np.uint8)
    test_screen = screen.copy()
    test_screen[100:140, 200:240] = patch
    found = find_on_screen(test_screen, patch)
    if found is None or found[:2] != (220, 120):
        raise RuntimeError(f"Picture search failed: {found}")
    print("Picture search OK")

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
    print("See-through picture search OK")

    listener = keyboard.Listener(on_press=lambda key: None)
    listener.start()
    listener.stop()
    print("Keyboard listener OK")

    root = tk.Tk()
    root.withdraw()
    root.update()
    root.destroy()
    print("Windows (Tkinter) OK")

    # Deleting a pictures folder (a test folder, not the real one).
    test_folder = program_folder() / "self_test_pictures"
    test_folder.mkdir(exist_ok=True)
    (test_folder / "picture.png").write_bytes(b"test")
    delete_pictures_folder(test_folder)
    if test_folder.exists():
        raise RuntimeError("Could not delete the test pictures folder")
    print("Deleting pictures OK")

    if sys.platform == "win32":
        if not watch_for_window_closing():
            raise RuntimeError("Could not ask Windows to report the window closing")
        print("Window-close watcher OK")
    print("Self-test passed.")


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        self_test()
    else:
        try:
            set_up_auto_delete()
            App().run()
        except Exception:
            traceback.print_exc()
            # An .exe closes its window straight away, so wait to let the
            # user read the error first.
            if getattr(sys, "frozen", False):
                input("\nSomething went wrong (see above). Press Enter to close...")
            sys.exit(1)
