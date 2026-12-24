"""Win32 window manager (ctypes) for spatial muscle-memory docking and PID-isolated lookup."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import pathlib
import subprocess
import time
from typing import Literal

import psutil

user32 = ctypes.WinDLL("user32", use_last_error=True)

SW_SHOW = 5
SW_MINIMIZE = 6
SW_RESTORE = 9
HWND_TOP = 0
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_SHOWWINDOW = 0x0040
SWP_NOACTIVATE = 0x0010

_WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.EnumWindows.argtypes = [_WNDENUMPROC, wt.LPARAM]
user32.EnumWindows.restype = wt.BOOL
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsIconic.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.MoveWindow.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.BOOL]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]


def _norm(p: str) -> str:
    return str(pathlib.Path(p)).lower().rstrip("\\/")


def find_browser_pids_by_profile(profile_dir: str) -> list[int]:
    """Find main Chromium/Edge process PIDs launched with the exact --user-data-dir."""
    target = _norm(profile_dir)
    main_pids: list[int] = []
    all_pids: list[int] = []
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            name = (proc.info["name"] or "").lower()
            if name not in ("msedge.exe", "chrome.exe"):
                continue
            argv = proc.info["cmdline"] or []
            matched_profile = False
            is_helper = False
            for idx, arg in enumerate(argv):
                low = arg.lower()
                if low.startswith("--type="):
                    is_helper = True
                elif low.startswith("--user-data-dir="):
                    val = arg.split("=", 1)[1].strip('"').strip("'")
                    if _norm(val) == target:
                        matched_profile = True
                elif low == "--user-data-dir" and idx + 1 < len(argv):
                    val = argv[idx + 1].strip('"').strip("'")
                    if _norm(val) == target:
                        matched_profile = True
            if matched_profile:
                all_pids.append(proc.info["pid"])
                if not is_helper:
                    main_pids.append(proc.info["pid"])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return main_pids or all_pids


def _collect_pids_tree(root_pids: list[int]) -> set[int]:
    pids: set[int] = set(root_pids)
    for pid in root_pids:
        try:
            for ch in psutil.Process(pid).children(recursive=True):
                pids.add(ch.pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return pids


def find_hwnd_for_pids(pids: list[int]) -> int | None:
    """Find the primary visible (or minimized) top-level window handle belonging to pids."""
    if not pids:
        return None
    wanted = _collect_pids_tree(pids)
    candidates: list[tuple[int, int, int]] = []  # (priority, area, hwnd)

    def cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            return True
        dw = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(dw))
        if dw.value not in wanted:
            return True
        tlen = user32.GetWindowTextLengthW(hwnd)
        if tlen <= 0:
            return True
        rect = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
        prio = 2 if user32.IsWindowVisible(hwnd) else 1
        candidates.append((prio, area, int(hwnd)))
        return True

    user32.EnumWindows(_WNDENUMPROC(cb), 0)
    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][2]


def launch_sandbox_app(
    browser_bin: str,
    profile_dir: str,
    entry_url: str,
    rect: tuple[int, int, int, int],
    cdp_port: int | None = None,
) -> int:
    """Launch isolated Chromium/Edge --app window with its own --user-data-dir."""
    pathlib.Path(profile_dir).mkdir(parents=True, exist_ok=True)
    x, y, w, h = rect
    args = [
        browser_bin,
        f"--app={entry_url}",
        f"--user-data-dir={profile_dir}",
        f"--window-position={x},{y}",
        f"--window-size={w},{h}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
    ]
    if cdp_port:
        args.append(f"--remote-debugging-port={int(cdp_port)}")
        args.append("--remote-debugging-address=127.0.0.1")
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return proc.pid


def dock_hwnd(
    hwnd: int,
    state: Literal["show", "minimize", "reset_pos"],
    rect: tuple[int, int, int, int],
    always_on_top: bool = False,
    focus: bool = False,
) -> bool:
    """Position, show, or minimize a window handle cleanly."""
    if not hwnd:
        return False
    if state == "minimize":
        user32.ShowWindow(hwnd, SW_MINIMIZE)
        return True
    x, y, w, h = rect
    z = wt.HWND(HWND_TOPMOST if always_on_top else HWND_NOTOPMOST)
    flags = SWP_SHOWWINDOW | (0 if focus else SWP_NOACTIVATE)
    for _ in range(2):
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.MoveWindow(hwnd, x, y, w, h, True)
        user32.SetWindowPos(hwnd, z, x, y, w, h, flags)
        time.sleep(0.08)
    if focus:
        try:
            user32.SetForegroundWindow(hwnd)
        except Exception:
            pass
    return True


def wait_for_hwnd(profile_dir: str, timeout_s: float = 12.0) -> tuple[int | None, int | None]:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        pids = find_browser_pids_by_profile(profile_dir)
        hwnd = find_hwnd_for_pids(pids)
        if pids and hwnd:
            return pids[0], hwnd
        time.sleep(0.25)
    pids = find_browser_pids_by_profile(profile_dir)
    return (pids[0] if pids else None), None
