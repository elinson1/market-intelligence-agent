"""
winconsole.py - keeps a console window from freezing a scheduled run (Windows).

A click inside a console window starts "Quick Edit" text selection (the title
then begins with "Select"). While a selection is active, Windows blocks every
program writing to that console: a scheduled run stops at its next print() and
waits, silently, until someone presses Esc or Enter in the window.

disable_quick_edit() turns Quick Edit off for this process's console, so clicks
no longer pause the run. It does nothing when there is no console (pythonw,
output redirected to a file, not Windows). Returns a short note for the log.
"""

import sys
import traceback
from datetime import datetime

# start child console programs (claude.exe, py) without a window of their own
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW

ENABLE_QUICK_EDIT_MODE = 0x0040
ENABLE_EXTENDED_FLAGS = 0x0080
STD_INPUT_HANDLE = -10


def disable_quick_edit():
    if sys.platform != "win32":
        return "not Windows; nothing to do"
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetStdHandle.restype = wintypes.HANDLE
        handle = k32.GetStdHandle(STD_INPUT_HANDLE)
        mode = wintypes.DWORD()
        if not handle or not k32.GetConsoleMode(handle, ctypes.byref(mode)):
            return "no console window; nothing to do"
        if not mode.value & ENABLE_QUICK_EDIT_MODE:
            return "Quick Edit already off"
        new = (mode.value & ~ENABLE_QUICK_EDIT_MODE) | ENABLE_EXTENDED_FLAGS
        if not k32.SetConsoleMode(handle, new):
            return f"could not turn Quick Edit off (error {ctypes.get_last_error()})"
        return "Quick Edit turned off (clicks in the window no longer pause the run)"
    except Exception as exc:  # never let this stop a run
        return f"could not check the console: {type(exc).__name__}: {exc}"


def quick_edit_is_on():
    """For tests: True/False for this process's console, None if there is no console."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetStdHandle.restype = wintypes.HANDLE
    handle = k32.GetStdHandle(STD_INPUT_HANDLE)
    mode = wintypes.DWORD()
    if not handle or not k32.GetConsoleMode(handle, ctypes.byref(mode)):
        return None
    return bool(mode.value & ENABLE_QUICK_EDIT_MODE)


def errors_to_log_if_no_console(log_dir):
    """Under pyw.exe (no console) sys.stderr is None and a crash message would be lost.
    Then error output goes to logs/pythonw_errors.log, and an uncaught error is written
    there with the time and the script. Does nothing when there is a console."""
    if sys.stderr is not None:
        return None
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / "pythonw_errors.log"
    sys.stderr = open(path, "a", encoding="utf-8", buffering=1)

    def hook(kind, value, tb):
        sys.stderr.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} uncaught error in "
                         f"{' '.join(sys.argv)}\n")
        traceback.print_exception(kind, value, tb, file=sys.stderr)
    sys.excepthook = hook
    return path
