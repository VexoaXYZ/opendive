"""The only part of fastcu that ACTS on Windows: UIA invoke/focus, Win32 SendInput clicks/keys/typing,
app activation, system actions, and in-memory screenshots.

Mirrors fastcu.live.macos.MacOps so fastcu.live.hands, fastcu.agent.loop, and fastcu.ui.engine
work seamlessly on Windows without changing macOS behavior.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime
import io
import os
import subprocess
import sys
import time

from ..mac import tree as T
from ..win.uia import set_dpi_aware
from .macos import (
    FLAGS,
    MODS_HELD,
    MODS_WAIT_S,
    MOUSE_BUTTONS,
    POSTED,
    SYNTHETIC_MARK,
    ScreenLocked,
    ScreenshotError,
    Shot,
    fit_size,
    png_size,
    utf16_chunks,
)

# Windows Virtual-Key codes (VK_*) matching fastcu.live.macos.KEYCODES names
WIN_KEYCODES: dict[str, int] = {
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz"},
    **{str(d): ord(str(d)) for d in range(10)},
    "return": 0x0D, "enter": 0x0D, "tab": 0x09, "space": 0x20,
    "delete": 0x08, "backspace": 0x08, "esc": 0x1B, "escape": 0x1B,
    "forward_delete": 0x2E, "home": 0x24, "end": 0x23,
    "page_up": 0x21, "page_down": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
    "minus": 0xBD, "equal": 0xBB, "left_bracket": 0xDB, "right_bracket": 0xDD,
    "quote": 0xDE, "semicolon": 0xBA, "backslash": 0xDC, "comma": 0xBC,
    "slash": 0xBF, "period": 0xBE, "grave": 0xC0,
    "win": 0x5B, "lwin": 0x5B, "rwin": 0x5C, "print_screen": 0x2C,
}

# Modifier name -> Win32 VK code
WIN_MOD_VKS: dict[str, int] = {
    "shift": 0x10,    # VK_SHIFT
    "ctrl": 0x11,     # VK_CONTROL
    "control": 0x11,
    "alt": 0x12,      # VK_MENU
    "opt": 0x12,
    "option": 0x12,
    "win": 0x5B,      # VK_LWIN
    "super": 0x5B,
    "meta": 0x5B,
    "cmd": 0x11,      # macOS Cmd shortcuts map to Ctrl on Windows by default
}

# Media key name -> Win32 VK code
WIN_MEDIA_VKS: dict[str, int] = {
    "sound_up": 0xAF,         # VK_VOLUME_UP
    "sound_down": 0xAE,       # VK_VOLUME_DOWN
    "mute": 0xAD,             # VK_VOLUME_MUTE
    "play": 0xB3,             # VK_MEDIA_PLAY_PAUSE
    "next": 0xB0,             # VK_MEDIA_NEXT_TRACK
    "previous": 0xB1,         # VK_MEDIA_PREV_TRACK
}

# SendInput ctypes definitions (64-bit & 32-bit Windows safe)
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,  # page/home/end/arrows
    0x2D, 0x2E, 0x5B, 0x5C, 0x5D,                    # ins/del/win/apps
}

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]


def screen_off_win() -> str:
    """Why nothing may be done now on Windows: "the screen is locked" or "" (go ahead)."""
    if sys.platform != "win32":
        return ""
    try:
        u32 = ctypes.windll.user32
        # OpenInputDesktop(0, False, DESKTOP_READOBJECTS=0x0001)
        hdesk = u32.OpenInputDesktop(0, False, 0x0001)
        if not hdesk:
            return "the screen is locked"
        try:
            # UOI_NAME = 2
            buf = ctypes.create_unicode_buffer(256)
            needed = wintypes.DWORD(0)
            if u32.GetUserObjectInformationW(hdesk, 2, buf, ctypes.sizeof(buf), ctypes.byref(needed)):
                name = buf.value.casefold()
                if name and name != "default":
                    return "the screen is locked"
        finally:
            u32.CloseDesktop(hdesk)
    except Exception:
        pass
    return ""


def _wait_mods_released_win(timeout: float = MODS_WAIT_S, clock=time.monotonic, sleep=time.sleep) -> float:
    """Wait while push-to-talk hold keys (Ctrl+Alt) are physically down."""
    if not MODS_HELD.is_set():
        return 0.0
    u32 = ctypes.windll.user32 if sys.platform == "win32" else None
    t0 = clock()
    while MODS_HELD.is_set() and clock() - t0 < timeout:
        if u32 is not None:
            ctrl = bool(u32.GetAsyncKeyState(0x11) & 0x8000)
            alt = bool(u32.GetAsyncKeyState(0x12) & 0x8000)
            if not (ctrl or alt):
                MODS_HELD.clear()
                break
        sleep(0.01)
    sleep(0.03)
    return clock() - t0


def _send_inputs(items: list[INPUT]) -> None:
    why = screen_off_win()
    if why:
        raise ScreenLocked("post input", why)
    _wait_mods_released_win()
    arr = (INPUT * len(items))(*items)
    ctypes.windll.user32.SendInput(len(items), arr, ctypes.sizeof(INPUT))


def parse_win_combo(combo: str) -> tuple[int, list[int], int]:
    """'ctrl-shift-t' -> (vk, [modifier_vks], flags_mask)."""
    parts = [p.strip() for p in combo.lower().replace("+", "-").split("-") if p.strip()]
    if not parts:
        raise ValueError(f"cannot press {combo!r}")
    key, mods = parts[-1], parts[:-1]
    if key not in WIN_KEYCODES:
        raise ValueError(f"cannot press {combo!r}")
    mod_vks: list[int] = []
    flags = 0
    for m in mods:
        if m not in WIN_MOD_VKS:
            raise ValueError(f"cannot press {combo!r}")
        vk = WIN_MOD_VKS[m]
        if vk not in mod_vks:
            mod_vks.append(vk)
        if m == "shift":
            flags |= FLAGS["shift"]
        elif m in ("ctrl", "control", "cmd"):
            flags |= FLAGS["ctrl"]
        elif m in ("alt", "opt", "option"):
            flags |= FLAGS["opt"]
        elif m in ("win", "super", "meta"):
            flags |= FLAGS["cmd"]
    return WIN_KEYCODES[key], mod_vks, flags


def _flags_to_mod_vks(flags: int) -> list[int]:
    out = []
    if flags & FLAGS["shift"]:
        out.append(0x10)
    if flags & FLAGS["ctrl"]:
        out.append(0x11)
    if flags & FLAGS["opt"]:
        out.append(0x12)
    if flags & FLAGS["cmd"]:
        out.append(0x11)  # Cmd in agent combos -> Ctrl on Windows
    return list(dict.fromkeys(out))


def _vk_input(vk: int, up: bool = False) -> INPUT:
    fl = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0)
    return INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=fl, time=0, dwExtraInfo=SYNTHETIC_MARK))


def _move_cursor_abs(x: float, y: float) -> INPUT:
    u32 = ctypes.windll.user32
    vx = u32.GetSystemMetrics(76)   # SM_XVIRTUALSCREEN
    vy = u32.GetSystemMetrics(77)   # SM_YVIRTUALSCREEN
    vw = max(1, u32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
    vh = max(1, u32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN
    nx = int(round((float(x) - vx) * 65535.0 / max(1, vw - 1)))
    ny = int(round((float(y) - vy) * 65535.0 / max(1, vh - 1)))
    return INPUT(
        type=INPUT_MOUSE,
        mi=MOUSEINPUT(
            dx=nx, dy=ny, mouseData=0,
            dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
            time=0, dwExtraInfo=SYNTHETIC_MARK,
        ),
    )


def _adjust_brightness_wmi(delta: int) -> bool:
    """Adjust laptop display brightness via WMI (+/- delta%). Returns True if changed."""
    ps = (
        "$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction SilentlyContinue; "
        "$b = (Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction SilentlyContinue).CurrentBrightness; "
        f"if ($m -and $null -ne $b) {{ $n = [Math]::Max(0, [Math]::Min(100, [int]$b + ({int(delta)}))); "
        "$m.WmiSetBrightness(1, $n) | Out-Null; Write-Output $n } else { exit 1 }"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=6)
    return r.returncode == 0


def _toggle_dark_mode_win() -> str:
    """Toggle Windows 10/11 Dark/Light theme in Registry and notify Explorer."""
    import winreg
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
        try:
            cur, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
        except FileNotFoundError:
            cur = 1
        nxt = 0 if cur else 1
        winreg.SetValueEx(k, "AppsUseLightTheme", 0, winreg.REG_DWORD, nxt)
        winreg.SetValueEx(k, "SystemUsesLightTheme", 0, winreg.REG_DWORD, nxt)
    # Broadcast WM_SETTINGCHANGE ("ImmersiveColorSet")
    try:
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 0x0002, 1000, None)
    except Exception:
        pass
    return "dark mode on" if nxt == 0 else "light mode on"


def _toggle_wifi_win() -> tuple[bool, str]:
    """Toggle Windows Wi-Fi interface via netsh."""
    r = subprocess.run(["netsh", "interface", "show", "interface"], capture_output=True, text=True, timeout=8)
    if r.returncode != 0:
        return False, (r.stderr or r.stdout or "netsh failed").strip()[:160]
    iface, enabled = None, None
    for line in (r.stdout or "").splitlines():
        if "wi-fi" in line.lower() or "wireless" in line.lower():
            parts = line.split()
            if len(parts) >= 4:
                enabled = parts[0].lower() == "enabled"
                iface = " ".join(parts[3:])
                break
    if not iface:
        return False, "no Wi-Fi interface found"
    target = "disabled" if enabled else "enabled"
    r2 = subprocess.run(["netsh", "interface", "set", "interface", iface, f"admin={target}"],
                        capture_output=True, text=True, timeout=8)
    if r2.returncode != 0:
        return False, ((r2.stderr or r2.stdout or "").strip()[:160]
                       or "toggling Wi-Fi requires Administrator privileges on Windows")
    return True, f"Wi-Fi {target}"


def _empty_recycle_bin_win() -> bool:
    # SHERB_NOCONFIRMATION (1) | SHERB_NOPROGRESSUI (2) | SHERB_NOSOUND (4)
    res = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 1 | 2 | 4)
    # S_OK (0) or E_UNEXPECTED (already empty: 0x8000FFFF)
    return res in (0, -2147418113)


class WinOps:
    """Operations on Windows, over fastcu.win.uia.WinReader. Drop-in equivalent of MacOps."""

    platform = "win32"

    def __init__(self, reader):
        set_dpi_aware()
        self.reader = reader
        self.ax = reader.ax

    # -- reading
    def front(self) -> dict | None:
        return self.reader.front()

    def attr(self, el, name: str):
        return self.ax.attr(el, name)

    def attrs(self, el, names) -> dict:
        return self.ax.attrs(el, names)

    def action_names(self, el) -> list[str]:
        return self.ax.action_names(el)

    def focused_element(self, pid: int):
        return self.ax.attr_raw(self.ax.app_element(pid), "AXFocusedUIElement")

    def menu_item(self, pid: int, path: list[str]):
        """Find a menu item by its path titles in the app's MenuBar."""
        node = self.ax.attr_raw(self.ax.app_element(pid), "AXMenuBar")
        for depth, title in enumerate(path):
            if node is None:
                return None
            kids = self.ax.attr_raw(node, T.CHILDREN) or []
            if depth > 0:
                menus = [k for k in kids if self.ax.attr(k, "AXRole") == "AXMenu"]
                kids = (self.ax.attr_raw(menus[0], T.CHILDREN) or []) if menus else kids
            found = None
            for k in kids:
                t = T.clean(self.ax.attr(k, "AXTitle") or "")
                if t == title:
                    found = k
                    break
            node = found
        return node

    def running_apps(self) -> list[dict]:
        return self.reader.running_apps()

    def app_element(self, pid: int):
        return self.ax.app_element(pid)

    # -- acting
    def perform(self, el, action: str = "AXPress") -> int:
        why = screen_off_win()
        if why:
            raise ScreenLocked("press", why)
        return self.ax.perform(el, action)

    def set_attr(self, el, name: str, value) -> int | str:
        why = screen_off_win()
        if why:
            raise ScreenLocked("set a value", why)
        return self.ax.set_attr(el, name, value)

    def activate(self, name: str, timeout: float = 10.0) -> dict:
        why = screen_off_win()
        if why:
            raise ScreenLocked("open an app", why)
        return self.reader.activate(name, launch=True, timeout=timeout, settle=0.3)

    def run(self, argv: list[str], timeout: float = 15.0) -> subprocess.CompletedProcess:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)

    def osascript(self, script: str, js: bool = False, timeout: float = 15.0) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(["osascript"], 1, "", "osascript is macOS-only")

    def open_target(self, target: str, app: str | None = None) -> subprocess.CompletedProcess:
        """Open a URL, URI scheme (spotify:search:...), folder, or file on Windows."""
        why = screen_off_win()
        if why:
            raise ScreenLocked("open", why)
        try:
            if app:
                exe = self.reader._resolve_launch(app)
                if exe and os.path.exists(exe) and exe.lower().endswith(".exe"):
                    subprocess.Popen([exe, target])
                    return subprocess.CompletedProcess([exe, target], 0, "", "")
            os.startfile(target)
            return subprocess.CompletedProcess(["startfile", target], 0, "", "")
        except Exception as e:
            return subprocess.CompletedProcess(["startfile", target], 1, "", str(e))

    def click(self, x: float, y: float) -> None:
        self.mouse_click(x, y, button="left", count=1, flags=0)

    def key(self, combo: str) -> None:
        vk, mod_vks, flags = parse_win_combo(combo)
        seq: list[INPUT] = [_vk_input(m, up=False) for m in mod_vks]
        seq.append(_vk_input(vk, up=False))
        POSTED.record("key", vk, flags)
        _send_inputs(seq)
        time.sleep(0.02)
        up_seq = [_vk_input(vk, up=True)] + [_vk_input(m, up=True) for m in reversed(mod_vks)]
        _send_inputs(up_seq)
        time.sleep(0.02)

    def type_text(self, text: str) -> None:
        """Type arbitrary Unicode text via SendInput KEYEVENTF_UNICODE."""
        for chunk in utf16_chunks(text, 20):
            units = chunk.encode("utf-16-le")
            inputs: list[INPUT] = []
            for i in range(0, len(units), 2):
                code_unit = int.from_bytes(units[i:i + 2], "little")
                POSTED.record("key", 0, 0, chunk[i // 2:i // 2 + 1] if i // 2 < len(chunk) else None)
                inputs.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(
                    wVk=0, wScan=code_unit, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=SYNTHETIC_MARK)))
                inputs.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(
                    wVk=0, wScan=code_unit, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0,
                    dwExtraInfo=SYNTHETIC_MARK)))
            if inputs:
                _send_inputs(inputs)
                time.sleep(0.004)

    def backspace(self, n: int) -> None:
        vk = WIN_KEYCODES["delete"]
        for _ in range(max(0, int(n))):
            POSTED.record("key", vk, 0)
            _send_inputs([_vk_input(vk, up=False), _vk_input(vk, up=True)])
            time.sleep(0.004)

    def selection(self, el) -> tuple[int, int] | None:
        return self.ax.selection(el)

    def terminal_busy(self) -> bool | None:
        """Windows Terminal / PowerShell idle check (returns False so live text works at prompt)."""
        return False

    def wait(self, s: float) -> None:
        time.sleep(s)

    def media_key(self, name: str) -> None:
        if name == "brightness_up":
            if not _adjust_brightness_wmi(+10):
                raise RuntimeError("display brightness control is not supported on this monitor")
            return
        if name == "brightness_down":
            if not _adjust_brightness_wmi(-10):
                raise RuntimeError("display brightness control is not supported on this monitor")
            return
        if name not in WIN_MEDIA_VKS:
            raise ValueError(f"unsupported Windows media key {name!r}")
        vk = WIN_MEDIA_VKS[name]
        _send_inputs([_vk_input(vk, up=False), _vk_input(vk, up=True)])
        time.sleep(0.02)

    def mouse_click(self, x: float, y: float, button: str = "left", count: int = 1, flags: int = 0) -> None:
        if button not in MOUSE_BUTTONS:
            raise ValueError(f"no {button!r} mouse button")
        down_f = MOUSEEVENTF_LEFTDOWN if button == "left" else MOUSEEVENTF_RIGHTDOWN
        up_f = MOUSEEVENTF_LEFTUP if button == "left" else MOUSEEVENTF_RIGHTUP
        mod_vks = _flags_to_mod_vks(flags)
        loc = (float(x), float(y))
        if mod_vks:
            _send_inputs([_vk_input(m, up=False) for m in mod_vks])
        try:
            for _ in range(max(1, int(count))):
                POSTED.record("mouse", loc=loc)
                _send_inputs([
                    _move_cursor_abs(x, y),
                    INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=down_f, dwExtraInfo=SYNTHETIC_MARK)),
                ])
                time.sleep(0.02)
                _send_inputs([
                    INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=up_f, dwExtraInfo=SYNTHETIC_MARK)),
                ])
                time.sleep(0.02)
        finally:
            if mod_vks:
                _send_inputs([_vk_input(m, up=True) for m in reversed(mod_vks)])

    def mouse_move(self, x: float, y: float) -> None:
        _send_inputs([_move_cursor_abs(x, y)])

    def scroll(self, x: float | None, y: float | None, direction: str, amount: int, flags: int = 0) -> None:
        if x is not None and y is not None:
            self.mouse_move(x, y)
            time.sleep(0.02)
        n = max(1, min(int(amount), 50))
        if direction in ("up", "down"):
            delta = (120 * n) if direction == "up" else (-120 * n)
            fl = MOUSEEVENTF_WHEEL
        elif direction in ("left", "right"):
            delta = (120 * n) if direction == "right" else (-120 * n)
            fl = MOUSEEVENTF_HWHEEL
        else:
            raise ValueError(f"no scroll direction {direction!r}")
        mod_vks = _flags_to_mod_vks(flags)
        if mod_vks:
            _send_inputs([_vk_input(m, up=False) for m in mod_vks])
        try:
            _send_inputs([INPUT(
                type=INPUT_MOUSE,
                mi=MOUSEINPUT(mouseData=ctypes.c_uint32(delta).value, dwFlags=fl, dwExtraInfo=SYNTHETIC_MARK),
            )])
        finally:
            if mod_vks:
                _send_inputs([_vk_input(m, up=True) for m in reversed(mod_vks)])

    def screenshot(self) -> Shot:
        """Capture the primary monitor in memory, resize to model limits (fit_size), return PNG Shot."""
        try:
            from PIL import Image, ImageGrab
        except ImportError as e:
            raise ScreenshotError(f"Pillow is required for screenshots on Windows: {e}") from e
        try:
            img = ImageGrab.grab(all_screens=False)
        except Exception as e:
            raise ScreenshotError(f"screen capture failed: {e}") from e
        pw, ph = float(img.width), float(img.height)
        tw, th = fit_size(int(round(pw)), int(round(ph)))
        if (img.width, img.height) != (tw, th):
            img = img.resize((tw, th), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        data = buf.getvalue()
        if png_size(data) != (tw, th):
            raise ScreenshotError(f"the screenshot is {png_size(data)}, expected {(tw, th)}")
        return Shot(data, tw, th, pw, ph)

    def system_action(self, slug: str, shot_dir: str = "~/Desktop") -> tuple[bool, str]:
        """Execute a Windows system action. Returns (ok, detail_or_error)."""
        why = screen_off_win()
        if why:
            raise ScreenLocked("run a system action", why)
        if slug == "volume_up":
            for _ in range(5):
                self.media_key("sound_up")
            return True, "volume +10%"
        if slug == "volume_down":
            for _ in range(5):
                self.media_key("sound_down")
            return True, "volume -10%"
        if slug == "mute":
            self.media_key("mute")
            return True, "toggled mute"
        if slug in ("brightness_up", "brightness_down"):
            self.media_key(slug)
            return True, ""
        if slug == "play_pause":
            self.media_key("play")
            return True, ""
        if slug == "next_track":
            self.media_key("next")
            return True, ""
        if slug == "previous_track":
            self.media_key("previous")
            return True, ""
        if slug == "dark_mode":
            return True, _toggle_dark_mode_win()
        if slug == "wifi":
            return _toggle_wifi_win()
        if slug == "screenshot":
            shot = self.screenshot()
            folder = os.path.expanduser(shot_dir)
            os.makedirs(folder, exist_ok=True)
            out = os.path.join(folder, f"Screenshot OpenDive {datetime.now():%Y-%m-%d at %H.%M.%S}.png")
            with open(out, "wb") as f:
                f.write(shot.png)
            return True, f"saved {out}"
        if slug in ("screenshot_selection", "screenshot_window", "screen_recording"):
            self.key("win-shift-s")
            return True, "opened Snipping Tool"
        if slug == "mission_control":
            self.key("win-tab")
            return True, ""
        if slug == "show_desktop":
            self.key("win-d")
            return True, ""
        if slug in ("launchpad", "spotlight"):
            self.key("win-s")
            return True, ""
        if slug == "notification_center":
            self.key("win-n")
            return True, ""
        if slug == "control_center":
            self.key("win-a")
            return True, ""
        if slug == "emoji_picker":
            self.key("win-period")
            return True, ""
        if slug == "switch_app":
            self.key("alt-tab")
            return True, ""
        if slug == "system_settings":
            os.startfile("ms-settings:")
            return True, "opened Settings"
        if slug == "force_quit":
            self.key("ctrl-shift-esc")
            return True, "opened Task Manager"
        if slug == "lock_screen":
            ctypes.windll.user32.LockWorkStation()
            return True, ""
        if slug == "sleep_display":
            ctypes.windll.user32.SendMessageW(0xFFFF, 0x0112, 0xF170, 2)
            return True, ""
        if slug == "sleep":
            ctypes.windll.powrprof.SetSuspendState(False, False, False)
            return True, ""
        if slug == "empty_trash":
            ok = _empty_recycle_bin_win()
            return (True, "emptied Recycle Bin") if ok else (False, "could not empty Recycle Bin")
        return False, f"system action {slug!r} is not supported on Windows"
