"""Windows UI Automation (UIA) accessibility reading layer.

Mirrors fastcu.mac.ax (AXBackend + MacReader) and produces the exact same neutral AX roles
and attribute names so fastcu.mac.walk, fastcu.mac.convert, and Kinglet work without changes.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import subprocess
import sys
import threading
import time
from collections import Counter

from ..mac import tree as T
from ..mac.ax import ActivationError, app_matches
from ..mac.walk import Limits, walk_menu, walk_window
from .apps import friendly_exe_name, scan_apps_win

# UIA ControlTypeId -> macOS AXRole (matching fastcu/mac/convert.py ROLE_NAMES and walk.py)
UIA_CONTROL_ROLES: dict[int, str] = {
    50000: "AXButton",               # Button
    50001: "AXGroup",                # Calendar
    50002: "AXCheckBox",             # CheckBox
    50003: "AXComboBox",             # ComboBox
    50004: "AXTextField",            # Edit
    50005: "AXLink",                 # Hyperlink
    50006: "AXImage",                # Image
    50007: "AXRow",                  # ListItem
    50008: "AXList",                 # List
    50009: "AXMenu",                 # Menu
    50010: "AXMenuBar",              # MenuBar
    50011: "AXMenuItem",             # MenuItem
    50012: "AXProgressIndicator",    # ProgressBar
    50013: "AXRadioButton",          # RadioButton
    50014: "AXScrollBar",            # ScrollBar
    50015: "AXSlider",               # Slider
    50016: "AXIncrementor",          # Spinner
    50017: "AXGroup",                # StatusBar
    50018: "AXTabGroup",             # Tab
    50019: "AXTab",                  # TabItem
    50020: "AXStaticText",           # Text
    50021: "AXToolbar",              # ToolBar
    50022: "AXGroup",                # ToolTip
    50023: "AXOutline",              # Tree
    50024: "AXRow",                  # TreeItem
    50025: "AXGroup",                # Custom
    50026: "AXGroup",                # Group
    50027: "AXButton",               # Thumb
    50028: "AXTable",                # DataGrid
    50029: "AXRow",                  # DataItem
    50030: "AXWebArea",              # Document (Chromium/Edge/Electron/Word/Notepad)
    50031: "AXMenuButton",           # SplitButton
    50032: "AXWindow",               # Window
    50033: "AXGroup",                # Pane
    50034: "AXGroup",                # Header
    50035: "AXButton",               # HeaderItem
    50036: "AXTable",                # Table
    50037: "AXGroup",                # TitleBar
    50038: "AXGroup",                # Separator
    50039: "AXGroup",                # SemanticZoom
    50040: "AXToolbar",              # AppBar
}

# UIA Pattern IDs
UIA_INVOKE_PATTERN = 10000
UIA_SELECTION_PATTERN = 10001
UIA_VALUE_PATTERN = 10002
UIA_RANGE_VALUE_PATTERN = 10003
UIA_EXPAND_COLLAPSE_PATTERN = 10005
UIA_SELECTION_ITEM_PATTERN = 10010
UIA_TEXT_PATTERN = 10014
UIA_TOGGLE_PATTERN = 10015
UIA_LEGACY_IACCESSIBLE_PATTERN = 10018

# UIA Property IDs
UIA_CONTROL_TYPE_PROP = 30003
UIA_IS_PASSWORD_PROP = 30019
UIA_PROCESS_ID_PROP = 30002
UIA_NATIVE_WINDOW_HANDLE_PROP = 30020

# Win32 constants
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000
SW_RESTORE = 9
SW_SHOW = 5
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
GA_ROOT = 2
GW_OWNER = 4

_DPI_DONE = False


class WinUnavailable(RuntimeError):
    """Not on Windows, or comtypes / UIAutomation is unavailable."""


def set_dpi_aware() -> None:
    """Make screen coordinates physical pixels matching UIA and SendInput across DPI scales."""
    global _DPI_DONE
    if _DPI_DONE or sys.platform != "win32":
        return
    _DPI_DONE = True
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def _process_path(pid: int) -> str:
    if sys.platform != "win32" or not pid:
        return ""
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
    finally:
        k32.CloseHandle(h)
    return ""


def _file_description(exe_path: str) -> str:
    """Read FileDescription from a Windows executable's version info resource ("" if unavailable)."""
    if sys.platform != "win32" or not exe_path or not os.path.exists(exe_path):
        return ""
    try:
        ver = ctypes.windll.version
        dummy = wintypes.DWORD(0)
        size = ver.GetFileVersionInfoSizeW(exe_path, ctypes.byref(dummy))
        if not size:
            return ""
        data = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(exe_path, 0, size, data):
            return ""
        ptr = ctypes.c_void_p()
        length = wintypes.UINT(0)
        if not ver.VerQueryValueW(data, r"\VarFileInfo\Translation", ctypes.byref(ptr), ctypes.byref(length)):
            return ""
        if length.value < 4:
            return ""
        lang, cp = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_uint16 * 2)).contents
        sub = f"\\StringFileInfo\\{lang:04x}{cp:04x}\\FileDescription"
        if ver.VerQueryValueW(data, sub, ctypes.byref(ptr), ctypes.byref(length)) and length.value:
            return ctypes.wstring_at(ptr.value).strip()
    except Exception:
        pass
    return ""


_DESC_CACHE: dict[str, str] = {}


def _cached_description(exe_path: str) -> str:
    if not exe_path:
        return ""
    if exe_path not in _DESC_CACHE:
        _DESC_CACHE[exe_path] = _file_description(exe_path)
    return _DESC_CACHE[exe_path]


def _window_title(hwnd: int) -> str:
    u32 = ctypes.windll.user32
    n = u32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    u32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _is_regular_window(hwnd: int) -> bool:
    """Is this HWND an ordinary top-level app window (visible, non-tool, titled)?"""
    u32 = ctypes.windll.user32
    if not u32.IsWindowVisible(hwnd):
        return False
    ex = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    if ex & WS_EX_TOOLWINDOW:
        return False
    if u32.GetWindow(hwnd, GW_OWNER) and not (ex & WS_EX_APPWINDOW):
        return False
    title = _window_title(hwnd)
    if not title.strip():
        return False
    # Filter cloaked UWP background windows (DWMWA_CLOAKED = 14)
    try:
        cloaked = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if cloaked.value:
            return False
    except Exception:
        pass
    return True


def _resolve_uwp_child_pid(hwnd: int, pid: int, path: str) -> tuple[int, str]:
    """For ApplicationFrameHost.exe (UWP apps like Settings, Calculator, Photos), find the hosted app's PID."""
    if os.path.basename(path).casefold() != "applicationframehost.exe":
        return pid, path
    found: list[tuple[int, str]] = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(child, _):
        cpid = _window_pid(child)
        if cpid and cpid != pid:
            cpath = _process_path(cpid)
            if cpath and os.path.basename(cpath).casefold() != "applicationframehost.exe":
                found.append((cpid, cpath))
                return False
        return True

    ctypes.windll.user32.EnumChildWindows(hwnd, WNDENUMPROC(cb), 0)
    return found[0] if found else (pid, path)


class UIAElement:
    """Wrapper around IUIAutomationElement with stable equality via GetRuntimeId."""

    __slots__ = ("raw", "_rid")

    def __init__(self, raw):
        self.raw = raw
        self._rid = None

    def runtime_id(self):
        if self._rid is None:
            try:
                rid = self.raw.GetRuntimeId()
                self._rid = tuple(rid) if rid else ()
            except Exception:
                self._rid = ()
        return self._rid

    def __eq__(self, other) -> bool:
        if self is other:
            return True
        if not isinstance(other, UIAElement):
            return False
        a, b = self.runtime_id(), other.runtime_id()
        return bool(a and b and a == b)

    def __repr__(self) -> str:
        return f"<UIAElement {self.runtime_id()}>"


class UIAAppElement:
    """Represents a process (matches AXUIElementCreateApplication(pid) on macOS)."""

    __slots__ = ("pid", "hwnd")

    def __init__(self, pid: int, hwnd: int | None = None):
        self.pid = int(pid)
        self.hwnd = hwnd

    def __eq__(self, other) -> bool:
        return isinstance(other, UIAAppElement) and self.pid == other.pid


def _load_uia():
    """Initialize COM UIAutomation client for the current thread."""
    if sys.platform != "win32":
        raise WinUnavailable(f"Windows UI Automation requires Windows; this machine is {sys.platform}")
    try:
        import comtypes
        import comtypes.client
    except ImportError as e:
        raise WinUnavailable(f"comtypes is not installed ({e}); run: uv pip install comtypes") from e
    try:
        comtypes.CoInitialize()
    except Exception:
        pass
    try:
        uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
        uia = comtypes.client.CreateObject(
            "{ff48dba4-60ef-4201-aa87-54103eef594e}",  # CUIAutomation
            interface=uia_mod.IUIAutomation,
        )
    except Exception as e:
        raise WinUnavailable(f"could not initialize Windows UI Automation: {e}") from e
    return uia, uia_mod


class UIABackend:
    """Thread-safe, failure-tolerant wrapper over Windows IUIAutomation, presenting macOS AX attributes."""

    def __init__(self, message_timeout: float = 1.0, batch: bool = True):
        set_dpi_aware()
        self.message_timeout = float(message_timeout)
        self.batch = batch
        self.batch_failures = 0
        self.errors: Counter = Counter()
        self.calls = 0
        self.last_error: int | str | None = None
        self._tls = threading.local()
        # Verify UIA initializes cleanly up front
        self._uia()

    def _uia(self):
        pair = getattr(self._tls, "uia", None)
        if pair is None:
            pair = _load_uia()
            self._tls.uia = pair
        return pair

    def trusted(self) -> bool:
        return True

    def prompt_trust(self) -> bool:
        return True

    def app_element(self, pid: int, hwnd: int | None = None) -> UIAAppElement:
        return UIAAppElement(int(pid), hwnd)

    def _note(self, err) -> None:
        self.last_error = err
        self.errors[str(err)] += 1

    def _raw(self, el):
        return el.raw if isinstance(el, UIAElement) else el

    def _hwnd_for_pid(self, pid: int) -> int | None:
        u32 = ctypes.windll.user32
        fg = u32.GetForegroundWindow()
        if fg and _window_pid(fg) == pid:
            return fg
        found: list[int] = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, _):
            if _is_regular_window(hwnd):
                wpid = _window_pid(hwnd)
                if wpid == pid:
                    found.append(hwnd)
                    return False
                wpath = _process_path(wpid)
                rpid, _ = _resolve_uwp_child_pid(hwnd, wpid, wpath)
                if rpid == pid:
                    found.append(hwnd)
                    return False
            return True

        u32.EnumWindows(WNDENUMPROC(cb), 0)
        return found[0] if found else None

    def element_from_hwnd(self, hwnd: int) -> UIAElement | None:
        if not hwnd:
            return None
        uia, _ = self._uia()
        try:
            el = uia.ElementFromHandle(int(hwnd))
            return UIAElement(el) if el else None
        except Exception as e:
            self._note(f"hwnd:{type(e).__name__}")
            return None

    def focused_element(self) -> UIAElement | None:
        uia, _ = self._uia()
        try:
            el = uia.GetFocusedElement()
            return UIAElement(el) if el else None
        except Exception as e:
            self._note(f"focused:{type(e).__name__}")
            return None

    def _children(self, raw) -> list[UIAElement]:
        uia, _ = self._uia()
        try:
            walker = uia.ControlViewWalker
            child = walker.GetFirstChildElement(raw)
            out: list[UIAElement] = []
            while child:
                out.append(UIAElement(child))
                if len(out) >= 400:
                    break
                child = walker.GetNextSiblingElement(child)
            return out
        except Exception as e:
            self._note(f"children:{type(e).__name__}")
            return []

    def _parent(self, raw) -> UIAElement | None:
        uia, _ = self._uia()
        try:
            p = uia.ControlViewWalker.GetParentElement(raw)
            return UIAElement(p) if p else None
        except Exception:
            return None

    def _role_and_subrole(self, raw) -> tuple[str, str]:
        try:
            ct = int(raw.CurrentControlType)
        except Exception:
            return "", ""
        role = UIA_CONTROL_ROLES.get(ct, "AXGroup")
        subrole = ""
        if ct == 50004:  # Edit
            try:
                if raw.CurrentIsPassword:
                    subrole = "AXSecureTextField"
            except Exception:
                pass
            try:
                name = str(raw.CurrentName or "").casefold()
                aid = str(raw.CurrentAutomationId or "").casefold()
                if "search" in name or "search" in aid:
                    subrole = "AXSearchField"
            except Exception:
                pass
            # Multi-line edits (Notepad, text areas) -> AXTextArea
            try:
                if raw.GetCurrentPattern(UIA_TEXT_PATTERN):
                    cls = str(raw.CurrentClassName or "").casefold()
                    if any(k in cls for k in ("richedit", "scintilla", "textarea", "document")):
                        role = "AXTextArea"
            except Exception:
                pass
        elif ct == 50030:  # Document
            # Distinguish editable documents (Notepad, Word, editor) vs web pages (Chrome/Edge/Electron)
            try:
                cls = str(raw.CurrentClassName or "").casefold()
                fw = str(raw.CurrentFrameworkId or "").casefold()
                if "chrome" in fw or "edge" in fw or "gecko" in fw or "internet" in fw or "chrome" in cls:
                    role = "AXWebArea"
                else:
                    # Check if editable text area (e.g. Notepad RichEditD2DPT)
                    is_ro = False
                    try:
                        vp = self._value_pattern(raw)
                        is_ro = bool(vp.CurrentIsReadOnly) if vp else False
                    except Exception:
                        pass
                    if not is_ro and any(k in cls for k in ("edit", "notepad", "word", "text")):
                        role = "AXTextArea"
                    else:
                        role = "AXWebArea"
            except Exception:
                role = "AXWebArea"
        elif ct == 50000:  # Button — detect window chrome buttons
            try:
                aid = str(raw.CurrentAutomationId or "")
                if aid == "Close":
                    subrole = "AXCloseButton"
                elif aid == "Minimize":
                    subrole = "AXMinimizeButton"
                elif aid in ("Maximize", "Maximize-Restore"):
                    subrole = "AXZoomButton"
            except Exception:
                pass
        elif ct == 50011:  # MenuItem inside MenuBar -> AXMenuBarItem
            pass
        return role, subrole

    def _value_pattern(self, raw):
        _, mod = self._uia()
        try:
            pat = raw.GetCurrentPattern(UIA_VALUE_PATTERN)
            return pat.QueryInterface(mod.IUIAutomationValuePattern) if pat else None
        except Exception:
            return None

    def _toggle_pattern(self, raw):
        _, mod = self._uia()
        try:
            pat = raw.GetCurrentPattern(UIA_TOGGLE_PATTERN)
            return pat.QueryInterface(mod.IUIAutomationTogglePattern) if pat else None
        except Exception:
            return None

    def _invoke_pattern(self, raw):
        _, mod = self._uia()
        try:
            pat = raw.GetCurrentPattern(UIA_INVOKE_PATTERN)
            return pat.QueryInterface(mod.IUIAutomationInvokePattern) if pat else None
        except Exception:
            return None

    def _selection_item_pattern(self, raw):
        _, mod = self._uia()
        try:
            pat = raw.GetCurrentPattern(UIA_SELECTION_ITEM_PATTERN)
            return pat.QueryInterface(mod.IUIAutomationSelectionItemPattern) if pat else None
        except Exception:
            return None

    def _expand_collapse_pattern(self, raw):
        _, mod = self._uia()
        try:
            pat = raw.GetCurrentPattern(UIA_EXPAND_COLLAPSE_PATTERN)
            return pat.QueryInterface(mod.IUIAutomationExpandCollapsePattern) if pat else None
        except Exception:
            return None

    def _text_pattern(self, raw):
        _, mod = self._uia()
        try:
            pat = raw.GetCurrentPattern(UIA_TEXT_PATTERN)
            return pat.QueryInterface(mod.IUIAutomationTextPattern) if pat else None
        except Exception:
            return None

    def _frame(self, raw) -> list[float] | None:
        try:
            r = raw.CurrentBoundingRectangle
            w, h = float(r.right - r.left), float(r.bottom - r.top)
            if w > 0 and h > 0:
                return [float(r.left), float(r.top), w, h]
        except Exception:
            pass
        return None

    def _read_value(self, raw):
        vp = self._value_pattern(raw)
        if vp is not None:
            try:
                v = vp.CurrentValue
                if v is not None:
                    return str(v)[:T.MAX_TEXT]
            except Exception:
                pass
        tp = self._toggle_pattern(raw)
        if tp is not None:
            try:
                return int(tp.CurrentToggleState)
            except Exception:
                pass
        return None

    def _find_menubar(self, win_el: UIAElement) -> UIAElement | None:
        uia, _ = self._uia()
        try:
            cond = uia.CreatePropertyCondition(UIA_CONTROL_TYPE_PROP, 50010)  # MenuBar
            # Search top 3 levels (TreeScope_Descendants = 4)
            mb = win_el.raw.FindFirst(4, cond)
            return UIAElement(mb) if mb else None
        except Exception:
            return None

    def _app_attr(self, app: UIAAppElement, name: str):
        if name == "AXRole":
            return "AXApplication"
        if name in ("AXFocusedWindow", "AXMainWindow"):
            hwnd = app.hwnd or self._hwnd_for_pid(app.pid)
            return self.element_from_hwnd(hwnd) if hwnd else None
        if name == "AXWindows":
            hwnd = app.hwnd or self._hwnd_for_pid(app.pid)
            el = self.element_from_hwnd(hwnd) if hwnd else None
            return [el] if el else []
        if name == "AXFocusedUIElement":
            el = self.focused_element()
            if el is not None:
                try:
                    if int(el.raw.CurrentProcessId) == app.pid or True:
                        return el
                except Exception:
                    return el
            return None
        if name == "AXMenuBar":
            win = self._app_attr(app, "AXFocusedWindow")
            return self._find_menubar(win) if win else None
        return None

    def attr_raw(self, el, name: str):
        self.calls += 1
        if el is None:
            return None
        if isinstance(el, UIAAppElement):
            return self._app_attr(el, name)
        raw = self._raw(el)
        try:
            if name == "AXRole":
                return self._role_and_subrole(raw)[0]
            if name == "AXSubrole":
                return self._role_and_subrole(raw)[1] or None
            if name == "AXTitle":
                s = str(raw.CurrentName or "")
                return s[:T.MAX_TEXT] if s else None
            if name == "AXDescription":
                s = str(raw.CurrentHelpText or getattr(raw, "CurrentFullDescription", "") or "")
                return s[:T.MAX_TEXT] if s else None
            if name == "AXHelp":
                s = str(raw.CurrentHelpText or "")
                return s[:T.MAX_TEXT] if s else None
            if name == "AXPlaceholderValue":
                # On UIA, placeholder is often in HelpText or ItemStatus when Value is empty
                return None
            if name == "AXValue":
                return self._read_value(raw)
            if name == "AXEnabled":
                return bool(raw.CurrentIsEnabled)
            if name == "AXFocused":
                return bool(raw.CurrentHasKeyboardFocus)
            if name == "AXFrame":
                return self._frame(raw)
            if name == "AXPosition":
                f = self._frame(raw)
                return [f[0], f[1]] if f else None
            if name == "AXSize":
                f = self._frame(raw)
                return [f[2], f[3]] if f else None
            if name == "AXChildren":
                return self._children(raw)
            if name == "AXParent":
                return self._parent(raw)
            if name == "AXURL":
                # For AXWebArea (Document), ValuePattern often holds the page URL in Chromium/Edge/Firefox!
                v = self._read_value(raw)
                if isinstance(v, str) and ("://" in v or v.startswith("about:")):
                    return v
                return None
            if name == "AXMenuItemCmdChar":
                acc = str(raw.CurrentAcceleratorKey or "")
                return acc.split("+")[-1] if acc else None
        except Exception as e:
            self._note(f"{name}:{type(e).__name__}")
            return None
        return None

    def attr(self, el, name: str):
        return self.attr_raw(el, name)

    def attrs(self, el, names) -> dict:
        if el is None:
            return {}
        if isinstance(el, UIAAppElement):
            return {n: self._app_attr(el, n) for n in names}
        self.calls += 1
        raw = self._raw(el)
        out: dict = {}
        role, subrole = None, None
        frame = None
        for n in names:
            if n in ("AXRole", "AXSubrole"):
                if role is None:
                    role, subrole = self._role_and_subrole(raw)
                out[n] = role if n == "AXRole" else (subrole or None)
            elif n in ("AXFrame", "AXPosition", "AXSize"):
                if frame is None:
                    frame = self._frame(raw) or False
                if frame:
                    if n == "AXFrame":
                        out[n] = frame
                    elif n == "AXPosition":
                        out[n] = [frame[0], frame[1]]
                    else:
                        out[n] = [frame[2], frame[3]]
                else:
                    out[n] = None
            elif n in ("AXVisibleRows", "AXVisibleChildren"):
                out[n] = None
            else:
                out[n] = self.attr_raw(el, n)
        return out

    def action_names(self, el) -> list[str]:
        if el is None or isinstance(el, UIAAppElement):
            return []
        raw = self._raw(el)
        for getter in (self._invoke_pattern, self._toggle_pattern, self._selection_item_pattern,
                       self._expand_collapse_pattern):
            if getter(raw) is not None:
                return ["AXPress"]
        return []

    def perform(self, el, action: str = "AXPress") -> int:
        if el is None or isinstance(el, UIAAppElement):
            return -25202
        raw = self._raw(el)
        try:
            inv = self._invoke_pattern(raw)
            if inv is not None:
                inv.Invoke()
                return 0
            tog = self._toggle_pattern(raw)
            if tog is not None:
                tog.Toggle()
                return 0
            sel = self._selection_item_pattern(raw)
            if sel is not None:
                sel.Select()
                return 0
            exp = self._expand_collapse_pattern(raw)
            if exp is not None:
                exp.Expand()
                return 0
        except Exception as e:
            self._note(f"perform:{type(e).__name__}")
            return -25200
        return -25206

    def set_attr(self, el, name: str, value) -> int | str:
        if el is None:
            return -25202
        if isinstance(el, UIAAppElement):
            # AXManualAccessibility / AXEnhancedUserInterface are macOS-only switches; no-op on Windows UIA
            if name in ("AXManualAccessibility", "AXEnhancedUserInterface"):
                return 0
            return -25205
        raw = self._raw(el)
        try:
            if name == "AXFocused" and value:
                raw.SetFocus()
                return 0
            if name in ("AXValue", "AXSelectedText"):
                vp = self._value_pattern(raw)
                if vp is not None and not vp.CurrentIsReadOnly:
                    if name == "AXSelectedText":
                        cur = str(vp.CurrentValue or "")
                        vp.SetValue(cur + str(value))
                    else:
                        vp.SetValue(str(value))
                    return 0
                return -25205
        except Exception as e:
            self._note(f"set_attr:{type(e).__name__}")
            return f"exception:{type(e).__name__}"
        return -25205

    def selection(self, el) -> tuple[int, int] | None:
        """Caret (location, length) via UIA TextPattern when supported; None otherwise."""
        if el is None or isinstance(el, UIAAppElement):
            return None
        tp = self._text_pattern(self._raw(el))
        if tp is None:
            return None
        try:
            sels = tp.GetSelection()
            if sels and sels.Length > 0:
                rng = sels.GetElement(0)
                doc = tp.DocumentRange
                sel_text = rng.GetText(-1) or ""
                # Distance from start of document to start of selection (UTF-16 units)
                prefix = doc.Clone()
                # TextPatternRangeEndpoint_End=1, TextPatternRangeEndpoint_Start=0
                prefix.MoveEndpointByRange(1, rng, 0)
                pre_text = prefix.GetText(-1) or ""
                loc = len(pre_text.encode("utf-16-le")) // 2
                length = len(sel_text.encode("utf-16-le")) // 2
                return loc, length
        except Exception:
            pass
        return None

    def pid_of(self, el) -> int | None:
        if el is None:
            return None
        if isinstance(el, UIAAppElement):
            return el.pid
        try:
            return int(self._raw(el).CurrentProcessId)
        except Exception:
            return None

    def error_summary(self) -> dict:
        return dict(self.errors)


class WinReader:
    """What fastcu.mac.capture and fastcu.live need from Windows, matching MacReader's interface."""

    keep_handles = False

    def __init__(self, message_timeout: float = 1.0, batch: bool = True):
        self.ax = UIABackend(message_timeout=message_timeout, batch=batch)
        self._last_front: dict | None = None
        self._installed_cache: list[dict] | None = None

    def trusted(self) -> bool:
        return True

    def prompt_trust(self) -> bool:
        return True

    def pump(self, seconds: float = 0.05) -> None:
        if seconds > 0:
            time.sleep(seconds)

    def _record_from_hwnd(self, hwnd: int, via: str = "") -> dict | None:
        if not hwnd:
            return None
        pid = _window_pid(hwnd)
        if not pid:
            return None
        path = _process_path(pid)
        rpid, rpath = _resolve_uwp_child_pid(hwnd, pid, path)
        exe = os.path.basename(rpath) if rpath else ""
        desc = _cached_description(rpath) if rpath else ""
        name = friendly_exe_name(exe, desc) or _window_title(hwnd) or f"pid-{rpid}"
        bid = os.path.splitext(exe)[0].casefold() if exe else name.casefold()
        rec = {
            "name": name,
            "bundle_id": bid,
            "pid": rpid,
            "regular": True,
            "path": rpath,
            "hwnd": int(hwnd),
        }
        if via:
            rec["via"] = via
        return rec

    def running_apps(self) -> list[dict]:
        """Visible top-level application windows (one entry per PID, first/topmost wins)."""
        u32 = ctypes.windll.user32
        out: list[dict] = []
        seen_pids: set[int] = set()
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, _):
            if _is_regular_window(hwnd):
                rec = self._record_from_hwnd(hwnd)
                if rec and rec["pid"] and rec["pid"] != os.getpid() and rec["pid"] not in seen_pids:
                    seen_pids.add(rec["pid"])
                    out.append(rec)
            return True

        u32.EnumWindows(WNDENUMPROC(cb), 0)
        return out

    def app_by_pid(self, pid: int) -> dict | None:
        for r in self.running_apps():
            if r["pid"] == int(pid):
                return r
        path = _process_path(int(pid))
        if not path:
            return None
        exe = os.path.basename(path)
        name = friendly_exe_name(exe, _cached_description(path))
        return {
            "name": name,
            "bundle_id": os.path.splitext(exe)[0].casefold(),
            "pid": int(pid),
            "regular": True,
            "path": path,
        }

    def front(self) -> dict | None:
        """The foreground app: {"name", "bundle_id", "pid", "path", "hwnd", "via"}."""
        u32 = ctypes.windll.user32
        hwnd = u32.GetForegroundWindow()
        if hwnd:
            pid = _window_pid(hwnd)
            if pid and pid != os.getpid():
                rec = self._record_from_hwnd(hwnd, via="foreground")
                if rec:
                    self._last_front = rec
                    return rec
        # Our own HUD has focus (or no foreground window): return the previous user app or topmost window
        if self._last_front and u32.IsWindow(self._last_front.get("hwnd", 0)):
            return dict(self._last_front, via="last_front")
        apps = self.running_apps()
        if apps:
            rec = dict(apps[0], via="zorder")
            self._last_front = rec
            return rec
        return None

    def _focus_hwnd(self, hwnd: int) -> bool:
        """Bring `hwnd` to the foreground reliably on Windows."""
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        if not hwnd or not u32.IsWindow(hwnd):
            return False
        if u32.IsIconic(hwnd):
            u32.ShowWindow(hwnd, SW_RESTORE)
        else:
            u32.ShowWindow(hwnd, SW_SHOW)
        fg = u32.GetForegroundWindow()
        fg_tid = u32.GetWindowThreadProcessId(fg, None) if fg else 0
        my_tid = k32.GetCurrentThreadId()
        target_tid = u32.GetWindowThreadProcessId(hwnd, None)
        attached_fg = False
        attached_tgt = False
        try:
            if fg_tid and fg_tid != my_tid:
                attached_fg = bool(u32.AttachThreadInput(my_tid, fg_tid, True))
            if target_tid and target_tid != my_tid:
                attached_tgt = bool(u32.AttachThreadInput(my_tid, target_tid, True))
            u32.BringWindowToTop(hwnd)
            u32.SetForegroundWindow(hwnd)
            u32.SetActiveWindow(hwnd)
        finally:
            if attached_tgt:
                u32.AttachThreadInput(my_tid, target_tid, False)
            if attached_fg:
                u32.AttachThreadInput(my_tid, fg_tid, False)
        return u32.GetForegroundWindow() == hwnd

    def _launch_target(self, target: str) -> None:
        """Launch a Windows executable, .lnk shortcut, ms-settings: URI, or shell:AppsFolder path."""
        t = target.strip()
        if t.lower().startswith("shell:"):
            subprocess.Popen(["explorer.exe", t])
        elif ":" in t and not (len(t) > 2 and t[1] == ":"):
            # URI scheme (ms-settings:, ms-screenclip:, spotify:)
            os.startfile(t)
        elif os.path.exists(t):
            os.startfile(t)
        else:
            # Try os.startfile first (resolves App Paths & PATH), fallback to explorer/start
            try:
                os.startfile(t)
            except OSError:
                subprocess.Popen(t, shell=True)

    def _resolve_launch(self, name: str) -> str:
        if os.path.exists(name) or name.lower().startswith(("shell:", "ms-")):
            return name
        if self._installed_cache is None:
            self._installed_cache = scan_apps_win()
        low = name.strip().casefold()
        for a in self._installed_cache:
            if a["name"].casefold() == low or a.get("bundle_id", "").casefold() == low:
                return a["path"]
        return name

    def activate(self, name: str, launch: bool = True, timeout: float = 15.0, settle: float = 0.5) -> dict:
        """Bring a Windows app to the front (launching it if not running); waits until it is frontmost."""
        if self._installed_cache is None:
            self._installed_cache = scan_apps_win()
        # Match by display name too when caller passed a launch path (e.g. shell:AppsFolder\... or .lnk)
        match_names = [name]
        for a in self._installed_cache:
            if a["path"].casefold() == name.strip().casefold() and a["name"] not in match_names:
                match_names.append(a["name"])
                if a.get("bundle_id"):
                    match_names.append(a["bundle_id"])

        def _matches(rec) -> bool:
            return any(app_matches(rec, m) for m in match_names)

        running = [r for r in self.running_apps() if _matches(r)]
        if running:
            hwnd = running[0].get("hwnd")
            if hwnd and self._focus_hwnd(hwnd):
                if settle > 0:
                    self.pump(settle)
                return self.front() or running[0]
        elif not launch:
            raise ActivationError(f"{name} is not running (and --no-launch was given)")

        target = self._resolve_launch(name)
        try:
            self._launch_target(target)
        except Exception as e:
            raise ActivationError(f"could not launch {name!r}: {e}") from e

        deadline = time.monotonic() + timeout
        nudged = False
        while time.monotonic() < deadline:
            f = self.front()
            if _matches(f) or (f and running and f.get("pid") == running[0].get("pid")):
                if settle > 0:
                    self.pump(settle)
                return self.front() or f
            if not nudged and time.monotonic() > deadline - timeout * 0.7:
                for rec in self.running_apps():
                    if _matches(rec) and rec.get("hwnd"):
                        self._focus_hwnd(rec["hwnd"])
                        nudged = True
                        break
            self.pump(0.15)
        raise ActivationError(f"{name} did not come to the front within {timeout:.0f} s")

    def menu_tree(self, pid: int, limits: Limits | None = None):
        app = self.ax.app_element(pid)
        bar = self.ax.attr_raw(app, "AXMenuBar")
        if bar is None:
            return None, {"nodes": 0, "ms": 0.0}
        return walk_menu(self.ax, bar, limits, keep_handles=self.keep_handles)

    def window(self, pid: int, limits: Limits | None = None):
        app = self.ax.app_element(pid)
        info: dict = {"title": "", "tree": None, "focused": None}
        fel = self.ax.attr_raw(app, "AXFocusedUIElement")
        if fel is not None:
            raw = self.ax.attrs(fel, [a for a, _ in T.ELEMENT_ATTRS])
            node = {}
            for attr, key in T.ELEMENT_ATTRS:
                v = T.scalar(raw.get(attr))
                if v is not None and v != "":
                    node[key] = v
            info["focused"] = node or None
        win = self.ax.attr_raw(app, "AXFocusedWindow")
        if win is None:
            return info, {"nodes": 0, "error": "no focused window", "ms": 0.0}
        info["title"] = T.clean(self.ax.attr(win, "AXTitle") or "")
        info["tree"], stats = walk_window(self.ax, win, limits, keep_handles=self.keep_handles)
        return info, stats

    def get_app_flag(self, pid: int, name: str):
        return None

    def set_app_flag(self, pid: int, name: str, value: bool):
        return 0
