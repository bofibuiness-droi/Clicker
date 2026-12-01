"""Test helper for the Windows build (not part of the program).

Closes every visible window with the given title exactly like clicking its
X button (by sending it the WM_CLOSE message).

Usage:  python close_window.py "<window title>"
"""

import ctypes
import sys
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wintypes.HWND]

WM_CLOSE = 0x0010  # the message Windows sends when X is clicked
title = sys.argv[1]
found = []


@ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
def check_window(window, _):
    text = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(window, text, 256)
    if text.value == title and user32.IsWindowVisible(window):
        found.append(window)
    return True  # keep looking


user32.EnumWindows(check_window, 0)
if not found:
    sys.exit(f"No visible window called {title!r}")

for window in found:
    kind = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(window, kind, 256)
    user32.PostMessageW(window, WM_CLOSE, 0, 0)
    print(f"Sent the close message to window {window} (kind {kind.value!r})")
