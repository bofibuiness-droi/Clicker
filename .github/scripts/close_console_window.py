"""Test helper for the Windows build (not part of the program).

Closes a program's black console window exactly like clicking its X button.
Works even when the window is invisible, as on GitHub's build computers.

Usage:  python close_console_window.py <process id of the program>
"""

import ctypes
import sys
from ctypes import wintypes

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32.GetConsoleWindow.restype = wintypes.HWND
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wintypes.HWND]

WM_CLOSE = 0x0010  # the message Windows sends when X is clicked

process_id = int(sys.argv[1])

# Join the program's console to find out which window it uses, then leave
# again so this helper is not closed together with it.
kernel32.FreeConsole()
if not kernel32.AttachConsole(process_id):
    sys.exit(f"Could not join the console of process {process_id} "
             f"(Windows error {ctypes.get_last_error()})")
window = kernel32.GetConsoleWindow()
kernel32.FreeConsole()
if not window:
    sys.exit("The program's console has no window")

# Report what kind of window it is. "ConsoleWindowClass" is the classic
# black window; "PseudoConsoleWindow" is a hidden stand-in used when another
# app (e.g. Windows Terminal) shows the console - it ignores close messages.
class_name = ctypes.create_unicode_buffer(256)
user32.GetClassNameW(window, class_name, 256)
print(f"Window {window}: kind {class_name.value!r}, visible: {bool(user32.IsWindowVisible(window))}")

if not user32.PostMessageW(window, WM_CLOSE, 0, 0):
    sys.exit(f"Could not send the close message (Windows error {ctypes.get_last_error()})")
print(f"Sent the close message to window {window}")
