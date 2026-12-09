"""Unreal runs this at editor start: build the preview and follow the live DMX."""
import unreal

try:
    import viz_scene
    viz_scene.start()
except Exception as e:
    unreal.log_error(f"[viz] start failed: {e!r}")
    raise
