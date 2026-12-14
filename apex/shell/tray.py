"""APEX tray app — pystray icon + global hotkey + Spotlight-style popup.

Threading model
---------------
The tray icon MUST run on the main thread on Windows (Tk and pystray both
require it). Everything else runs in daemon threads:

  * uvicorn / FastAPI server     — background thread
  * shell runtime's worker loop  — already daemon-started by ShellRuntime
  * keyboard hotkey listener     — keyboard module spawns its own thread

The Spotlight popup is Tk-based and is created on-demand from the hotkey
callback; it must also run on the main thread, so we marshal it via the
tray icon's event mechanism (a thread-safe ``invoke`` via a flag the main
loop polls — pystray's icon doesn't expose an event-loop pump, so we use
a small dedicated thread that calls ``tk.Tk()`` in its own context).
"""
from __future__ import annotations

import sys
import threading
import time
import webbrowser
from typing import Callable, Optional

from apex.shell.runtime import (
    JOB_KIND_GOAL,
    JOB_KIND_TC,
    STATUS_IDLE,
    STATUS_RUNNING,
    ShellRuntime,
    get_runtime,
)
from apex.utils.logger import get_logger


WEB_URL = "http://localhost:7777"
HOTKEY = "ctrl+shift+a"   # the ``keyboard`` package can't bind the Win key on most boxes;
                          # Ctrl+Shift+A is a safe global combination.
VOICE_HOTKEY = "ctrl+shift+v"   # push-to-talk voice command


def run_tray(*, web_url: str = WEB_URL, open_browser: bool = True) -> None:
    """Start the tray icon + hotkey + popup. Blocks until the user clicks Quit."""
    log = get_logger("SHELL-TRAY")
    runtime = get_runtime()

    try:
        import pystray
        from pystray import Menu, MenuItem
        from PIL import Image, ImageDraw
    except ImportError as exc:
        print(f"[apex shell] tray dependencies missing: {exc}\n"
              "Install with:  pip install pystray pillow", file=sys.stderr)
        return

    icon_image = _build_icon_image(Image, ImageDraw)
    icon: "pystray.Icon"  # forward-typed below

    # ── Hotkey listener (best-effort — fails gracefully on permission errors)
    _start_hotkey_listener(runtime=runtime, log=log)

    # ── Tray menu callbacks ────────────────────────────────────────────
    def on_open_dashboard(_icon=None, _item=None) -> None:
        webbrowser.open(web_url)

    def on_quick_goal(_icon=None, _item=None) -> None:
        _show_spotlight_popup(runtime=runtime, kind=JOB_KIND_GOAL, log=log)

    def on_quick_tc(_icon=None, _item=None) -> None:
        _show_spotlight_popup(runtime=runtime, kind=JOB_KIND_TC, log=log)

    def on_open_latest_script(_icon=None, _item=None) -> None:
        """Deliver + IntelliJ-open the most recently generated Java file."""
        # Don't block the tray loop — do the work in a thread.
        threading.Thread(target=_deliver_latest, args=(log,), daemon=True).start()

    def on_voice_command(_icon=None, _item=None) -> None:
        """Push-to-talk voice command. Captures one utterance and dispatches."""
        threading.Thread(target=_voice_push_to_talk, args=(log,), daemon=True).start()

    def on_toggle_wake_loop(_icon=None, _item=None) -> None:
        """Toggle always-on 'Hey APEX' wake-word listening."""
        threading.Thread(target=_voice_toggle_wake, args=(log,), daemon=True).start()

    def on_status(_icon=None, _item=None) -> None:
        # Status is shown live via the menu title rebuild; clicking does nothing
        # destructive — open the dashboard for full detail.
        webbrowser.open(web_url)

    def on_quit(_icon=None, _item=None) -> None:
        log.info("Quit requested from tray")
        runtime.stop()
        try:
            icon.stop()
        finally:
            # Hard exit to bring uvicorn down with us. _exit(0) bypasses
            # finalisers that might block on the orchestrator.
            import os
            time.sleep(0.2)
            os._exit(0)

    # Build a menu that reflects current status. pystray supports lazy menu
    # items — pass a callable for the title so each open re-evaluates it.
    # pystray invokes the callable with the MenuItem as a positional arg,
    # so we accept and ignore it.
    def status_title(_item=None) -> str:
        st = runtime.get_status()
        s = st.get("status") or "?"
        cur = st.get("current_job")
        if cur and s == STATUS_RUNNING:
            return f"● Running: {cur.get('kind','?')}={_trim(cur.get('value',''), 36)}"
        return f"● {s.title()}"

    def wake_title(_item=None) -> str:
        try:
            from apex.voice.voice_shell import get_voice_shell
            on = get_voice_shell().wake_loop_active
        except Exception:
            on = False
        return ("Listen for 'Hey APEX'  [ON]" if on else "Listen for 'Hey APEX'  [OFF]")

    menu = Menu(
        MenuItem(status_title, on_status, default=True),
        Menu.SEPARATOR,
        MenuItem("Run test case…", on_quick_tc),
        MenuItem("Run goal…", on_quick_goal),
        MenuItem(f"Voice command  ({VOICE_HOTKEY.upper()})", on_voice_command),
        MenuItem(wake_title, on_toggle_wake_loop),
        Menu.SEPARATOR,
        MenuItem("Open last generated script in IntelliJ", on_open_latest_script),
        MenuItem("Open dashboard", on_open_dashboard),
        Menu.SEPARATOR,
        MenuItem("Quit APEX", on_quit),
    )

    icon = pystray.Icon("apex", icon=icon_image, title="APEX — Agentic Shell", menu=menu)

    if open_browser:
        # Open the dashboard once on launch so the user has somewhere to look.
        threading.Timer(1.5, lambda: webbrowser.open(web_url)).start()

    log.info("Tray ready. Hotkey: %s — opens Spotlight goal popup.", HOTKEY.upper())
    icon.run()


# ────────────────────────────────────────────────────────────────────────
# Hotkey
# ────────────────────────────────────────────────────────────────────────
def _start_hotkey_listener(*, runtime: ShellRuntime, log) -> None:
    """Register the global hotkey. Failure is non-fatal — the tray still works."""
    try:
        import keyboard  # type: ignore[import-not-found]
    except ImportError:
        log.warning("hotkey disabled — `keyboard` package not installed")
        return

    def on_hotkey() -> None:
        # The keyboard library calls back on its own thread. Tk must run on
        # the main thread of its own interpreter — we spin a fresh thread
        # per popup so we don't block this callback.
        threading.Thread(
            target=_show_spotlight_popup,
            kwargs={"runtime": runtime, "kind": JOB_KIND_GOAL, "log": log},
            daemon=True,
        ).start()

    def on_voice_hotkey() -> None:
        threading.Thread(target=_voice_push_to_talk, args=(log,), daemon=True).start()

    try:
        keyboard.add_hotkey(HOTKEY, on_hotkey, suppress=False)
        log.info("Global hotkey registered: %s", HOTKEY.upper())
    except Exception as exc:
        # Most common cause: not running elevated on Windows. Don't kill
        # the tray — the dashboard + menu still work without the hotkey.
        log.warning("Could not register hotkey %s: %s (tray still works)", HOTKEY, exc)

    try:
        keyboard.add_hotkey(VOICE_HOTKEY, on_voice_hotkey, suppress=False)
        log.info("Voice hotkey registered: %s", VOICE_HOTKEY.upper())
    except Exception as exc:
        log.warning("Could not register voice hotkey %s: %s", VOICE_HOTKEY, exc)


# ────────────────────────────────────────────────────────────────────────
# Spotlight popup (Tk)
# ────────────────────────────────────────────────────────────────────────
def _show_spotlight_popup(*, runtime: ShellRuntime, kind: str, log) -> None:
    """Open a tiny centred Tk window asking for the goal/TC value.

    Submits via ``runtime.submit_job`` and shows the verdict inline.
    """
    try:
        import tkinter as tk
    except ImportError:
        log.warning("Spotlight popup unavailable — tkinter not installed")
        return

    title = "APEX — run goal" if kind == JOB_KIND_GOAL else "APEX — run test case"
    placeholder = (
        "What should APEX do? e.g. 'Verify the RM dashboard renders forecasts'"
        if kind == JOB_KIND_GOAL
        else "Test case id (e.g. 1003)"
    )

    root = tk.Tk()
    root.title(title)
    root.configure(bg="#0c0e13")
    root.attributes("-topmost", True)
    # Centred near the top of the screen — Spotlight-style.
    w, h = 560, 110
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    x = (sw - w) // 2
    y = sh // 4
    root.geometry(f"{w}x{h}+{x}+{y}")
    root.resizable(False, False)

    label = tk.Label(root, text=title, fg="#8892a6", bg="#0c0e13",
                     font=("Segoe UI", 10), anchor="w")
    label.pack(fill="x", padx=14, pady=(10, 4))

    entry = tk.Entry(root, font=("Segoe UI", 14), bg="#161922", fg="#e6eaf2",
                     insertbackground="#5b9cff", relief="flat")
    entry.pack(fill="x", padx=14, ipady=8)
    entry.focus_force()
    # Tooltip-style placeholder via grey text that clears on focus typing.
    entry.insert(0, placeholder)
    entry.configure(fg="#6c7282")
    cleared = {"v": False}

    def on_focus(_evt=None) -> None:
        if not cleared["v"]:
            entry.delete(0, "end")
            entry.configure(fg="#e6eaf2")
            cleared["v"] = True

    entry.bind("<Key>", on_focus)

    status = tk.Label(root, text="", fg="#8892a6", bg="#0c0e13",
                      font=("Segoe UI", 9), anchor="w")
    status.pack(fill="x", padx=14, pady=(6, 0))

    def submit(_evt=None) -> None:
        value = entry.get().strip()
        if not value or not cleared["v"]:
            status.configure(text="Please type a value.", fg="#f87171")
            return
        result = runtime.submit_job(kind=kind, value=value)
        if result.get("accepted"):
            status.configure(text=f"Accepted — job {result.get('job_id')}", fg="#4ade80")
            root.after(800, root.destroy)
        else:
            status.configure(text=f"Refused: {result.get('reason')}", fg="#f87171")

    def cancel(_evt=None) -> None:
        root.destroy()

    root.bind("<Return>", submit)
    root.bind("<Escape>", cancel)
    try:
        root.mainloop()
    except Exception as exc:
        log.debug("Spotlight popup closed with %s", exc)


# ────────────────────────────────────────────────────────────────────────
# Icon image (drawn at runtime — avoids shipping a PNG asset)
# ────────────────────────────────────────────────────────────────────────
def _build_icon_image(Image, ImageDraw):
    """Draw a simple A-on-blue tray icon. 64x64 is well within Windows limits."""
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Rounded square background
    radius = 12
    draw.rounded_rectangle((2, 2, size - 2, size - 2), radius=radius,
                           fill=(91, 156, 255, 255))
    # Letter "A"
    try:
        from PIL import ImageFont
        try:
            font = ImageFont.truetype("seguibl.ttf", 38)  # Segoe UI Black on Win
        except OSError:
            font = ImageFont.load_default()
    except Exception:
        font = None
    text = "A"
    if font:
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw.text(((size - tw) / 2 - bbox[0], (size - th) / 2 - bbox[1] - 2),
                  text, fill=(255, 255, 255, 255), font=font)
    else:
        draw.text((22, 14), text, fill=(255, 255, 255, 255))
    return img


def _trim(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "..."


def _voice_push_to_talk(log) -> None:
    """Tray/hotkey callback target: one voice capture + dispatch cycle.

    Runs on a daemon thread — never raises (the tray has nowhere to
    surface an exception). Detailed outcome lives in the log stream.
    """
    try:
        from apex.voice.voice_shell import get_voice_shell
        shell = get_voice_shell()
        outcome = shell.push_to_talk()
        if outcome.accepted:
            log.info(
                "Voice PTT: '%s' -> %s (job %s)",
                outcome.transcript[:80],
                outcome.intent.get("action", "?"),
                outcome.job_id or "(n/a)",
            )
        else:
            log.info(
                "Voice PTT not accepted: '%s' -> %s (%s)",
                outcome.transcript[:80],
                outcome.intent.get("action", "?"),
                outcome.reason,
            )
    except Exception as exc:  # noqa: BLE001
        log.error("Voice PTT crashed: %s", exc)


def _voice_toggle_wake(log) -> None:
    """Tray callback target: flip the wake-word loop on/off."""
    try:
        from apex.voice.voice_shell import get_voice_shell
        shell = get_voice_shell()
        if shell.wake_loop_active:
            shell.stop_wake_loop()
        else:
            shell.start_wake_loop()
    except Exception as exc:  # noqa: BLE001
        log.error("Voice wake toggle crashed: %s", exc)


def _deliver_latest(log) -> None:
    """Tray callback target: deliver the latest generated Java + open IntelliJ.

    Logs the outcome; does NOT raise (we're on a daemon thread and the tray
    has no surface to display an exception). Detailed result is in the
    log stream visible from the dashboard.
    """
    try:
        from pathlib import Path

        from apex.config import get_config
        from apex.integration.code_deliverer import CodeDeliverer, find_latest_generated
        cfg = get_config()
        deliverer = CodeDeliverer()
        if not deliverer.available:
            log.warning("Tray deliver: APEX_LOCAL_REPO_PATH not configured")
            return
        target = find_latest_generated(Path(cfg.generated_dir))
        if target is None:
            log.warning("Tray deliver: no generated .java files found in %s", cfg.generated_dir)
            return
        result = deliverer.deliver_file(target, open_ide=True)
        if result.delivered:
            log.info(
                "Tray deliver OK: %s%s",
                result.target_path,
                "  [IDE opened]" if result.ide_opened else f"  [IDE: {result.ide_error}]",
            )
        else:
            log.warning("Tray deliver failed: %s", result.error or "(no detail)")
    except Exception as exc:  # noqa: BLE001 — defensive: never raise from tray
        log.error("Tray deliver crashed: %s", exc)
