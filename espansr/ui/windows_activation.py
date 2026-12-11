"""One-shot focus handoff for a user-invoked Windows command popup."""

import ctypes
from ctypes import wintypes
from time import monotonic

# Expire the launch if startup stalls, even if the caller is still in front.
_HANDOFF_SECONDS = 2


class PopupActivation:
    def __init__(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._foreground = user32.GetForegroundWindow
        self._foreground.argtypes = []
        self._foreground.restype = wintypes.HWND
        self._thread = user32.GetWindowThreadProcessId
        self._thread.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self._thread.restype = wintypes.DWORD
        self._activate = user32.SetForegroundWindow
        self._activate.argtypes = [wintypes.HWND]
        self._activate.restype = wintypes.BOOL
        self._attach = user32.AttachThreadInput
        self._attach.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        self._attach.restype = wintypes.BOOL
        self._ping = user32.SendMessageTimeoutW
        self._ping.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
            wintypes.UINT,
            wintypes.UINT,
            ctypes.c_void_p,
        ]
        self._ping.restype = wintypes.LPARAM
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._current_thread = kernel32.GetCurrentThreadId
        self._current_thread.argtypes = []
        self._current_thread.restype = wintypes.DWORD
        self._caller = self._foreground()
        self._caller_thread = self._thread(self._caller, None) if self._caller else 0
        self._deadline = monotonic() + _HANDOFF_SECONDS

    def _caller_still_active(self):
        return (
            monotonic() < self._deadline
            and self._foreground() == self._caller
            and (not self._caller or self._thread(self._caller, None) == self._caller_thread)
        )

    def activate(self, popup):
        """Transfer focus once while the original caller is still foreground."""
        if not self._caller_still_active():
            return
        if self._activate(popup) or not self._caller_thread:
            return

        # WM_NULL checks that the original window is responsive before linking
        # its input queue. SMTO_BLOCK | SMTO_ABORTIFHUNG bounds that probe.
        if not self._ping(self._caller, 0, 0, 0, 0x0003, 100, None):
            return
        current = self._current_thread()
        if (
            current == self._caller_thread
            or not self._caller_still_active()
            or not self._attach(current, self._caller_thread, True)
        ):
            return
        try:
            if self._caller_still_active():
                self._activate(popup)
        finally:
            self._attach(current, self._caller_thread, False)
