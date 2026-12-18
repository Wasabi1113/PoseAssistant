"""
Bring a window to the front on Windows.

A program started from another program often opens behind it, because
Windows only lets the program that has the focus decide who gets it. The
window is found by a piece of its title, then raised with the usual tricks.
Anywhere but Windows this does nothing.
"""

import sys
import threading
import time


def _find(title_part):
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []
    want = title_part.lower()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if want in buf.value.lower():
                    found.append(hwnd)
        return True

    user32.EnumWindows(each, 0)
    return found[0] if found else None


def raise_window(hwnd):
    import ctypes
    user32 = ctypes.windll.user32
    SW_RESTORE, SW_SHOW = 9, 5
    HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
    flags = 0x0001 | 0x0002 | 0x0040          # no size, no move, show
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    else:
        user32.ShowWindow(hwnd, SW_SHOW)
    # A tap on Alt lets this process take the foreground.
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 0x0002, 0)
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
    user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
    user32.SetForegroundWindow(hwnd)


def allow_any_to_front():
    """Called by a program that is about to start another one."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)   # ASFW_ANY
        return True
    except Exception:
        return False


def bring_to_front(title_part, wait=20.0):
    """Wait for a window whose title contains title_part, then raise it.
    Returns True once it was raised."""
    if sys.platform != "win32":
        return False
    end = time.time() + wait
    while time.time() < end:
        try:
            hwnd = _find(title_part)
            if hwnd:
                raise_window(hwnd)
                return True
        except Exception:
            return False
        time.sleep(0.25)
    return False


def bring_to_front_later(title_part, wait=20.0):
    t = threading.Thread(target=bring_to_front, args=(title_part, wait),
                         daemon=True)
    t.start()
    return t
