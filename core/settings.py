"""Digimo Toolbox settings, kept in one small JSON file per user.

Windows: %APPDATA%\\Digimo Toolbox\\settings.json
Mac:     ~/Library/Application Support/Digimo Toolbox/settings.json
"""
import copy
import json
import os
import sys
import threading

APP_DIR = "Digimo Toolbox"

DEFAULTS = {
    "language": None,            # "en" or "pt"; None = not chosen yet, follow the computer
    "capture_folder": None,      # None = Pictures\Digimo Toolbox Captures
    "capture_clipboard": True,   # copy each capture, ready to paste
    "capture_notes": True,       # after dragging a box: toolbar for dot, line, arrow, box, circle, text
    "start_with_windows": True,
    "color_copy": True,          # copy the HEX code right after a pick
    "colors_saved": [],          # colours the user kept (HEX)
    "colors_recent": [],         # last picks, newest first (HEX)
    "choices": {},               # how the window was left: see CHOICES
}

# What the window remembers: theme, open tool, side panel, Hub view, formats, width of Snap's tools.
CHOICES = ("bm-theme", "bm-tool", "dt-panel", "dt-panel-w", "bm-links-view", "bm-img-fmt", "bm-batch-fmt", "dt-cap-left")
_lock = threading.RLock()        # the window calls from several threads at once


def folder():
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, APP_DIR)


def path():
    return os.path.join(folder(), "settings.json")


def load(file=None):
    data = copy.deepcopy(DEFAULTS)
    try:
        with open(file or path(), encoding="utf-8") as f:
            saved = json.load(f)
        if isinstance(saved, dict):
            data.update({k: v for k, v in saved.items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return data


def save(changes, file=None):
    """Change some settings and keep the rest. Written to a new file first, then swapped
    in, so a crash never leaves a half-written settings file."""
    file = file or path()
    with _lock:
        data = load(file)
        data.update({k: v for k, v in changes.items() if k in DEFAULTS})
        os.makedirs(os.path.dirname(file), exist_ok=True)
        tmp = file + ".new"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, file)
    return data


def choices(file=None):
    """How the window was left, as {name: text}."""
    saved = load(file)["choices"]
    return {k: v for k, v in saved.items() if k in CHOICES and isinstance(v, str)} if isinstance(saved, dict) else {}


def keep_choices(changes, file=None):
    """Remember some choices of the window. None forgets one."""
    with _lock:
        now = choices(file)
        now.update({k: v for k, v in changes.items() if k in CHOICES and (v is None or isinstance(v, str))})
        save({"choices": {k: v for k, v in now.items() if v is not None}}, file)
