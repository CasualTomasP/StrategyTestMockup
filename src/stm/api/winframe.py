"""App window without the Windows caption (the page draws its own title bar, ui/templates/shell.html).

pywebview opens it frameless (so WinForms never adds a caption's size to the window); the normal window styles are
put back, so snapping, animations and sizing stay Windows' own, and WM_NCCALCSIZE keeps caption and borders out of
the non-client area. The page covers the whole window, so it asks for moving and sizing through `start_drag`. The
public methods of WindowChrome are the page's `pywebview.api`.

Other threads only post work to the UI thread (`_ui`): showing or restoring the window from another thread leaves
the page without mouse input. The window procedure is Python and needs the GIL, so never set a .NET property such as
`Form.TopMost` from another thread either: it keeps the GIL while the UI thread answers (deadlock).
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from threading import Timer

_HITS = (2, 10, 11, 12, 13, 14, 15, 16, 17)   # HTCAPTION, HTLEFT .. HTBOTTOMRIGHT
_WM_CLOSE, _WM_NCCALCSIZE, _WM_NCACTIVATE, _WM_NCLBUTTONDOWN = 0x10, 0x83, 0x86, 0xA1
_SW_MAXIMIZE, _SW_SHOW, _SW_MINIMIZE, _SW_RESTORE = 3, 5, 6, 9
_STYLES = 0x00CF0000      # caption, system menu, sizing border, minimize and maximize box


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def _user32():
    u = ctypes.WinDLL("user32")               # own instance: the argtypes below stay out of pywebview's windll
    msg = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    u.CallWindowProcW.argtypes, u.CallWindowProcW.restype = (ctypes.c_void_p, *msg), wintypes.LPARAM
    u.SendMessageW.argtypes, u.SendMessageW.restype = msg, wintypes.LPARAM
    u.PostMessageW.argtypes = msg
    u.SetWindowLongPtrW.argtypes, u.SetWindowLongPtrW.restype = (wintypes.HWND, ctypes.c_int, ctypes.c_void_p), ctypes.c_void_p
    u.GetWindowLongPtrW.argtypes, u.GetWindowLongPtrW.restype = (wintypes.HWND, ctypes.c_int), wintypes.LPARAM
    u.SetForegroundWindow.argtypes = (wintypes.HWND,)
    u.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT)
    for name in ("IsZoomed", "IsIconic"):
        getattr(u, name).argtypes = (wintypes.HWND,)
    u.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    u.MonitorFromRect.argtypes, u.MonitorFromRect.restype = (ctypes.c_void_p, wintypes.DWORD), wintypes.HMONITOR
    u.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.c_void_p)
    return u


class WindowChrome:
    def __init__(self) -> None:                # private names: pywebview does not expose them to the page
        self._u = self._hwnd = self._form = self._proc = None

    def _install(self, form) -> None:
        """Run on the GUI thread, once the window exists and before it is shown."""
        if sys.platform != "win32":
            return
        u = self._u = _user32()
        self._form, self._hwnd = form, form.Handle.ToInt64()
        wndproc = ctypes.WINFUNCTYPE(wintypes.LPARAM, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        old = None

        def proc(hwnd, msg, wp, lp):
            if msg == _WM_NCCALCSIZE and wp:
                if u.IsZoomed(hwnd):           # a maximized window overhangs the monitor: the page gets the work area
                    rect = wintypes.RECT.from_address(lp)
                    info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
                    if u.GetMonitorInfoW(u.MonitorFromRect(ctypes.byref(rect), 2), ctypes.byref(info)):
                        ctypes.memmove(lp, ctypes.byref(info.rcWork), ctypes.sizeof(wintypes.RECT))
                return 0                       # otherwise the whole window is client area: no caption, no borders
            if msg == _WM_NCACTIVATE:
                lp = -1                        # activation must not repaint a caption
            return u.CallWindowProcW(old, hwnd, msg, wp, lp)

        self._proc = wndproc(proc)             # kept alive as long as the window
        old = u.SetWindowLongPtrW(self._hwnd, -4, ctypes.cast(self._proc, ctypes.c_void_p))     # GWLP_WNDPROC
        u.SetWindowLongPtrW(self._hwnd, -16, u.GetWindowLongPtrW(self._hwnd, -16) | _STYLES)    # GWL_STYLE
        u.SetWindowPos(self._hwnd, None, 0, 0, 0, 0, 0x37)      # FRAMECHANGED, same place and size

    def _ui(self, fn) -> None:
        """Run `fn` on the UI thread, without waiting for it."""
        if self._hwnd:
            from System import Action

            self._form.BeginInvoke(Action(fn))

    def _bring_forward(self) -> None:
        """Show the window in front, as it was: a minimized one comes back, a maximized one stays maximized."""
        def show():
            u, h = self._u, self._hwnd
            u.ShowWindow(h, _SW_RESTORE if u.IsIconic(h) else _SW_SHOW)
            for above in (-1, -2):              # briefly topmost, then normal again
                u.SetWindowPos(h, above, 0, 0, 0, 0, 0x03)
            u.SetForegroundWindow(h)

        self._ui(show)

    def minimize(self) -> None:
        self._ui(lambda: self._u.ShowWindow(self._hwnd, _SW_MINIMIZE))

    def toggle_maximize(self) -> None:
        self._ui(lambda: self._u.ShowWindow(self._hwnd, _SW_RESTORE if self._u.IsZoomed(self._hwnd) else _SW_MAXIMIZE))

    def is_maximized(self) -> bool:
        return bool(self._hwnd and self._u.IsZoomed(self._hwnd))

    def close(self) -> None:
        if self._hwnd:                                             # the same as the caption's X, a moment later:
            Timer(0.2, self._u.PostMessageW, (self._hwnd, _WM_CLOSE, 0, 0)).start()   # the call's answer must still reach the page

    def start_drag(self, hit: int) -> None:
        """Move (hit 2) or size the window with the pressed mouse button, as the caption / borders would."""
        if hit not in _HITS:
            return

        def drag():
            u = self._u
            button = 2 if u.GetSystemMetrics(23) else 1           # swapped buttons
            if not u.GetAsyncKeyState(button) & 0x8000:           # released meanwhile: the window would stick to the mouse
                return
            at = wintypes.POINT()
            u.GetCursorPos(ctypes.byref(at))
            u.ReleaseCapture()
            u.SendMessageW(self._hwnd, _WM_NCLBUTTONDOWN, hit, (at.y & 0xFFFF) << 16 | (at.x & 0xFFFF))

        self._ui(drag)                                             # the UI thread owns the mouse capture
