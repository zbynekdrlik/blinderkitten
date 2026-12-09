"""Unreal runs this at editor start: build the preview and follow the live DMX.

It also watches Content/Python/viz_cmd.py: when that file appears it is run once
in the editor and deleted, and its output goes to the log with a [viz] prefix.
Put `import viz_scene; viz_scene.restart()` in it to rebuild after a new
fixtures.json, without restarting Unreal.
"""
import contextlib
import io
import os
import time
import traceback

import unreal

HERE = os.path.dirname(os.path.abspath(__file__))
CMD = os.path.join(HERE, "viz_cmd.py")
_last = [0.0]


def _poll(_delta):
    now = time.time()
    if now - _last[0] < 1.0 or not os.path.exists(CMD):
        return
    _last[0] = now
    with open(CMD, encoding="utf-8") as f:
        code = f.read()
    os.remove(CMD)
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            exec(compile(code, CMD, "exec"), {"unreal": unreal, "__name__": "viz_cmd"})  # noqa: S102
        unreal.log(f"[viz] cmd ok:\n{out.getvalue()}")
    except Exception:  # noqa: BLE001 - report any failure of the command, keep watching
        unreal.log_error(f"[viz] cmd failed:\n{out.getvalue()}{traceback.format_exc()}")


unreal.register_slate_post_tick_callback(_poll)

try:
    import viz_scene
    viz_scene.start()
except Exception as e:
    unreal.log_error(f"[viz] start failed: {e!r}\n{traceback.format_exc()}")
    raise
