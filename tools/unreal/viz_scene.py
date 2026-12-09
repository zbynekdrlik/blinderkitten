"""Build the NewLevelChurch preview scene in the Unreal editor and drive it from live DMX.

Runs inside UnrealEditor (init_unreal.py calls start()). The scene is rebuilt on
every start from fixtures.json, so a new patch only needs a new fixtures.json.
"""
import json
import os
import time

import unreal
import viz_look

HERE = os.path.dirname(os.path.abspath(__file__))
LEVEL = "/Game/Church"
TAG = "viz"
PORT_GUID = "5A1C0DE0B1D64B7C9E0F0B1A2C3D4E5F"  # same as bk_viz.PORT_GUID
FPS = 30.0
M = 100.0  # Unreal units per metre
LOG = "[viz]"
# brightness: light intensity at full DMX, per kind; emissive gain of pixels and bodies; camera exposure
LIGHT = {"head": 20000.0, "wash": 8000.0, "spot": 8000.0, "bar": 8000.0}
PIXEL_GAIN = 10.0
BODY_GAIN = 5.0
EXPOSURE_BIAS = 6.0
# work light so the room, gate and fixtures show when the rig is dark (the sky light captures a black scene)
WORK_LIGHT = 8.0

_state = {}


def log(msg):
    unreal.log(f"{LOG} {msg}")


def loc(x, y, z):
    # fixtures.json: x across, y towards the audience, z up (metres) -> Unreal: X forward, Y right, Z up
    return unreal.Vector(y * M, x * M, z * M)


def actors():
    return unreal.get_editor_subsystem(unreal.EditorActorSubsystem)


def spawn(cls, where, rot=None, label=None):
    a = actors().spawn_actor_from_class(cls, where, rot or unreal.Rotator(0, 0, 0))
    a.tags = [TAG]
    if label:
        a.set_actor_label(label)
    return a


def mesh(shape, where, scale, label, rot=None):
    a = spawn(unreal.StaticMeshActor, where, rot, label)
    c = a.static_mesh_component
    c.set_mobility(unreal.ComponentMobility.MOVABLE)
    c.set_static_mesh(unreal.load_asset(f"/Engine/BasicShapes/{shape}"))
    a.set_actor_scale3d(scale)
    return a


def emissive_material():
    path = "/Game/M_VizEmissive"
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        return unreal.load_asset(path)
    tools = unreal.AssetToolsHelpers.get_asset_tools()
    m = tools.create_asset("M_VizEmissive", "/Game", unreal.Material, unreal.MaterialFactoryNew())
    mel = unreal.MaterialEditingLibrary
    p = mel.create_material_expression(m, unreal.MaterialExpressionVectorParameter, -400, 0)
    p.set_editor_property("parameter_name", "Color")
    p.set_editor_property("default_value", unreal.LinearColor(0, 0, 0, 1))
    mel.connect_material_property(p, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    base = mel.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -400, 200)
    base.set_editor_property("constant", unreal.LinearColor(0.02, 0.02, 0.02, 1))
    mel.connect_material_property(base, "", unreal.MaterialProperty.MP_BASE_COLOR)
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_asset(path)
    return m


def aluminium_material():
    path = "/Game/M_VizTruss"
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        return unreal.load_asset(path)
    tools = unreal.AssetToolsHelpers.get_asset_tools()
    m = tools.create_asset("M_VizTruss", "/Game", unreal.Material, unreal.MaterialFactoryNew())
    mel = unreal.MaterialEditingLibrary
    # light silver-beige like the owner's truss; a little emissive so it shows in a dark room
    for prop, value, y in ((unreal.MaterialProperty.MP_BASE_COLOR, unreal.LinearColor(0.75, 0.74, 0.65, 1), 0),
                           (unreal.MaterialProperty.MP_EMISSIVE_COLOR, unreal.LinearColor(0.08, 0.08, 0.07, 1), 100),
                           (unreal.MaterialProperty.MP_ROUGHNESS, 0.6, 300)):
        if isinstance(value, float):
            e = mel.create_material_expression(m, unreal.MaterialExpressionConstant, -400, y)
            e.set_editor_property("r", value)
        else:
            e = mel.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -400, y)
            e.set_editor_property("constant", value)
        mel.connect_material_property(e, "", prop)
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_asset(path)
    return m


TRUSS = 0.29  # square aluminium truss, metres


def gate(st, mat):
    """Two uprights and a top bar, standing on the floor, centred across the stage."""
    w, h, y = st["width"], st["height"], st["y"]
    t = TRUSS
    parts = [(loc(-w / 2 + t / 2, y, h / 2), unreal.Vector(t, t, h)),
             (loc(w / 2 - t / 2, y, h / 2), unreal.Vector(t, t, h)),
             (loc(0, y, h - t / 2), unreal.Vector(t, w, t))]  # Unreal X = depth, Y = across
    for i, (where, size) in enumerate(parts):
        a = mesh("Cube", where, size, f"{st['name']} {('left', 'right', 'top')[i]}")
        a.static_mesh_component.set_mobility(unreal.ComponentMobility.STATIC)
        a.static_mesh_component.set_material(0, mat)


def spot_light(where, rot, cone, label):
    a = spawn(unreal.SpotLight, where, rot, label)
    c = a.spot_light_component
    c.set_mobility(unreal.ComponentMobility.MOVABLE)
    c.set_editor_property("outer_cone_angle", cone)
    c.set_editor_property("inner_cone_angle", cone * 0.6)
    c.set_editor_property("attenuation_radius", 3000.0)
    c.set_editor_property("volumetric_scattering_intensity", 4.0)
    c.set_editor_property("cast_shadows", False)
    c.set_intensity(0.0)
    return a


def environment():
    floor = mesh("Plane", unreal.Vector(0, 0, 0), unreal.Vector(30, 30, 1), "viz floor")
    floor.static_mesh_component.set_mobility(unreal.ComponentMobility.STATIC)
    wall = mesh("Cube", unreal.Vector(-200, 0, 400), unreal.Vector(0.2, 16, 8), "viz back wall")
    wall.static_mesh_component.set_mobility(unreal.ComponentMobility.STATIC)
    fog = spawn(unreal.ExponentialHeightFog, unreal.Vector(0, 0, 0), label="viz haze")
    f = fog.component
    f.set_editor_property("fog_density", 0.02)
    f.set_editor_property("enable_volumetric_fog", True)
    f.set_editor_property("volumetric_fog_extinction_scale", 2.0)
    sky = spawn(unreal.SkyLight, unreal.Vector(0, 0, 800), label="viz ambient")
    sky.light_component.set_intensity(0.05)
    work = spawn(unreal.DirectionalLight, unreal.Vector(0, 0, 1000), unreal.Rotator(0, -35, 180), label="viz work light")
    work.light_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)  # no lighting build
    work.light_component.set_intensity(WORK_LIGHT)
    pp = spawn(unreal.PostProcessVolume, unreal.Vector(0, 0, 0), label="viz exposure")
    pp.set_editor_property("unbound", True)
    s = pp.settings
    s.set_editor_property("override_auto_exposure_method", True)
    s.set_editor_property("auto_exposure_method", unreal.AutoExposureMethod.AEM_MANUAL)
    s.set_editor_property("override_auto_exposure_bias", True)
    s.set_editor_property("auto_exposure_bias", EXPOSURE_BIAS)
    pp.set_editor_property("settings", s)
    return fog


def build():
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if unreal.EditorAssetLibrary.does_asset_exist(LEVEL):
        les.load_level(LEVEL)
    else:
        les.new_level(LEVEL)
    for a in actors().get_all_level_actors():
        if TAG in [str(t) for t in a.tags]:
            actors().destroy_actor(a)
    with open(os.path.join(HERE, "fixtures.json"), encoding="utf-8") as f:
        fixtures = json.load(f)
    mat = emissive_material()
    fog = environment()
    spath = os.path.join(HERE, "structures.json")
    if os.path.exists(spath):
        with open(spath, encoding="utf-8") as f:
            for st in json.load(f):
                if st["kind"] == "gate":
                    gate(st, aluminium_material())
    rig = []
    for fx in fixtures:
        x, y, z = fx["pos"]
        where = loc(x, y, z)
        k = fx["kind"]
        item = {"fx": fx, "body": None, "light": None, "pixels": []}
        if k == "head":
            item["body"] = mesh("Cube", where, unreal.Vector(0.3, 0.3, 0.3), fx["name"])
            item["light"] = spot_light(where + unreal.Vector(0, 0, 20), unreal.Rotator(0, 90, 0), 3.0,
                                       fx["name"] + " beam")
        elif k in ("wash", "spot"):
            rot = unreal.Rotator(0, fx["aim"], fx.get("yaw", 180))  # roll, pitch, yaw (180: towards the stage)
            item["body"] = mesh("Cylinder", where, unreal.Vector(0.2, 0.2, 0.25), fx["name"])
            item["light"] = spot_light(where, rot, 25.0 if k == "wash" else 15.0, fx["name"] + " light")
        elif k == "bar":
            n = len(fx["pixels"])
            for i in range(n):
                px = where + unreal.Vector(0, (i - (n - 1) / 2) * 5.5, 0)
                item["pixels"].append(mesh("Cube", px, unreal.Vector(0.05, 0.05, 0.05), f"{fx['name']} px{i + 1}"))
            item["light"] = spot_light(where + unreal.Vector(10, 0, 0), unreal.Rotator(0, 0, 0), 40.0,
                                       fx["name"] + " wash")
        elif k == "hazer":
            item["body"] = fog
        rig.append(item)
    les.save_current_level()
    # dynamic materials are transient: create them after the save
    for item in rig:
        item["mids"] = [p.static_mesh_component.create_dynamic_material_instance(0, mat) for p in item["pixels"]]
        if item["body"] is not None and item["fx"]["kind"] != "hazer":
            item["body_mid"] = item["body"].static_mesh_component.create_dynamic_material_instance(0, mat)
    log(f"scene built: {len(rig)} fixtures")
    return rig


def input_port():
    """Reference to the input port from Config/DefaultEngine.ini (bk_viz.py writes its guid)."""
    guid, ok = unreal.GuidLibrary.parse_string_to_guid(PORT_GUID)
    if not ok:
        raise RuntimeError(f"bad port guid {PORT_GUID}")
    ref = unreal.DMXInputPortReference()
    ref.set_editor_property("port_guid", guid)
    return ref


def read_dmx(universes):
    out = {}
    for u in universes:
        data = unreal.DMXSubsystem.get_dmx_data_from_input_port(_state["port"], u)
        out[u] = bytes(data) if data else bytes(512)
    return out


def apply(item, lk):
    fx = item["fx"]
    r, g, b = lk["colour"]
    i = lk["intensity"]
    light = item["light"]
    if fx["kind"] == "hazer":
        item["body"].component.set_editor_property("fog_density", 0.01 + 0.05 * i)
        return
    if fx["kind"] == "bar":
        px = lk["pixels"]
        for mid, (pr, pg, pb) in zip(item["mids"], px):
            mid.set_vector_parameter_value("Color", unreal.LinearColor(pr * PIXEL_GAIN, pg * PIXEL_GAIN, pb * PIXEL_GAIN, 1))
        n = max(1, len(px))
        r, g, b = (sum(c[k] for c in px) / n for k in range(3))
        peak = max(r, g, b)
        i, (r, g, b) = (peak, (r / peak, g / peak, b / peak)) if peak > 0 else (0.0, (1.0, 1.0, 1.0))
    c = light.spot_light_component
    c.set_light_color(unreal.LinearColor(r, g, b, 1))
    c.set_intensity(i * LIGHT[fx["kind"]])
    if fx["kind"] == "head":
        light.set_actor_rotation(unreal.Rotator(0, 90 - lk["tilt"], lk["pan"]), False)
    if item.get("body_mid") is not None:
        item["body_mid"].set_vector_parameter_value("Color", unreal.LinearColor(r * i * BODY_GAIN, g * i * BODY_GAIN, b * i * BODY_GAIN, 1))


def tick(_delta):
    now = time.time()
    if now - _state["last"] < 1.0 / FPS:
        return
    _state["last"] = now
    try:
        dmx = read_dmx(_state["universes"])
        for item in _state["rig"]:
            apply(item, viz_look.look(item["fx"], dmx))
        if now - _state["logged"] > 10:
            _state["logged"] = now
            log("dmx " + " ".join(f"u{u}:{sum(1 for v in d if v)}" for u, d in sorted(dmx.items())))
    except Exception as e:  # keep the editor alive, but say what broke
        unreal.log_error(f"{LOG} tick failed: {e!r}")
        unreal.unregister_slate_post_tick_callback(_state["handle"])
        raise


def start():
    rig = build()
    _state.update(rig=rig, port=input_port(), last=0.0, logged=0.0,
                  universes=sorted({item["fx"]["universe"] for item in rig}))
    ue = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
    ue.set_level_viewport_camera_info(unreal.Vector(1800, 0, 350), unreal.Rotator(0, -8, 180))
    _state["handle"] = unreal.register_slate_post_tick_callback(tick)
    log(f"live: universes {_state['universes']} from port {PORT_GUID}")


def stop():
    if _state.get("handle") is not None:
        unreal.unregister_slate_post_tick_callback(_state["handle"])
        _state["handle"] = None


def restart():
    """Rebuild from fixtures.json and the current viz_look/viz_scene code."""
    import importlib
    stop()
    importlib.reload(viz_look)
    importlib.reload(importlib.import_module("viz_scene")).start()
