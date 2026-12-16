"""The Windows shell of the interface (PySide6 QWebEngineView + Win32 hotkeys & input hooks).

`python -m opendive` / `python -m fastcu.live --ui` calls `run` on Windows.

  * A borderless, transparent, always-on-top, non-activating floating HUD window (hud/index.html) at
    the bottom centre of the primary screen. Focus is accepted ONLY when KeyFocus wants it (a
    confirmation card or the text field); otherwise WS_EX_NOACTIVATE keeps keyboard focus in the
    user's foreground app.
  * A full-screen, transparent, click-through ring window (hud/ring.html) moved to the target's
    monitor for Act pulses and Show me labels.
  * A native Windows System Tray icon (QSystemTrayIcon) with Start / Stop Listening, Type a Command,
    Act / Show me, Online hand-off, and Quit.
  * Global Win32 hotkeys (RegisterHotKey) for Start / Stop (Ctrl+Alt+Space), Type (Ctrl+Alt+T), and
    Menu (Ctrl+Alt+,), consumed by the OS so they never reach the front app.
  * Low-level Win32 keyboard & mouse hooks (WH_KEYBOARD_LL / WH_MOUSE_LL) for Hold-to-Talk (Ctrl+Alt),
    Escape twice (Esc Esc), and "your input takes control back" (filtering out OpenDive's own synthetic
    SendInput events via SYNTHETIC_MARK and POSTED).
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
import queue
import signal
import sys
import threading
import time

from ..live.macos import FLAGS, MODS_HELD, POSTED, SYNTHETIC_MARK
from ..live.windows import WIN_KEYCODES, parse_win_combo
from . import events as E
from .mac import (
    BOTTOM,
    DEFAULT_HOLD,
    DEFAULT_SHORTCUT,
    ESC_ESC_S,
    FLAG_CMD,
    FLAG_CTRL,
    FLAG_OPT,
    FLAG_SHIFT,
    HOLD_DELAY_S,
    HOLD_TAIL_S,
    HUD_DIR,
    MENU_SHORTCUT,
    MODS,
    PAGE_BOTTOM_PAD,
    PANEL_H,
    PANEL_W,
    PRODUCT,
    TICK_FAST_S,
    TICK_REST_AFTER_S,
    TICK_SLOW_S,
    TYPE_INPUT_JS,
    DoubleEsc,
    HoldToTalk,
    KeyFocus,
    OwnInput,
    PageQueue,
    ShortcutGate,
    js_for_events,
    normalize_command,
    page_hide_is_stale,
    parse_hold,
    shortcut_command,
    takes_control,
    wants_panel,
)

# Win32 RegisterHotKey modifier flags
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_HOTKEY = 0x0312
WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_LBUTTONDOWN = 0x0201
WM_RBUTTONDOWN = 0x0204
WM_MBUTTONDOWN = 0x0207

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

CMD_PREFIX = "__FASTCU_CMD__"
# Padding around the capsule so the CSS drop shadow renders cleanly without clipping
SHADOW_PAD_X = 36
SHADOW_PAD_TOP = 32
SHADOW_PAD_BOTTOM = 28

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", POINT),
    ]


def log(msg: str) -> None:
    print(f"[fastcu ui] {msg}", file=sys.stderr, flush=True)


def win_shortcut_label(s: str) -> str:
    """'ctrl-opt-space' -> 'Ctrl+Alt+Space' (shown in the Windows HUD & tray menu)."""
    if not s:
        return ""
    names = {
        "ctrl": "Ctrl", "control": "Ctrl",
        "opt": "Alt", "option": "Alt", "alt": "Alt",
        "cmd": "Win", "command": "Win", "win": "Win", "super": "Win",
        "shift": "Shift",
        "comma": ",", "period": ".", "space": "Space",
    }
    parts = [p.strip().lower() for p in s.replace("+", "-").split("-") if p.strip()]
    return "+".join(names.get(p, p.capitalize()) for p in parts)


def win_hold_label(s: str) -> str:
    return win_shortcut_label(s)


def win_hotkey_spec(s: str) -> tuple[int, int]:
    """'ctrl-opt-space' -> (win32_mod_flags, vk_code) for RegisterHotKey."""
    parts = [p.strip().lower() for p in s.replace("+", "-").split("-") if p.strip()]
    if len(parts) < 2:
        raise ValueError(f"cannot use {s!r} as a shortcut (modifiers + one key, e.g. ctrl-opt-space)")
    key, mods = parts[-1], parts[:-1]
    if key not in WIN_KEYCODES:
        raise ValueError(f"unknown shortcut key {key!r} in {s!r}")
    m = 0
    for mod in mods:
        if mod in ("ctrl", "control"):
            m |= MOD_CONTROL
        elif mod in ("opt", "option", "alt"):
            m |= MOD_ALT
        elif mod == "shift":
            m |= MOD_SHIFT
        elif mod in ("win", "cmd", "command", "super"):
            m |= MOD_WIN
        else:
            raise ValueError(f"unknown shortcut modifier {mod!r} in {s!r}")
    return m | MOD_NOREPEAT, WIN_KEYCODES[key]


def win_boot_script(shortcut: str) -> str:
    """Injected at DocumentCreation before hud.js runs: sets shortcut label, page shadow, and JS->Python bridge."""
    cfg = json.dumps({"shortcut": win_shortcut_label(shortcut), "opaque": False})
    return (
        f"window.fastcu = Object.assign(window.fastcu || {{}}, {cfg});"
        f"window.fastcu.bridge = function(cmd) {{"
        f"  try {{ console.log({json.dumps(CMD_PREFIX)} + JSON.stringify(cmd)); }} catch (e) {{}}"
        f"}};"
        f"document.addEventListener('DOMContentLoaded', function() {{"
        f"  document.documentElement.classList.add('fc-pageshadow');"
        f"  document.documentElement.style.setProperty('--veil', 'var(--glass)');"
        f"}});"
    )


def place_ring_win(rect_px, screens_px: list[tuple[float, float, float, float, float]]):
    """Find the screen containing `rect_px` [x, y, w, h] (physical pixels) and translate it into
    logical CSS pixels for that screen's ring window.
    `screens_px`: [(phys_x, phys_y, phys_w, phys_h, dpr), ...]. Returns (screen_index, [x, y, w, h])."""
    x, y, w, h = (float(v) for v in rect_px)
    cx, cy = x + w / 2.0, y + h / 2.0
    best, area = 0, 0.0
    for i, (sx, sy, sw, sh, _dpr) in enumerate(screens_px):
        if sx <= cx < sx + sw and sy <= cy < sy + sh:
            best = i
            break
        ow = max(0.0, min(x + w, sx + sw) - max(x, sx))
        oh = max(0.0, min(y + h, sy + sh) - max(y, sy))
        if ow * oh > area:
            best, area = i, ow * oh
    sx, sy, _, _, dpr = screens_px[best]
    dpr = max(float(dpr), 1.0)
    return best, [(x - sx) / dpr, (y - sy) / dpr, w / dpr, h / dpr]


def _set_exstyle(hwnd: int, add: int = 0, remove: int = 0) -> None:
    if sys.platform != "win32" or not hwnd:
        return
    u32 = ctypes.windll.user32
    cur = u32.GetWindowLongW(int(hwnd), GWL_EXSTYLE)
    nxt = (cur | add) & ~remove
    if nxt != cur:
        u32.SetWindowLongW(int(hwnd), GWL_EXSTYLE, nxt)


class _InputHooks:
    """Dedicated message-loop thread hosting Win32 WH_KEYBOARD_LL + WH_MOUSE_LL hooks.

    Keeps the hook callbacks sub-millisecond (never touches Python GUI objects or models; only posts
    plain tuples into a thread-safe queue that the Qt timer drains)."""

    MOD_VKS = {
        0x10: FLAG_SHIFT, 0xA0: FLAG_SHIFT, 0xA1: FLAG_SHIFT,
        0x11: FLAG_CTRL, 0xA2: FLAG_CTRL, 0xA3: FLAG_CTRL,
        0x12: FLAG_OPT, 0xA4: FLAG_OPT, 0xA5: FLAG_OPT,
        0x5B: FLAG_CMD, 0x5C: FLAG_CMD,
    }

    def __init__(self, out_queue: queue.Queue):
        self.out = out_queue
        self._thread: threading.Thread | None = None
        self._tid: int = 0
        self._stop = threading.Event()
        self._mods = 0

    def start(self) -> None:
        if sys.platform != "win32":
            return
        self._thread = threading.Thread(target=self._run, name="fastcu-win-hooks", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._tid:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)  # WM_QUIT
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=1.0)

    def _run(self) -> None:
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        self._tid = k32.GetCurrentThreadId()
        HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        u32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        u32.CallNextHookEx.restype = ctypes.c_ssize_t

        def kb_proc(code, wp, lp):
            if code >= 0:
                try:
                    info = ctypes.cast(lp, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    vk = int(info.vkCode)
                    extra = int(info.dwExtraInfo)
                    down = wp in (WM_KEYDOWN, WM_SYSKEYDOWN)
                    up = wp in (WM_KEYUP, WM_SYSKEYUP)
                    mod_bit = self.MOD_VKS.get(vk)
                    if mod_bit is not None:
                        if down:
                            self._mods |= mod_bit
                        elif up:
                            self._mods &= ~mod_bit
                        self.out.put(("mods", self._mods, time.monotonic()))
                    elif down:
                        self.out.put(("key", vk, self._mods, extra, time.monotonic()))
                except Exception:
                    pass
            return u32.CallNextHookEx(None, code, wp, lp)

        def ms_proc(code, wp, lp):
            if code >= 0 and wp in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN):
                try:
                    info = ctypes.cast(lp, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                    self.out.put(("mouse", (float(info.pt.x), float(info.pt.y)), int(info.dwExtraInfo), time.monotonic()))
                except Exception:
                    pass
            return u32.CallNextHookEx(None, code, wp, lp)

        self._kb_cb = HOOKPROC(kb_proc)
        self._ms_cb = HOOKPROC(ms_proc)
        h_kb = u32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kb_cb, None, 0)
        h_ms = u32.SetWindowsHookExW(WH_MOUSE_LL, self._ms_cb, None, 0)
        try:
            msg = MSG()
            while not self._stop.is_set():
                r = u32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if r <= 0:
                    break
                u32.TranslateMessage(ctypes.byref(msg))
                u32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if h_kb:
                u32.UnhookWindowsHookEx(h_kb)
            if h_ms:
                u32.UnhookWindowsHookEx(h_ms)


def run(engine, outbox: queue.Queue, shortcut: str = DEFAULT_SHORTCUT, type_shortcut: str = "",
        hold: str = "") -> int:
    """Start the Windows HUD shell (main thread) and engine (worker thread); returns when quit."""
    if sys.platform != "win32":
        raise RuntimeError("fastcu.ui.win requires Windows")
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("the Windows interface must run on the main thread")

    try:
        from PySide6.QtCore import QAbstractNativeEventFilter, QPoint, Qt, QTimer, QUrl
        from PySide6.QtGui import QAction, QColor, QCursor, QIcon, QPainter, QPixmap
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineScript
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QVBoxLayout, QWidget
    except ImportError as e:
        raise RuntimeError(
            f"PySide6 is required for the Windows HUD interface ({e}); run: uv pip install PySide6"
        ) from e

    # Set DPI awareness before QApplication creates windows
    from ..win.uia import set_dpi_aware
    set_dpi_aware()

    # Keep Chromium GPU compositing smooth and suppress noisy stderr warnings
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-logging --log-level=3")

    app = QApplication.instance() or QApplication([PRODUCT])
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(PRODUCT)

    def make_tray_icon(active: bool = False) -> QIcon:
        pm = QPixmap(64, 64)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        bg = QColor("#0a7aff" if active else "#2c2c32")
        p.setBrush(bg)
        p.setPen(Qt.NoPen)
        p.drawEllipse(4, 4, 56, 56)
        p.setBrush(QColor("#ffffff"))
        bars = [(18, 26, 6, 12), (26, 18, 6, 28), (34, 21, 6, 22), (42, 27, 6, 10)]
        for bx, by, bw, bh in bars:
            p.drawRoundedRect(bx, by, bw, bh, 3, 3)
        p.end()
        return QIcon(pm)

    class BridgePage(QWebEnginePage):
        def __init__(self, on_cmd, parent=None):
            super().__init__(parent)
            self._on_cmd = on_cmd

        def javaScriptConsoleMessage(self, level, message, lineNumber, sourceID):
            if message.startswith(CMD_PREFIX):
                try:
                    data = json.loads(message[len(CMD_PREFIX):])
                    self._on_cmd(data)
                except Exception as exc:
                    log(f"bridge command error: {exc}")

    class WinShell:
        def __init__(self):
            self.engine = engine
            self.outbox = outbox
            self.shortcut = shortcut or DEFAULT_SHORTCUT
            self.type_shortcut = type_shortcut
            self.hold_spec = hold
            self.hold = HoldToTalk(parse_hold(hold)) if hold else None
            self.focus = KeyFocus()
            self.own = OwnInput(POSTED)
            self.double_esc = DoubleEsc(ESC_ESC_S)
            self.gate_sc = ShortcutGate()
            self.queues = {"hud": PageQueue(), "ring": PageQueue()}
            self.hook_q: queue.Queue = queue.Queue()
            self.hooks = _InputHooks(self.hook_q)
            self.visible = False
            self.ring_screen = -1
            self.last_active = time.monotonic()
            self._down = False
            self._hotkeys: dict[int, callable] = {}
            self._hotkey_hwnd = 0
            self.icon_idle = make_tray_icon(False)
            self.icon_on = make_tray_icon(True)
            self._build_windows()
            self._build_tray()
            self._install_hotkeys()

        def _build_windows(self):
            # --- HUD capsule window
            self.panel = QWidget()
            self.panel.setWindowFlags(
                Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
            )
            self.panel.setAttribute(Qt.WA_TranslucentBackground, True)
            self.panel.setAttribute(Qt.WA_ShowWithoutActivating, True)

            lay = QVBoxLayout(self.panel)
            lay.setContentsMargins(0, 0, 0, 0)
            self.hud_view = QWebEngineView(self.panel)
            self.hud_page = BridgePage(self.on_command, self.hud_view)
            self.hud_view.setPage(self.hud_page)
            self.hud_view.setAttribute(Qt.WA_TranslucentBackground, True)
            self.hud_view.setStyleSheet("background: transparent;")
            self.hud_page.setBackgroundColor(Qt.transparent)
            self.hud_view.setContextMenuPolicy(Qt.NoContextMenu)

            boot = QWebEngineScript()
            boot.setName("fastcu-boot")
            boot.setInjectionPoint(QWebEngineScript.DocumentCreation)
            boot.setWorldId(QWebEngineScript.MainWorld)
            boot.setSourceCode(win_boot_script(self.shortcut))
            self.hud_page.scripts().insert(boot)
            self.hud_page.loadFinished.connect(lambda ok: self._page_loaded("hud"))
            lay.addWidget(self.hud_view)

            self.panel_w = PANEL_W + 2 * SHADOW_PAD_X
            self.panel_h = PANEL_H + SHADOW_PAD_TOP + SHADOW_PAD_BOTTOM
            self._position_panel(self.panel_h)
            self.hud_view.load(QUrl.fromLocalFile(os.path.join(HUD_DIR, "index.html")))

            # --- Ring overlay window (full-screen, click-through)
            self.ring = QWidget()
            self.ring.setWindowFlags(
                Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput
            )
            self.ring.setAttribute(Qt.WA_TranslucentBackground, True)
            self.ring.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self.ring.setAttribute(Qt.WA_ShowWithoutActivating, True)
            rlay = QVBoxLayout(self.ring)
            rlay.setContentsMargins(0, 0, 0, 0)
            self.ring_view = QWebEngineView(self.ring)
            self.ring_page = BridgePage(lambda c: None, self.ring_view)
            self.ring_view.setPage(self.ring_page)
            self.ring_view.setAttribute(Qt.WA_TranslucentBackground, True)
            self.ring_view.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self.ring_view.setStyleSheet("background: transparent;")
            self.ring_page.setBackgroundColor(Qt.transparent)
            self.ring_page.loadFinished.connect(lambda ok: self._page_loaded("ring"))
            rlay.addWidget(self.ring_view)

            scr = app.primaryScreen()
            if scr is not None:
                self.ring.setGeometry(scr.geometry())
                self.ring_screen = 0
            self.ring_view.load(QUrl.fromLocalFile(os.path.join(HUD_DIR, "ring.html")))

        def _position_panel(self, height: int):
            scr = app.primaryScreen()
            if scr is None:
                return
            avail = scr.availableGeometry()
            x = avail.x() + (avail.width() - self.panel_w) // 2
            y = avail.y() + avail.height() - height - BOTTOM + SHADOW_PAD_BOTTOM
            self.panel.setGeometry(int(x), int(y), int(self.panel_w), int(height))

        def _show_panel(self, show: bool):
            if show == self.visible:
                return
            self.visible = show
            if show:
                self.panel.show()
                hwnd = int(self.panel.winId())
                add = WS_EX_TOOLWINDOW | (0 if self.focus.wants_key() else WS_EX_NOACTIVATE)
                _set_exstyle(hwnd, add=add)
                if not self.ring.isVisible():
                    self.ring.show()
                    _set_exstyle(int(self.ring.winId()), add=WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
            else:
                self.panel.hide()

        def _do_focus(self, action: str | None):
            if action is None:
                return
            hwnd = int(self.panel.winId())
            if action == "make_key":
                _set_exstyle(hwnd, remove=WS_EX_NOACTIVATE)
                self._show_panel(True)
                self.panel.activateWindow()
                self.panel.raise_()
                self.hud_view.setFocus()
            elif action == "relinquish":
                _set_exstyle(hwnd, add=WS_EX_NOACTIVATE)
                # Return focus to the user's last foreground window if known
                reader = getattr(getattr(self.engine.session.hands.ops, "_ops", self.engine.session.hands.ops), "reader", None)
                last = getattr(reader, "_last_front", None) if reader is not None else None
                if last and last.get("hwnd"):
                    try:
                        reader._focus_hwnd(last["hwnd"])
                    except Exception:
                        pass

        def keys_leave_panel(self):
            """Called from the engine thread right before posting keystrokes: ensure our HUD doesn't steal them."""
            if self.focus.wants_key():
                QTimer.singleShot(0, lambda: self._do_focus(self.focus.leave()))
                time.sleep(0.04)

        def _build_tray(self):
            self.tray = QSystemTrayIcon(self.icon_idle, app)
            self.tray.setToolTip(f"{PRODUCT} ({win_shortcut_label(self.shortcut)})")
            self.menu = QMenu()

            self.act_listen = QAction(f"Start Listening\t{win_shortcut_label(self.shortcut)}", self.menu)
            self.act_listen.triggered.connect(self.toggle_listen)
            self.menu.addAction(self.act_listen)

            t_lbl = f"Type a Command\t{win_shortcut_label(self.type_shortcut)}" if self.type_shortcut else "Type a Command"
            self.act_type = QAction(t_lbl, self.menu)
            self.act_type.triggered.connect(self.type_input)
            self.menu.addAction(self.act_type)

            self.menu.addSeparator()

            self.act_mode_act = QAction("Act (execute commands)", self.menu, checkable=True)
            self.act_mode_act.triggered.connect(lambda: self.engine.command(E.command("mode", mode="act")))
            self.menu.addAction(self.act_mode_act)

            self.act_mode_show = QAction("Show me (dry run)", self.menu, checkable=True)
            self.act_mode_show.triggered.connect(lambda: self.engine.command(E.command("mode", mode="show")))
            self.menu.addAction(self.act_mode_show)

            self.act_handoff = QAction("Online hand-off", self.menu, checkable=True)
            self.act_handoff.triggered.connect(self._toggle_handoff)
            self.menu.addAction(self.act_handoff)

            self.menu.addSeparator()

            self.act_quit = QAction(f"Quit {PRODUCT}", self.menu)
            self.act_quit.triggered.connect(self.quit)
            self.menu.addAction(self.act_quit)

            self.menu.aboutToShow.connect(self.update_menu)
            self.tray.setContextMenu(self.menu)
            self.tray.activated.connect(self._on_tray_click)
            self.tray.show()

        def _on_tray_click(self, reason):
            if reason == QSystemTrayIcon.Trigger:
                self.toggle_listen()

        def _toggle_handoff(self):
            st = getattr(self.engine.tr, "handoff_status", None) or {}
            nxt = "local" if st.get("mode") == "online" else "online"
            self.engine.command(E.command("handoff_mode", mode=nxt))

        def update_menu(self):
            tr = self.engine.tr
            active = tr.listening or tr.state not in ("idle", "stopped")
            self.tray.setIcon(self.icon_on if active else self.icon_idle)
            sc = win_shortcut_label(self.shortcut)
            self.act_listen.setText(f"{'Stop' if active else 'Start Listening'}\t{sc}")
            self.act_mode_act.setChecked(tr.mode == "act")
            self.act_mode_show.setChecked(tr.mode != "act")
            ho = getattr(tr, "handoff_status", None) or {}
            self.act_handoff.setChecked(ho.get("mode") == "online")
            self.act_handoff.setEnabled(bool(ho.get("available")) or ho.get("mode") == "online")

        def _install_hotkeys(self):
            u32 = ctypes.windll.user32
            # Hidden message-only host window for RegisterHotKey
            self._hk_host = QWidget()
            self._hotkey_hwnd = int(self._hk_host.winId())

            specs = [(1, self.shortcut, self.on_shortcut)]
            if self.type_shortcut:
                specs.append((2, self.type_shortcut, self.type_input))
            specs.append((3, MENU_SHORTCUT, self.open_menu_at_cursor))

            for hid, spec, cb in specs:
                try:
                    mods, vk = win_hotkey_spec(spec)
                    if u32.RegisterHotKey(self._hotkey_hwnd, hid, mods, vk):
                        self._hotkeys[hid] = cb
                    else:
                        log(f"could not register hotkey {win_shortcut_label(spec)} (already in use)")
                except Exception as exc:
                    log(f"hotkey {spec!r}: {exc}")

            shell_ref = self

            class HotKeyFilter(QAbstractNativeEventFilter):
                def nativeEventFilter(self, eventType, message):
                    if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                        try:
                            msg = ctypes.cast(int(message), ctypes.POINTER(MSG)).contents
                            if msg.message == WM_HOTKEY:
                                cb = shell_ref._hotkeys.get(int(msg.wParam))
                                if cb is not None:
                                    cb()
                                    return True, 0
                        except Exception:
                            pass
                    return False, 0

            self._filter = HotKeyFilter()
            app.installNativeEventFilter(self._filter)

        def open_menu_at_cursor(self):
            self.update_menu()
            self.menu.popup(QCursor.pos())

        def on_shortcut(self):
            if not self.gate_sc.accept(time.monotonic()):
                return
            if self.hold is not None:
                res = self.hold.key()
                if res == "cancel":
                    self.engine.listen(False)
            self.toggle_listen()

        def toggle_listen(self):
            cmd = shortcut_command(self.engine.tr.state, self.engine.tr.listening)
            if cmd == "listen":
                self.engine.listen(True)
            else:
                self.engine.stop("shortcut")
            self.update_menu()

        def type_input(self):
            if self.hold is not None:
                self.hold.key()
            self.focus.on_focus(True)
            self._do_focus("make_key")
            self.hud_page.runJavaScript(TYPE_INPUT_JS)

        def _page_loaded(self, name: str):
            pending = self.queues[name].page_loaded()
            self._send(name, pending)

        def _send(self, name: str, events: list):
            if not events:
                return
            page = self.hud_page if name == "hud" else self.ring_page
            page.runJavaScript(js_for_events(events))

        def _for_ring(self, e: dict) -> dict:
            if e.get("type") != "action" or not e.get("rect"):
                return e
            screens = app.screens()
            if not screens:
                return e
            frames = []
            for s in screens:
                g = s.geometry()
                dpr = float(s.devicePixelRatio() or 1.0)
                frames.append((g.x() * dpr, g.y() * dpr, g.width() * dpr, g.height() * dpr, dpr))
            i, rect = place_ring_win(e["rect"], frames)
            if i != self.ring_screen:
                self.ring.setGeometry(screens[i].geometry())
                self.ring_screen = i
            return {**e, "rect": rect}

        def on_command(self, c):
            c = normalize_command(c)
            try:
                E.validate_command(c)
            except ValueError as e:
                log(f"command dropped: {e}")
                return
            if c["cmd"] == "layout":
                self._fit(c)
                return
            if c["cmd"] == "focus":
                self._do_focus(self.focus.on_focus(c["on"]))
                return
            self.engine.command(c)

        def _fit(self, c: dict):
            if c.get("visible") is False:
                if page_hide_is_stale(self.engine.tr.state, getattr(self.engine.tr, "listening", False)):
                    return
                self._show_panel(False)
                return
            h = int(round(max(PANEL_H, float(c["height"]) + 2 * PAGE_BOTTOM_PAD) + SHADOW_PAD_TOP + SHADOW_PAD_BOTTOM))
            if abs(self.panel.height() - h) > 1:
                self.panel_h = h
                self._position_panel(h)
            if c.get("visible"):
                self._show_panel(True)

        def _drain_hooks(self):
            now = time.monotonic()
            while True:
                try:
                    ev = self.hook_q.get_nowait()
                except queue.Empty:
                    break
                kind = ev[0]
                if kind == "mods":
                    _, mods, t = ev
                    if self.hold is not None:
                        if mods & MODS == self.hold.mods:
                            MODS_HELD.set()
                            self.engine.prime()
                        else:
                            MODS_HELD.clear()
                        act = self.hold.flags(mods, t)
                        if act == "stop":
                            self.engine.listen(False, flush=True, tail_s=HOLD_TAIL_S)
                elif kind == "key":
                    _, vk, mods, extra, t = ev
                    if self.hold is not None:
                        res = self.hold.key()
                        if res == "cancel":
                            self.engine.listen(False)
                        elif res == "restore":
                            self.engine.listen(True, held=False)
                        else:
                            self.engine.unprime()
                    if vk == WIN_KEYCODES["esc"]:
                        if self.double_esc.press(t):
                            self.engine.stop("escape")
                            continue
                    ours = self.own.is_ours({"kind": "key", "code": vk, "flags": mods, "marker": extra}, now=t)
                    if takes_control(self.engine.tr.state, ours, self.panel.isActiveWindow()):
                        self.engine.stop("your input")
                elif kind == "mouse":
                    _, loc, extra, t = ev
                    ours = self.own.is_ours({"kind": "mouse", "loc": loc, "marker": extra}, now=t)
                    if takes_control(self.engine.tr.state, ours, self.panel.isActiveWindow()):
                        self.engine.stop("your input")

            if self.hold is not None:
                tr = self.engine.tr
                free = not tr.listening and tr.state in ("idle", "stopped")
                takeover = tr.listening and not self.engine._held
                if self.hold.due(now, free, takeover):
                    self.engine.listen(True, held=True)

        def drain(self):
            self._drain_hooks()
            hud, ring, menu = [], [], False
            while True:
                try:
                    e = self.outbox.get_nowait()
                except queue.Empty:
                    break
                self.last_active = time.monotonic()
                if wants_panel(e):
                    self._show_panel(True)
                hud += self.queues["hud"].push(e)
                ring += self.queues["ring"].push(self._for_ring(e))
                self._do_focus(self.focus.on_event(e))
                menu = menu or e["type"] in ("mode", "state", "hello", "handoff_mode")
            self._send("hud", hud)
            self._send("ring", ring)
            if menu:
                self.update_menu()
            # Adaptive tick rate
            busy = self.visible or self.engine.tr.listening or (self.hold is not None and self.hold.waiting)
            want_ms = int(TICK_FAST_S * 1000) if (busy or time.monotonic() - self.last_active < TICK_REST_AFTER_S) else int(TICK_SLOW_S * 1000)
            if self.timer.interval() != want_ms:
                self.timer.setInterval(want_ms)

        def shutdown(self):
            if self._down:
                return
            self._down = True
            self.timer.stop()
            self.hooks.stop()
            u32 = ctypes.windll.user32
            for hid in list(self._hotkeys):
                try:
                    u32.UnregisterHotKey(self._hotkey_hwnd, hid)
                except Exception:
                    pass
            self._hotkeys.clear()
            try:
                app.removeNativeEventFilter(self._filter)
            except Exception:
                pass
            try:
                self.tray.hide()
            except Exception:
                pass
            try:
                self.panel.close()
                self.ring.close()
            except Exception:
                pass
            try:
                self.engine.close()
            except Exception:
                pass
            t = getattr(self.engine, "thread", None)
            if t is not None:
                t.join(timeout=3.0)

        def quit(self):
            self.shutdown()
            app.quit()

        def run(self):
            ops = getattr(self.engine, "ops", None)
            if ops is not None and hasattr(ops, "before_keys"):
                ops.before_keys = self.keys_leave_panel
            self.hooks.start()
            self.timer = QTimer()
            self.timer.setInterval(int(TICK_FAST_S * 1000))
            self.timer.timeout.connect(self.drain)
            self.timer.start()

            signal.signal(signal.SIGINT, lambda *a: self.quit())
            if hasattr(signal, "SIGTERM"):
                signal.signal(signal.SIGTERM, lambda *a: self.quit())

            self.engine.start()
            sc_lbl = win_shortcut_label(self.shortcut)
            hold_lbl = f" | hold {win_hold_label(self.hold_spec)} to talk" if self.hold_spec else ""
            type_lbl = f" | {win_shortcut_label(self.type_shortcut)} to type" if self.type_shortcut else ""
            log(f"{PRODUCT} ready in the system tray ({sc_lbl} listen{hold_lbl}{type_lbl} | Esc Esc stop)")
            try:
                app.exec()
            finally:
                self.shutdown()

    WinShell().run()
    return 0
