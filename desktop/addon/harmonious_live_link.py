# Harmonious LiveLink - a Blender add-on for Harmonious DryDock (GPL-3.0, same as the editor).
#
# Every time you save your .blend (Ctrl+S), this sends the corvette build in the scene to Harmonious DryDock,
# which puts it on the corvette you chose (Shipwright > LiveLink) and writes your save, backing it up first.
# The build is read with Charon Forge when it's installed, otherwise with the NMS Base Builder add-on.
#
# Install: Blender > Edit > Preferences > Add-ons > Install from Disk, pick this file, tick it.
# Then: 3D view sidebar (N) > LiveLink.

bl_info = {
    "name": "Harmonious LiveLink",
    "author": "Pastullio the Harmonious",
    "version": (1, 45, 0),
    "blender": (4, 2, 0),
    "location": "3D View > Sidebar > LiveLink",
    "description": "Send your corvette build to Harmonious DryDock every time you save",
    "category": "Import-Export",
}

import base64
import struct
import zlib
import json
import math
import os
import tempfile
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import bpy
from bpy.app.handlers import persistent


# ---------------------------------------------------------------- finding the editor

def live_file():
    if os.environ.get("HSE_LIVE_FILE"):
        return os.environ["HSE_LIVE_FILE"]
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        # Flatpak's Blender points XDG_CONFIG_HOME into its own sandbox, while DryDock writes to the real ~/.config
        found = [os.path.join(b, "HarmoniousSaveEditor", "live.json") for b in (os.environ.get("XDG_CONFIG_HOME"), os.path.expanduser("~/.config")) if b]
        for f in found:
            if os.path.exists(f):
                return f
        return found[0]
    return os.path.join(base, "HarmoniousSaveEditor", "live.json")


def editor_address():
    """(url, token) of the running editor, or None."""
    try:
        with open(live_file(), "r", encoding="utf-8") as f:
            info = json.load(f)
        return "http://127.0.0.1:%d/api/live/build" % int(info["port"]), info["token"]
    except (OSError, ValueError, KeyError):
        return None


# ---------------------------------------------------------------- is the editor linked?
# Every few seconds the add-on asks the editor whether LiveLink is on and for which corvette; the panel shows it,
# and the editor sees Blender check in.
LINK = {"state": "none", "target": "", "slot": -1, "corvettes": [], "kind": "corvette", "base": None, "traveller": "", "exports": "", "addon": "", "tools": [], "ships": [], "dock": [], "ship_want": None, "blends": [], "shared": [], "want": None}


def newer_addon():
    """The add-on version the running editor carries, when it's newer than this one."""
    try:
        theirs = tuple(int(x) for x in LINK.get("addon", "").split("."))
    except ValueError:
        return ""
    return LINK["addon"] if theirs > tuple(bl_info["version"]) else ""   # none: editor not running; off: running, LiveLink off; on: linked


def check_link_now():
    addr = editor_address()
    if addr is None:
        LINK.update(state="none", target="")
        return
    url, token = addr
    try:
        q = urllib.parse.urlencode({"file": os.path.basename(bpy.data.filepath) if bpy.data.filepath else "",
                                   "addon": ".".join(map(str, bl_info["version"])), "blender": bpy.app.version_string})
        req = urllib.request.Request(url + "?" + q, headers={"X-Live-Token": token})
        with urllib.request.urlopen(req, timeout=3) as res:
            info = json.loads(res.read().decode("utf-8"))
        LINK.update(state="on" if info.get("armed") else "off", target=info.get("target") or "",
                    slot=int(info.get("slot", -1)), corvettes=info.get("corvettes") or LINK["corvettes"],
                    kind=info.get("kind") or "corvette", base=info.get("base"),
                    traveller=info.get("traveller") or "", exports=info.get("exports") or "", addon=info.get("addon") or "",
                    tools=list(info.get("tools") or []), ships=list(info.get("ships") or []), dock=list(info.get("dock") or []), blends=list(info.get("blends") or []),
                    shared=[str(x) for x in info.get("travellers") or []])
        if isinstance(info.get("import"), dict):   # DryDock's "Add to Blender": link_timer brings it in on the main thread
            LINK["want"] = info["import"]
        if isinstance(info.get("ship_import"), dict):   # the Dock Yard's "Send to Blender"
            LINK["ship_want"] = info["ship_import"]
    except (urllib.error.URLError, OSError, ValueError):
        LINK.update(state="none", target="")


def link_timer():
    want, LINK["want"] = LINK.get("want"), None
    if want:
        try:
            import_from_editor(int(want.get("who", 0)))
        except Exception as error:  # noqa: BLE001 - a failed import mustn't stop the check-ins
            set_status("Couldn't bring in the traveller DryDock sent: %s" % error)
    ship, LINK["ship_want"] = LINK.get("ship_want"), None
    if ship:
        LINK["sent_name"] = str(ship.get("name") or "Starship")
        try:
            run_in_view(lambda: bpy.ops.harmonious.add_starship(source="SEND", send_id=int(ship.get("id", 0))),
                        "DryDock sent a starship, but this Blender has no 3D view open to put it in.")
        except Exception as error:  # noqa: BLE001
            set_status("Couldn't bring in the starship DryDock sent: %s" % error)
    threading.Thread(target=check_link_now, daemon=True).start()
    redraw()   # shows what the last check found
    return 3.0


def redraw():
    for window in getattr(bpy.context.window_manager, "windows", []):
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


# ---------------------------------------------------------------- reading the build from the scene

def _objects_of(data):
    """Objects from whatever a builder returns: a dict with Objects, a bare list, or that as JSON text."""
    if isinstance(data, (str, bytes)):
        data = json.loads(data)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return data.get("Objects") or data.get("Prefab")
    return None


def whole(v):
    """A part's whole-number property, kept exact: UserData can pass 32 bits, so builders may keep it as text."""
    try:
        return int(str(v).strip() or 0)
    except (TypeError, ValueError):
        try:
            return int(float(v or 0))
        except (TypeError, ValueError):
            return 0


def scene_parts(scene):
    """The build read straight from the scene, the way the builders write each part: every object carrying an
    ObjectID, in build order, with its matrix turned from Blender's Z-up into the game's Y-up."""
    import math
    import mathutils
    z_up = mathutils.Matrix.Rotation(math.radians(-90.0), 4, "X")
    parts = [o for o in scene.objects if "ObjectID" in o]
    parts.sort(key=lambda o: int(o.get("order", 0) or 0))
    out = []
    for o in parts:
        m = z_up @ o.matrix_world
        oid = str(o.get("ObjectID", "")).lstrip("^")
        if not oid:
            continue
        stamp, user = whole(o.get("Timestamp", 0)), whole(o.get("UserData", 0))
        out.append({"ObjectID": "^" + oid, "Position": list(m.translation), "Up": list(m.col[1].to_3d()),
                    "At": list(m.col[2].to_3d().normalized()), "Timestamp": stamp, "UserData": user})
    return out


def base_info(scene):
    """The base a NMS Base Builder scene holds ({name, address}), or None for anything else (a corvette build).
    The Base Builder keeps them in the scene's nms_base_tool properties, readable without the add-on."""
    tool = scene.get("nms_base_tool") if hasattr(scene, "get") else None
    if tool is None:
        return None
    try:
        name = str(tool.get("string_base", "") or "")
        address = str(tool.get("string_address", "") or "")
    except Exception:  # noqa: BLE001
        return None
    if not name and not address:
        return None
    return {"name": name, "address": address}


def same_base(a, b):
    """Two {name, address} refer to the same base: the same address (hex or decimal), or the same name when one has none."""
    if not a or not b:
        return False
    def num(v):
        try:
            return int(str(v), 0)
        except (TypeError, ValueError):
            return None
    na, nb = num(a.get("address")), num(b.get("address"))
    if na is not None and nb is not None:
        return na == nb and (not a.get("name") or not b.get("name") or a.get("name") == b.get("name"))
    return bool(a.get("name")) and a.get("name") == b.get("name")


def base_objects(scene):
    problems = []
    tool = getattr(scene, "nms_base_tool", None)
    if tool is not None and hasattr(tool, "serialise"):
        try:
            try:
                data = tool.serialise()
            except TypeError:
                data = tool.serialise(objects_only=True)
            objects = _objects_of(data)
            if objects:
                return objects, "Base Builder"
        except Exception as error:  # noqa: BLE001
            problems.append("Base Builder: %s" % error)
    try:
        objects = scene_parts(scene)
    except Exception as error:  # noqa: BLE001
        objects = None
        problems.append("reading the scene: %s" % error)
    if objects:
        return objects, "the scene"
    problems.append("there are no base parts (objects with an ObjectID) in this scene")
    raise RuntimeError("No base to send: " + "; ".join(problems) + ".")


def build_objects(scene):
    """The build's parts as NMS objects (a list of dicts), or raise with a reason."""
    problems = []
    if base_info(scene) is not None:
        # a base: the Base Builder's own serialiser, else the parts as they sit in the scene (corvette builders
        # such as Charon Forge don't apply to it)
        return base_objects(scene)
    # a builder add-on's own serialiser (Charon Forge first; its package name has an install prefix such as
    # bl_ext.user_default., so look for any loaded module that offers get_builder)
    mods = [(n, m) for n, m in list(sys.modules.items()) if m is not None and callable(getattr(m, "get_builder", None)) and n != __name__]
    mods.sort(key=lambda nm: 0 if "charon" in nm[0].lower() else 1)
    for name, mod in mods:
        label = "Charon Forge" if "charon" in name.lower() else name.split(".")[-2] if "." in name else name
        try:
            objects = _objects_of(mod.get_builder().serialise())
        except Exception as error:  # noqa: BLE001 - show what the builder said
            problems.append("%s: %s" % (label, error))
            continue
        if objects:
            return objects, label
    # the NMS Base Builder add-on (its serialise() takes no arguments in current versions)
    tool = getattr(scene, "nms_base_tool", None)
    if tool is not None:
        try:
            try:
                data = tool.serialise()
            except TypeError:
                data = tool.serialise(objects_only=True)
            objects = _objects_of(data)
            if objects:
                return objects, "Base Builder"
        except Exception as error:  # noqa: BLE001
            problems.append("Base Builder: %s" % error)
    # last: the parts as they sit in the scene
    try:
        objects = scene_parts(scene)
    except Exception as error:  # noqa: BLE001
        objects = None
        problems.append("reading the scene: %s" % error)
    if objects:
        return objects, "the scene"
    problems.append("there are no build parts (objects with an ObjectID) in this scene")
    raise RuntimeError("No build to send: " + "; ".join(problems) + ".")


# ---------------------------------------------------------------- sending

STATE = {"status": "Not sent yet", "busy": False}


def set_status(text):
    STATE["status"] = text
    redraw()


def send(scene):
    if STATE["busy"]:
        return
    addr = editor_address()
    if addr is None:
        set_status("Harmonious DryDock isn't running")
        return
    try:
        objects, source = build_objects(scene)
    except Exception as error:  # noqa: BLE001 - whatever the builder raises, show it
        set_status(str(error))
        return
    payload = {"objects": objects, "name": os.path.splitext(os.path.basename(bpy.data.filepath))[0],
               "file": bpy.data.filepath, "source": source,
               # is this the file as it is on disk? (true after Ctrl+S, false for Send now with unsaved changes):
               # DryDock notes what a saved file holds, to tell later when the save has moved on without it
               "saved": bool(bpy.data.filepath) and not bpy.data.is_dirty}
    base = base_info(scene)
    if base is not None:   # a base names itself; the editor checks it against the base LiveLink is on for
        payload["base"] = base
    elif scene.harmonious_target_slot >= 0:   # the corvette this .blend is for; the editor won't write anywhere else unasked
        payload["target"] = {"slot": scene.harmonious_target_slot, "name": scene.harmonious_target_name}
    body = json.dumps(payload).encode("utf-8")
    url, token = addr
    STATE["busy"] = True
    set_status("Sending %d parts..." % len(objects))

    def worker():
        try:
            req = urllib.request.Request(url, data=body, method="POST",
                                         headers={"Content-Type": "application/json", "X-Live-Token": token})
            with urllib.request.urlopen(req, timeout=120) as res:
                answer = json.loads(res.read().decode("utf-8"))
            text = answer.get("message") or ("Sent" if answer.get("ok") else "The editor didn't take the build")
            if answer.get("ok") and isinstance(answer.get("target"), dict):
                STATE["target"] = answer["target"]   # the editor confirmed the corvette: this .blend remembers it
        except (urllib.error.URLError, OSError, ValueError) as error:
            text = "Couldn't reach Harmonious DryDock: %s" % error
        STATE["status"] = text
        STATE["busy"] = False
        # back on Blender's main thread: remember the corvette in the scene (saved with the .blend) and redraw
        bpy.app.timers.register(lambda: (apply_answer(), set_status(text), None)[2], first_interval=0.01)

    threading.Thread(target=worker, daemon=True).start()


def apply_answer():
    t = STATE.pop("target", None)
    scene = bpy.context.scene
    if t and scene is not None:
        scene.harmonious_target_slot = int(t.get("slot", -1))
        scene.harmonious_target_name = t.get("name", "")


@persistent
def on_save(_):
    scene = bpy.context.scene
    if scene is not None and getattr(scene, "harmonious_live_on", False):
        send(scene)


# ---------------------------------------------------------------- UI

class HARMONIOUS_OT_send(bpy.types.Operator):
    bl_idname = "harmonious.live_send"
    bl_label = "Send now"
    bl_description = "Send the build to Harmonious DryDock now"

    def execute(self, context):
        send(context.scene)
        return {"FINISHED"}


def switch_warning(armed, name):
    return ["LiveLink in the editor is on for %s." % armed,
            "Turn it on for %s on DryDock's LiveLink page," % name,
            "or the editor will ask before writing to it."]


_TARGET_ITEMS = []   # kept alive: Blender needs the enum items to outlive the callback


def target_items(self, context):
    _TARGET_ITEMS.clear()
    _TARGET_ITEMS.append(("-1|", "Not set", "This file isn't set to a corvette yet"))
    for c in LINK["corvettes"]:
        _TARGET_ITEMS.append(("%d|%s" % (c["slot"], c["name"]), "%s (slot %d)" % (c["name"], c["slot"] + 1), ""))
    return _TARGET_ITEMS


class HARMONIOUS_OT_target(bpy.types.Operator):
    bl_idname = "harmonious.live_target"
    bl_label = "Corvette"
    bl_description = "The corvette in your save that this .blend updates"
    bl_property = "target"

    target: bpy.props.EnumProperty(items=target_items)

    def execute(self, context):
        slot, _, name = self.target.partition("|")
        scene = context.scene
        scene.harmonious_target_slot, scene.harmonious_target_name = int(slot), name
        if int(slot) >= 0 and LINK["state"] == "on" and LINK["slot"] != int(slot):
            lines = switch_warning(LINK["target"], name)
            STATE["warning"] = lines
            if context.window is not None and not bpy.app.background:   # no popups when Blender runs in the background

                def draw(menu, _context):
                    for line in lines:
                        menu.layout.label(text=line)
                context.window_manager.popup_menu(draw, title="You switched corvettes", icon="ERROR")
        set_status("This file now goes to %s" % name if int(slot) >= 0 else "This file isn't set to a corvette")
        return {"FINISHED"}


# ---------------------------------------------------------------- the logo and supporting the creator

SUPPORT = (
    ("Patreon", "https://www.patreon.com/pastullio", "FUND"),
    ("Buy me a coffee", "https://buymeacoffee.com/pastullio", "HEART"),
    ("Discord", "https://discord.gg/GxZHG6CYra", "COMMUNITY"),
    ("YouTube", "https://www.youtube.com/@PastullioTheHarmonious", "PLAY"),
    ("Harmonious DryDock", "https://github.com/Pastullio/harmonious-save-editor", "URL"),
)

# the creator's other free tools
TOOLS = (
    ("Portal Glyph Banner", "https://portalglyphbanner.netlify.app/", "IMAGE_DATA"),
    ("Traveller credentials", "https://harmonious-credentials.netlify.app/", "USER"),
)

_PREVIEWS = None


def previews():
    """The round logo and the coloured icons (neon pink for builds, neon blue for posing) as Blender previews,
    written once to a temp folder."""
    global _PREVIEWS
    if _PREVIEWS is None:
        from bpy.utils import previews as bpy_previews
        folder = os.path.join(tempfile.gettempdir(), "harmonious_livelink_%s" % ".".join(map(str, bl_info["version"])))
        os.makedirs(folder, exist_ok=True)
        pv = bpy_previews.new()
        for name, data in [("logo", LOGO_IMAGE)] + list(ICONS.items()):
            path = os.path.join(folder, name + ".png")
            if not os.path.exists(path):
                with open(path, "wb") as f:
                    f.write(base64.b64decode(data))
            pv.load(name, path, "IMAGE")
        _PREVIEWS = pv
    return _PREVIEWS


def ic(name, fallback="NONE"):
    """Keyword arguments for one of our coloured icons, or Blender's own icon when previews can't be made."""
    try:
        return {"icon_value": previews()[name].icon_id}
    except Exception:
        return {"icon": fallback}


def ICON_ID(name):
    """One of our icons as a number, for enum items (0: none)."""
    try:
        return previews()[name].icon_id
    except Exception:
        return 0


def draw_logo(context, layout):
    try:
        logo = previews()["logo"].icon_id
    except Exception:   # no logo is no reason to lose the panel
        return
    region = getattr(context, "region", None)
    width = region.width if region is not None else 300
    unit = 20 * (context.preferences.system.ui_scale or 1.0)
    scale = max(3.0, min(8.0, (width - 24) / unit * 0.55))
    row = layout.row()
    row.alignment = "CENTER"
    row.template_icon(icon_value=logo, scale=scale)
    row = layout.row()
    row.alignment = "CENTER"
    row.label(text="Blender  ·  No Man's Sky")


class HARMONIOUS_PT_live(bpy.types.Panel):
    bl_label = "LiveLink"
    bl_idname = "HARMONIOUS_PT_ll_live"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "LiveLink"
    bl_order = 0

    def draw_header(self, context):
        self.layout.label(text="", **ic("link", "LINKED"))

    def draw(self, context):
        layout = self.layout
        draw_logo(context, layout)
        if newer_addon():
            up = layout.box()
            up.alert = True
            up.label(text="A newer add-on (%s) is ready" % newer_addon(), icon="ERROR")
            up.label(text="Get LiveLink on DryDock's LiveLink page,")
            up.label(text="then install it over this one")
        # the link, first and clearest
        link = layout.box()
        if LINK["state"] == "on":
            link.label(text="Linked to " + LINK["target"], **ic("link", "LINKED"))
            link.label(text="Each save sends the build there")
        elif LINK["state"] == "off":
            # owner 2026-11-14: "LiveLink off" read as if nothing worked; only sending builds waits for it
            link.label(text="DryDock is open", icon="LINKED")
            t = link.column(align=True)
            t.scale_y = 0.8
            for line in wrap("Your traveller, poses, pictures and prints work now. To send a build into your save, turn LiveLink on for that corvette or base on DryDock's LiveLink page.", 40):
                t.label(text=line)
        else:
            link.label(text="Harmonious DryDock isn't running", icon="ERROR")


# Each part of LiveLink is a panel of its own in the sidebar's LiveLink tab, opened and closed on its own header
# (owner, 2026-11-11, like Base Builder Extended's panels).
class LiveLinkPanel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "LiveLink"
    header_icon = "NONE"

    def draw_header(self, context):
        name, fallback = self.header_icon if isinstance(self.header_icon, tuple) else (None, self.header_icon)
        self.layout.label(text="", **(ic(name, fallback) if name else {"icon": fallback}))


# What this file sends into the save (its corvette or base), drawn in the Import panel's "Your build" box. The build
# you work on is the file you have open: its parts are yours to edit and Ctrl+S sends them to DryDock. Corvettes and
# ships added under Backdrops are scenery (owner 2026-12-08: "is this a corvette I am building or is it for
# background purposes?").
def linked_blend():
    """The .blend DryDock remembers for the corvette or base LiveLink is on for, or ""."""
    if LINK["state"] != "on":
        return ""
    want = (LINK.get("target") or "").lower()
    for b in LINK.get("blends") or []:
        if want and (b.get("name") or "").lower() == want and b.get("file"):
            return b["file"]
    return ""


def this_file_is(path):
    try:
        return bool(path and bpy.data.filepath and os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(bpy.data.filepath)))
    except (OSError, ValueError):
        return False


def draw_build(context, layout):
    scene = context.scene
    box = layout.box()
    head = box.row()
    head.label(text="Your build (sent to your save)", **ic("build", "MOD_BUILD"))
    base = base_info(scene)
    if base is not None:
        col = box.column(align=True)
        col.label(text="This file is the base:")
        col.label(text=base["name"] or base["address"], **ic("base", "HOME"))
        if LINK["state"] == "on" and not (LINK.get("kind") == "base" and same_base(base, LINK.get("base"))):
            warn = box.box()
            warn.alert = True
            warn.label(text="DryDock is on for " + ("a corvette" if LINK.get("kind") != "base" else "another base"), icon="ERROR")
            warn.label(text="It will ask before writing")
        draw_send(context, box)
        return
    linked = linked_blend()
    if scene.harmonious_target_slot < 0 and not scene_build_objects(scene, first=True):
        # a picture file: nothing here is sent; say where the LiveLinked corvette is built
        note = box.column(align=True)
        note.scale_y = 0.8
        if linked and not this_file_is(linked):
            for line in wrap("DryDock is LiveLinked to %s, built in %s. Open that file to work on it; here you can add it as a backdrop below." % (LINK["target"], os.path.basename(linked))):
                note.label(text=line)
        else:
            for line in wrap("No corvette or base in this file. To build one, open its .blend; to show one behind your traveller, add it as a backdrop below."):
                note.label(text=line)
        return
    col = box.column(align=True)
    col.label(text="This file updates:")
    current = "%s (slot %d)" % (scene.harmonious_target_name, scene.harmonious_target_slot + 1) if scene.harmonious_target_slot >= 0 else "Choose a corvette"
    pick = col.row(align=True)
    pick.label(text="", **ic("corvette", "MOD_BUILD"))
    pick.operator_menu_enum(HARMONIOUS_OT_target.bl_idname, "target", text=current)
    if scene.harmonious_target_slot >= 0 and LINK["state"] == "on":
        if LINK["slot"] != scene.harmonious_target_slot:
            warn = box.box()
            warn.alert = True
            warn.label(text="DryDock is on for a different corvette", icon="ERROR")
            warn.label(text="It will ask before writing")
        else:
            box.label(text="LiveLinked in DryDock", **ic("link", "LINKED"))
    draw_send(context, box)


def draw_send(context, layout):
    layout.prop(context.scene, "harmonious_live_on", text="Send on save (Ctrl+S)")
    row = layout.row()
    row.enabled = LINK["state"] == "on"
    row.operator(HARMONIOUS_OT_send.bl_idname, **ic("send", "EXPORT"))
    if context.scene.harmonious_target_slot >= 0 and not base_info(context.scene):
        row = layout.row()
        row.enabled = LINK["state"] != "none"
        row.operator(HARMONIOUS_OT_send_ship.bl_idname, **ic("corvette", "EXPORT"))
    lines = layout.column(align=True)   # the last send, in tight lines
    lines.scale_y = 0.8
    for k, line in enumerate(wrap(STATE["status"])):
        if k == 0:
            lines.label(text=line, **ic("info", "INFO"))
        else:
            lines.label(text=line)

# ---------------------------------------------------------------- your traveller (owner, 2026-11-10)
# The editor builds the open save's traveller from the game files, skeleton included (a .glb); this brings it in,
# ready to pose, and renders the pose as a picture with a transparent background.

# Several travellers in one file (owner 2026-11-23, with travellers shared as codes: a group picture). Every tool works
# on ONE traveller, the current one: the traveller that is selected (or whose body or held tool is), remembered while
# something else is selected (a light, the camera). The Your traveller panel lists them when there is more than one.
_CURRENT = {"name": ""}


def travellers():
    return [o for o in bpy.data.objects if o.type == "ARMATURE" and o.get("harmonious_traveller")]


def traveller_of(o):
    """The traveller an object is, or belongs to (its body, a tool in its hand); None for anything else."""
    for _ in range(8):
        if o is None:
            return None
        if o.type == "ARMATURE" and o.get("harmonious_traveller"):
            return o
        o = o.find_armature() if o.type == "MESH" and o.find_armature() is not None else o.parent
    return None


def find_traveller():
    """The traveller the tools work on: the selected one, else the one last worked on, else the first imported; in a
    file without one, the selected or only armature."""
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    tagged = [o for o in arms if o.get("harmonious_traveller")]
    if tagged:
        try:
            mine = traveller_of(bpy.context.view_layer.objects.active)
        except (AttributeError, ReferenceError):
            mine = None
        if mine is not None:
            _CURRENT["name"] = mine.name
            return mine
        for o in tagged:
            if o.name == _CURRENT["name"]:
                return o
        return tagged[0]
    act = bpy.context.view_layer.objects.active
    if act is not None and act.type == "ARMATURE":
        return act
    return arms[0] if len(arms) == 1 else None


def tidy_skeleton(arm, meshes):
    """Plain stick bones, and the game's helper joints (cameras, effects, attach points: bones that move no part of
    the body) in a hidden bone collection, so only the bones that pose the traveller show."""
    for pb in arm.pose.bones:
        pb.custom_shape = None
    arm.data.display_type = "STICK"
    used = set()
    for m in meshes:
        names = {g.index: g.name for g in m.vertex_groups}
        for v in m.data.vertices:
            for g in v.groups:
                if g.weight > 0.001:
                    used.add(names.get(g.group))
    if not used or not hasattr(arm.data, "collections"):
        return
    body = arm.data.collections.new("Body")
    helpers = arm.data.collections.new("Helpers")
    for b in arm.data.bones:
        # a bone that moves nothing itself but has bones under it that do (the hips, the spine) is part of the body too
        moves = b.name in used or any(c.name in used for c in b.children_recursive)
        (body if moves else helpers).assign(b)
    helpers.is_visible = False
    for b in arm.data.bones:   # every stick hidden: click a part of the body to show the one that moves it
        set_hidden(arm, b, True)


# Blender 5 keeps a bone's selection and visibility in Pose mode on the pose bone; Blender 4 on the bone.
def set_hidden(arm, b, hide):
    pb = arm.pose.bones.get(b.name)
    if pb is not None and hasattr(pb, "hide"):
        pb.hide = hide
    b.hide = hide


def is_hidden(arm, b):
    pb = arm.pose.bones.get(b.name)
    return pb.hide if pb is not None and hasattr(pb, "hide") else b.hide


def set_selected(arm, b, on):
    pb = arm.pose.bones.get(b.name)
    if pb is not None and hasattr(pb, "select"):
        pb.select = on
    else:
        b.select = b.select_head = b.select_tail = on


def is_selected(arm, b):
    pb = arm.pose.bones.get(b.name)
    return pb.select if pb is not None and hasattr(pb, "select") else b.select


def free_bone(pb):
    """The bone that carries the whole traveller (ROOT, or the top of the skeleton): the only one that moves."""
    return pb.parent is None or pb.name == "ROOT" or (pb.parent is not None and pb.parent.parent is None and pb.parent.name == "Trajectory")


def apply_keep_shape(arm):
    """Keep the body's proportions (owner, 2026-11-10: moving an arm stretched it): every bone only turns, its
    length and size stay; the root still moves the whole traveller. Off: bones move and scale freely."""
    on = bool(getattr(arm, "harmonious_keep_shape", True))
    for pb in arm.pose.bones:
        if is_handle(pb.name):
            continue
        lock = on and not free_bone(pb)
        pb.lock_location = (lock, lock, lock)
        pb.lock_scale = (on, on, on)
        if lock:
            pb.location = (0.0, 0.0, 0.0)
        if on:
            pb.scale = (1.0, 1.0, 1.0)


# ---------------------------------------------------------------- fingers and natural joints (owner, 2026-11-12)
# The traveller's hand has two fingers on one chain of joints (hand_03, the game moves them together) and a thumb
# (hand_05). split_fingers gives the second finger its own joints (hand_03b), so each can be posed. Natural joints:
# fingers, elbows and knees only bend the way a real one does (Euler rotation with the other two axes locked), and
# every bone turns at its own joint.
SEGMENTS = ("01", "02", "03")


def _world_verts(arm, meshes, group):
    out = []
    for m in meshes:
        g = m.vertex_groups.get(group)
        if g is None:
            continue
        mw = m.matrix_world
        for v in m.data.vertices:
            for e in v.groups:
                if e.group == g.index and e.weight > 0.001:
                    out.append((m, v.index, e.weight, mw @ v.co))
    return out


def finger_axis(arm, meshes, side):
    """The line across the hand from one finger to the other (the fingers bend round it), in world space, from the
    spread of the first finger joint's vertices across the finger."""
    import mathutils
    b = arm.data.bones.get("%s_hand_03_01" % side)
    if b is None:
        return None
    W = arm.matrix_world
    head, tail = W @ b.head_local, W @ b.tail_local
    d = (tail - head).normalized()
    pts = [p for _, _, w, p in _world_verts(arm, meshes, b.name) if w > 0.5]
    if len(pts) < 20:
        return None
    flat = [(p - head) - d * (p - head).dot(d) for p in pts]
    c = sum(flat, mathutils.Vector()) / len(flat)
    cov = mathutils.Matrix(((0.0,) * 3,) * 3)
    for q in flat:
        q = q - c
        for i in range(3):
            for j in range(3):
                cov[i][j] += q[i] * q[j]
    v = mathutils.Vector((1, 0.3, 0.2))   # the strongest direction, by power iteration
    for _ in range(40):
        v = (cov @ v)
        if v.length < 1e-12:
            return None
        v.normalize()
    return v


def _split_line(values):
    """Where one finger ends and the other begins across the hand: the middle between the two groups of positions
    (two-means), not the joint, which sits nearer one finger (owner 2026-11-13: a sliver of the inner finger moved
    with the outer one)."""
    vals = sorted(values)
    if len(vals) < 2:
        return 0.0
    lo, hi = vals[0], vals[-1]
    cut = (lo + hi) / 2
    for _ in range(30):
        a = [v for v in vals if v <= cut]
        b = [v for v in vals if v > cut]
        if not a or not b:
            break
        new = (sum(a) / len(a) + sum(b) / len(b)) / 2
        if abs(new - cut) < 1e-7:
            break
        cut = new
    return cut


def _finger_sides(meshes, names, head, L):
    """Which finger each vertex of the 03 chain belongs to (True: the + side of L). Decided per piece of mesh, so a
    finger segment is never cut in two (owner 2026-11-12: fingers stretched where a piece was split down the middle);
    only a big piece that really spans both fingers (one joined glove) is split vertex by vertex."""
    side = {}
    pieces = []
    for m in meshes:
        idx = {m.vertex_groups[n].index for n in names if m.vertex_groups.get(n) is not None}
        if not idx:
            continue
        mw = m.matrix_world
        S = {}
        for v in m.data.vertices:
            w = sum(e.weight for e in v.groups if e.group in idx)
            if w > 0.001:
                S[v.index] = ((mw @ v.co) - head).dot(L)
        if not S:
            continue
        adj = {i: [] for i in S}
        for e in m.data.edges:
            a, b = e.vertices
            if a in S and b in S:
                adj[a].append(b)
                adj[b].append(a)
        seen = set()
        for i in S:
            if i in seen:
                continue
            stack, comp = [i], []
            seen.add(i)
            while stack:
                x = stack.pop()
                comp.append(x)
                for y in adj[x]:
                    if y not in seen:
                        seen.add(y)
                        stack.append(y)
            pieces.append((m.name, comp, S))
    cut = _split_line([S[x] for _, comp, S in pieces for x in comp])
    for name, comp, S in pieces:
        pos = sum(1 for x in comp if S[x] > cut)
        # a small piece across both fingers is the knuckle's pin, on the hinge line: whole, it stays put either way
        if len(comp) > 300 and min(pos, len(comp) - pos) > 0.35 * len(comp):
            for x in comp:
                side[(name, x)] = S[x] > cut
        else:
            plus = sum(S[x] for x in comp) / len(comp) > cut
            for x in comp:
                side[(name, x)] = plus
    return side


def split_fingers(context, arm, meshes):
    """Give each hand's second finger its own joints; returns how many hands were split."""
    import mathutils
    done = 0
    W = arm.matrix_world
    Wi3 = W.inverted().to_3x3()
    plans = []
    for side in ("l", "r"):
        names = ["%s_hand_03_%s" % (side, k) for k in SEGMENTS]
        if not all(n in arm.data.bones for n in names) or ("%s_hand_03b_01" % side) in arm.data.bones:
            continue
        # only gloves whose two fingers both hang on the game's middle finger (a five-fingered hand has its own)
        if any(_world_verts(arm, meshes, "%s_hand_%s_01" % (side, c)) for c in ("01", "02", "04")):
            continue
        L = finger_axis(arm, meshes, side)
        if L is None:
            continue
        thumb = arm.data.bones.get("%s_hand_05_01" % side)
        moves = []
        ok = True
        sides = _finger_sides(meshes, names, W @ arm.data.bones[names[0]].head_local, L)
        for n in names:
            b = arm.data.bones[n]
            head = W @ b.head_local
            vs = _world_verts(arm, meshes, n)
            plus = [x for x in vs if sides.get((x[0].name, x[1]), (x[3] - head).dot(L) > 0)]
            minus = [x for x in vs if not sides.get((x[0].name, x[1]), (x[3] - head).dot(L) > 0)]
            if len(plus) < 0.2 * len(vs) or len(minus) < 0.2 * len(vs):
                ok = False
                break
            off = lambda xs: sum((x[3] - head).dot(L) for x in xs) / len(xs)
            moves.append((n, plus, minus, off(plus), off(minus)))
        if not ok:
            continue
        # the finger nearer the thumb keeps the game's joints; the other gets the new ones
        if thumb is not None:
            t = W @ thumb.head_local
            h0 = W @ arm.data.bones[names[0]].head_local
            if (t - h0).dot(L) > 0:
                L = -L
                moves = [(n, mi, pl, -om, -op) for n, pl, mi, op, om in moves]
        plans.append((side, L, moves))
    if not plans:
        return 0
    # the weights: the second finger's vertices move to the new joints
    for side, L, moves in plans:
        for n, plus, minus, op, om in moves:
            nb = n.replace("_03_", "_03b_")
            for m in {x[0] for x in plus}:
                if m.vertex_groups.get(nb) is None:
                    m.vertex_groups.new(name=nb)
            for m, vi, w, _ in plus:
                m.vertex_groups[nb].add([vi], w, "REPLACE")
                m.vertex_groups[n].remove([vi])
    # the joints: a copy of the chain beside the second finger, the game's one moved into the first
    prev_active = context.view_layer.objects.active
    context.view_layer.objects.active = arm
    mode = context.mode
    if mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    for side, L, moves in plans:
        La = Wi3 @ L
        prev = None
        for n, plus, minus, op, om in moves:
            src = eb[n]
            nb = eb.new(n.replace("_03_", "_03b_"))
            nb.head, nb.tail, nb.roll = src.head.copy(), src.tail.copy(), src.roll
            nb.parent = prev if prev is not None else src.parent
            nb.use_connect = False
            nb.head += La * op
            nb.tail += La * op
            src.head += La * om
            src.tail += La * om
            nb.use_deform = True
            prev = nb
        arm[("harmonious_finger_axis_%s" % side)] = tuple(L)
        done += 1
    bpy.ops.object.mode_set(mode="OBJECT")
    if hasattr(arm.data, "collections") and arm.data.collections.get("Body") is not None:
        for side, L, moves in plans:
            for n, *_ in moves:
                b = arm.data.bones.get(n.replace("_03_", "_03b_"))
                if b is not None:
                    arm.data.collections["Body"].assign(b)
                    set_hidden(arm, b, True)
    context.view_layer.objects.active = prev_active or arm
    return done


FINGER_CHAINS = ("01", "02", "03", "03b", "04")   # the game's hands: 01-04 fingers, 05 the thumb; 03b is our split


def _bone_dir(arm, name):
    """A finger bone's direction at rest (world): to the next joint of its chain, or its parent's for the last one."""
    W = arm.matrix_world
    bones = arm.data.bones
    chain, k = name.rsplit("_", 1)
    i = SEGMENTS.index(k) if k in SEGMENTS else 0
    pairs = [(SEGMENTS[i], SEGMENTS[i + 1])] if i + 1 < len(SEGMENTS) else []
    pairs.append((SEGMENTS[i - 1], SEGMENTS[i]) if i > 0 else (SEGMENTS[0], SEGMENTS[1]))
    for x, y in pairs:
        p, q = bones.get("%s_%s" % (chain, x)), bones.get("%s_%s" % (chain, y))
        if p is not None and q is not None and (q.head_local - p.head_local).length > 1e-5:
            return ((W @ q.head_local) - (W @ p.head_local)).normalized()
    b = bones[name]
    return ((W @ b.tail_local) - (W @ b.head_local)).normalized()


def hand_frame(arm, side):
    """The hand at rest, in world space: the way the fingers point (d), across the knuckles (a), the palm's normal (n,
    the side fingers curl to) and the finger chains from the thumb outwards. Works for every hand the game has: the
    five-fingered ones (01-04 and the thumb 05), three-fingered gloves (03, split into 03 and 03b) and hands without
    some fingers."""
    import mathutils
    W = arm.matrix_world
    bones = arm.data.bones
    moving = {b.name for b in body_bones(arm)}
    have = [c for c in FINGER_CHAINS if ("%s_hand_%s_01" % (side, c)) in bones]
    chains = [c for c in have if ("%s_hand_%s_01" % (side, c)) in moving] or have
    wrist = bones.get("%s_arm_Wrist" % side)
    if not chains or wrist is None:
        return None
    heads = {c: W @ bones["%s_hand_%s_01" % (side, c)].head_local for c in chains}
    d = sum((_bone_dir(arm, "%s_hand_%s_01" % (side, c)) for c in chains), mathutils.Vector())
    d = d.normalized() if d.length > 1e-6 else ((W @ wrist.tail_local) - (W @ wrist.head_local)).normalized()
    L = arm.get("harmonious_finger_axis_%s" % side)
    if L:
        a = mathutils.Vector(L)
    else:
        spread = [c for c in have if c != "03b"]
        if len(spread) >= 2:
            a = (W @ bones["%s_hand_%s_01" % (side, spread[0])].head_local) - (W @ bones["%s_hand_%s_01" % (side, spread[-1])].head_local)
        else:
            a = finger_axis(arm, traveller_meshes(arm), side) or mathutils.Vector((1, 0, 0))
    a = (a - d * a.dot(d))
    if a.length < 1e-6:
        return None
    a.normalize()
    n = a.cross(d).normalized()
    thumb = bones.get("%s_hand_05_03" % side) or bones.get("%s_hand_05_02" % side) or bones.get("%s_hand_05_01" % side)
    centre = sum(heads.values(), mathutils.Vector()) / len(heads)
    if thumb is not None and ((W @ thumb.head_local) - centre).dot(n) < 0:
        n = -n   # the palm is on the thumb's side, which is where the fingers curl to
    if thumb is not None:
        t = W @ thumb.head_local
        chains.sort(key=lambda c: (heads[c] - t).length)
    return {"d": d, "a": a, "n": n, "chains": chains, "thumb": thumb is not None}


def finger_hinges(arm):
    """{finger or thumb bone: world axis it bends round}: across the bone, so it curls towards the palm when turned
    the positive way round it (owner 2026-11-13: every finger and the thumb, on every kind of hand)."""
    out = {}
    for side in ("l", "r"):
        f = hand_frame(arm, side)
        if f is None:
            continue
        W = arm.matrix_world
        bones = arm.data.bones
        knuckles = [W @ bones["%s_hand_%s_01" % (side, c)].head_local for c in f["chains"]]
        centre = sum(knuckles[1:], knuckles[0].copy()) / len(knuckles)
        for chain in list(f["chains"]) + ["05"]:
            for k in SEGMENTS:
                n = "%s_hand_%s_%s" % (side, chain, k)
                if n not in bones:
                    continue
                d = _bone_dir(arm, n)
                if chain == "05":
                    # the thumb folds across, towards the fingers (it sticks out from the palm, so it can't use the
                    # palm's normal like the fingers do)
                    to = centre - (W @ bones[n].head_local)
                    to = to - d * to.dot(d)
                    axis = d.cross(to) if to.length > 1e-5 else d.cross(f["n"])
                else:
                    axis = d.cross(f["n"])
                if axis.length > 1e-4 and (chain == "05" or axis.length > 0.2):
                    out[n] = axis.normalized()
    return out


def hinge_axes(arm):
    """World hinge axis for each bone that bends one way only: fingers and thumbs, elbows and knees."""
    out = dict(finger_hinges(arm))
    W = arm.matrix_world
    b = arm.data.bones
    try:
        fwd, left, up = body_frame(arm)
    except Exception:
        return out
    for side in ("l", "r"):
        for joint, end in (("%s_arm_Elbow" % side, "%s_arm_Wrist" % side), ("%s_leg_Knee" % side, "%s_leg_Ankle" % side)):
            if joint in b and end in b:
                d = (W @ b[end].head_local) - (W @ b[joint].head_local)
                a = d.cross(fwd)
                if a.length > 1e-6:
                    out[joint] = a.normalized()
    return out


# Every other joint turns as far as a real one does (owner 2026-11-12: with elbows and knees locked to one axis the
# limbs were too stiff): a Limit Rotation constraint per bone, in the bone's own space. The traveller's bones lie
# along their local X, so X is the twist; the bend ("flex") axis is the one nearest the line across the body (or across
# the hand for the wrist), the last one is side to side. Degrees: (flex, side, twist); a flex range is turned round
# when the bone bends the other way, so it always bends forwards (back for knees). None leaves an axis free.
NATURAL = "Harmonious natural"
JOINT_LIMITS = (
    # the waist (owner 2026-11-14: "very limited"): a click picks ONE spine bone, so each one alone can bend as far as
    # a person's whole waist does (touch the toes, lean back, side bends, turn to look behind); together they go further
    (r"spine_01", (-35, 95), (-40, 40), (-60, 60), "fwd"),
    (r"spine_02", (-30, 70), (-35, 35), (-50, 50), "fwd"),
    (r"spine_Top", (-25, 50), (-30, 30), (-45, 45), "fwd"),
    (r"neck_01_0[12]", (-60, 60), (-40, 40), (-75, 75), "fwd"),   # 1.37: -60 to look up at the sky
    (r"head_Top", (-20, 20), (-15, 15), (-20, 20), None),
    (r"[lr]_arm_Clavicle", (-30, 35), (-30, 45), (-15, 15), None, "up"),   # 1.37: shrugs 45 up for arms held high
    (r"[lr]_arm_Shoulder", None, None, (-110, 110), None),
    (r"[lr]_arm_Elbow", (0, 155), (-8, 8), (-95, 95), "fwd"),
    (r"[lr]_arm_Wrist", (-85, 85), (-40, 40), (-20, 20), None),
    # 1.37: 70 out (wide stances, kicks), 30 in; 1.42.3: the thigh turns 100 on its own axis (sitting cross-legged)
    (r"[lr]_leg_Hip", (-30, 135), (-30, 70), (-100, 100), "fwd", "out"),
    (r"[lr]_leg_Knee", (0, 150), (-10, 10), (-25, 25), "back"),
    (r"[lr]_leg_Ankle", (-45, 45), (-30, 30), (-30, 30), None),
    (r"[lr]_leg_Ball", (-40, 65), (-5, 5), (-5, 5), "up"),   # 1.37: toes bend 65 up (kneeling, crouching, running)
)


def joint_limits(arm):
    """{bone: [(lo, hi) per local axis X, Y, Z in radians or None, Euler order]} for the joints in JOINT_LIMITS."""
    import math
    import re
    import mathutils
    try:
        fwd, left, up = body_frame(arm)
    except Exception:
        return {}
    W3 = arm.matrix_world.to_3x3()
    out = {}
    for b in arm.data.bones:
        name = b.name.rsplit(":", 1)[-1]
        spec = next((j for j in JOINT_LIMITS if re.fullmatch(j[0], name)), None)
        if spec is None:
            continue
        _, flex, side, twist, toward = spec[:5]
        side_toward = spec[5] if len(spec) > 5 else None
        R = W3 @ b.matrix_local.to_3x3()
        axes = [R.col[i].normalized() for i in range(3)]
        along = axes[0]
        if name.endswith("Wrist"):
            L = arm.get("harmonious_finger_axis_%s" % name[0])
            across = mathutils.Vector(L) if L else left
        else:
            across = along.cross(fwd)
            if across.length < 0.3:   # a bone along the forward line (the foot): its bend is across the body
                across = left.copy()
        across.normalize()
        fi = max((1, 2), key=lambda i: abs(axes[i].dot(across)))
        si = 3 - fi
        if flex is not None and toward is not None:
            # the limb's line, from this joint to the next one (on the right side the bones' X points back up the
            # limb, and a Blender bone's tail lies along its Y, not the limb)
            kid = next((c for c in b.children if (c.head_local - b.head_local).length > 1e-4), None)
            line = ((arm.matrix_world @ kid.head_local) - (arm.matrix_world @ b.head_local)) if kid else along
            want = {"fwd": fwd, "back": -fwd, "up": up}[toward]
            turned = mathutils.Matrix.Rotation(0.5, 3, axes[fi]) @ line
            if (turned - line).dot(want) < 0:
                flex = (-flex[1], -flex[0])
        if side is not None and side_toward is not None:
            # the larger end of the side range swings the limb that way: "out" away from the body (the hip opens
            # more than it crosses), "up" (the clavicle shrugs higher than it drops)
            out_dir = up
            if side_toward == "out":
                pair = {"l": "r", "r": "l"}.get(name[0])
                other = arm.data.bones.get(b.name[:len(b.name) - len(name)] + pair + name[1:]) if pair else None
                out_dir = ((arm.matrix_world @ b.head_local) - (arm.matrix_world @ other.head_local)) if other else None
            if out_dir is not None:
                kid = next((c for c in b.children if (c.head_local - b.head_local).length > 1e-4), None)
                line = ((arm.matrix_world @ kid.head_local) - (arm.matrix_world @ b.head_local)) if kid else along
                turned = mathutils.Matrix.Rotation(0.5, 3, axes[si]) @ line
                if (turned - line).dot(out_dir) < 0:
                    side = (-side[1], -side[0])
        # the order the turn is read in: the twist along the bone first, then the side swing, then the bend (Blender's
        # "XZY" for the hip). Read X, Y, Z instead, a thigh lifted forward and opened out came out as flex 146 and side
        # -105 on one leg and twist 157 on the other (the same turn, mirrored), so the ranges threw the legs about and
        # sitting cross-legged couldn't be posed (a player, 2026-12-08)
        order = "X" + "XYZ"[si] + "XYZ"[fi] if flex is not None else "XYZ"
        lim = [None, None, None, order]
        for i, r in ((0, twist), (fi, flex), (si, side)):
            if r is not None:
                lim[i] = (math.radians(r[0]), math.radians(r[1]))
        out[b.name] = lim
    return out


def natural_mute(arm, mute):
    """Poses are worked out with the limits off; apply_natural puts them back."""
    for pb in arm.pose.bones:
        c = pb.constraints.get(NATURAL)
        if c is not None:
            c.mute = mute


def apply_natural(arm):
    """Natural joints on: fingers bend round one axis only (Euler, the other two locked; the knuckles and the thumb's
    base also swing sideways a little), every other joint turns within a person's range (JOINT_LIMITS). Off: free
    again."""
    import re
    on = bool(getattr(arm, "harmonious_natural", True))
    W3i = arm.matrix_world.inverted().to_3x3()
    hinges = finger_hinges(arm) if on else {}
    limits = joint_limits(arm) if on else {}
    # with Move hands and feet on, the IK carries the limbs (its own limits) and the wrist/ankle copies the handle's
    # turn; a joint it leaves past its range stays free after (FREE_JOINT). Keeping the wrist's range on after the
    # copy didn't work: Blender reads the copied turn as other Euler angles and clamped wrists that were in range.
    reach_bones = {n for limb in reach_limbs(arm) for n in limb[:3]} if reach_on(arm) else set()
    for pb in arm.pose.bones:
        c = pb.constraints.get(NATURAL)
        lim = limits.get(pb.name)
        if lim is None:
            if c is not None:
                pb.constraints.remove(c)
        else:
            if c is None:
                c = pb.constraints.new("LIMIT_ROTATION")
                c.name = NATURAL
            c.owner_space = "LOCAL"
            c.mute = pb.name in reach_bones or bool(pb.get(FREE_JOINT))
            order = lim[3] if len(lim) > 3 else "XYZ"
            if hasattr(c, "euler_order"):
                c.euler_order = order
            if hasattr(c, "use_legacy_behavior"):
                c.use_legacy_behavior = False
            c.use_transform_limit = True
            for k, r in zip("xyz", lim[:3]):
                setattr(c, "use_limit_" + k, r is not None)
                if r is not None:
                    setattr(c, "min_" + k, r[0])
                    setattr(c, "max_" + k, r[1])
            if pb.rotation_mode != order:
                pb.rotation_mode = order   # converts the rotation; R then stops at the limits too
        a = hinges.get(pb.name)
        if a is None:
            if "harmonious_hinge" in pb:
                pb.lock_rotation = (False, False, False)
                del pb["harmonious_hinge"]
                if "harmonious_curl" in pb:
                    del pb["harmonious_curl"]
            if lim is None and pb.rotation_mode != "QUATERNION" and (not on or "harmonious_limited" in pb):
                pb.rotation_mode = "QUATERNION"
            if lim is None and "harmonious_limited" in pb:
                del pb["harmonious_limited"]
            elif lim is not None:
                pb["harmonious_limited"] = 1
            continue
        local = pb.bone.matrix_local.to_3x3().transposed() @ (W3i @ a)
        local.normalize()
        idx = max(range(3), key=lambda i: abs(local[i]))
        if abs(local[idx]) < 0.7:
            continue
        if pb.rotation_mode != "XYZ":
            pb.rotation_mode = "XYZ"
        pb.lock_rotation = tuple(i != idx for i in range(3))
        pb["harmonious_hinge"] = idx
        pb["harmonious_curl"] = 1 if local[idx] > 0 else -1   # turning this way curls it towards the palm
        # a finger curls in about as far as a fist and bends back a little; the knuckles also spread a little and the
        # thumb's base swings across the palm (owner 2026-11-14: hands felt stiff, and fingers folded back 170°):
        # those open the sideways axis within a range and lock only the twist
        name = pb.name.rsplit(":", 1)[-1]
        m = re.fullmatch(r"[lr]_hand_(0\d)b?_(0\d)", name)
        spread = 0
        if m:
            thumb, seg = m.group(1) == "05", m.group(2)
            curl_in, back = (70, 35) if thumb and seg == "01" else (90, 20) if thumb else (100, 30) if seg == "01" else (110, 12)
            sgn = pb["harmonious_curl"]
            lo, hi = (-back, curl_in) if sgn > 0 else (-curl_in, back)
            if seg == "01":
                spread = 40 if thumb else 18
            sp = None
            if spread:
                child = pb.bone.children[0] if pb.bone.children else None
                d = (child.head_local - pb.bone.head_local) if child else (pb.bone.tail_local - pb.bone.head_local)
                dl = pb.bone.matrix_local.to_3x3().transposed() @ d
                tw = max((i for i in range(3) if i != idx), key=lambda i: abs(dl[i]) if dl.length else (i == 1))
                sp = 3 - idx - tw
                pb.lock_rotation = tuple(i == tw for i in range(3))
            c = pb.constraints.new("LIMIT_ROTATION")
            c.name = NATURAL
            c.owner_space = "LOCAL"
            if hasattr(c, "euler_order"):
                c.euler_order = "XYZ"
            if hasattr(c, "use_legacy_behavior"):
                c.use_legacy_behavior = False
            c.use_transform_limit = True
            for i, k in enumerate("xyz"):
                setattr(c, "use_limit_" + k, i == idx or i == sp)
            setattr(c, "min_" + "xyz"[idx], math.radians(lo))
            setattr(c, "max_" + "xyz"[idx], math.radians(hi))
            if sp is not None:
                setattr(c, "min_" + "xyz"[sp], -math.radians(spread))
                setattr(c, "max_" + "xyz"[sp], math.radians(spread))

def natural_changed(self, context):
    if self.type == "ARMATURE":
        apply_natural(self)


def curl_sign(arm, pb):
    """Which way round the hinge curls the finger in (towards the palm)."""
    if pb.get("harmonious_hinge") is None:
        return 0
    return int(pb.get("harmonious_curl", 1))


CURL = {"01": 70, "02": 85, "03": 60}   # degrees for a closed fist
CURL_THUMB = {"01": 30, "02": 30, "03": 25}


def finger_bones(arm, side, chain=None):
    """The hinged finger and thumb bones of one hand (chain: one finger's, "05" the thumb)."""
    pre = "%s_hand_" % side
    return [pb for pb in arm.pose.bones if pb.name.startswith(pre) and "harmonious_hinge" in pb
            and (chain is None or pb.name.rsplit("_", 1)[0] == pre + chain)]


def curl_bone(arm, pb, amount):
    import math
    k = pb.name.rsplit("_", 1)[1]
    table = CURL_THUMB if "_hand_05_" in pb.name else CURL
    e = list(pb.rotation_euler)
    e[pb["harmonious_hinge"]] = curl_sign(arm, pb) * math.radians(table.get(k, 60)) * amount
    pb.rotation_euler = e


def set_curl(arm, side, amount, thumb=None, keep=()):
    """Curl one hand's fingers and thumb: 0 open, 1 a fist (thumb: its own amount; keep: chains left as they are)."""
    n = 0
    for pb in finger_bones(arm, side):
        chain = pb.name[len(side) + 6:].rsplit("_", 1)[0]
        if chain in keep:
            continue
        curl_bone(arm, pb, amount if chain != "05" or thumb is None else thumb)
        n += 1
    return n


def curl_changed(side):
    """The hand sliders. Each traveller has its own (Object.harmonious_curl_*, shown in the panel: owner 2026-11-23,
    a second traveller showed the first one's values); the scene's sliders stay for scripts and move the current one."""
    def update(self, context):
        arm = self if isinstance(self, bpy.types.Object) else find_traveller()
        if arm is not None and arm.type == "ARMATURE":
            if not any("harmonious_hinge" in pb for pb in arm.pose.bones):
                apply_natural(arm)
            set_curl(arm, side, getattr(self, "harmonious_curl_" + side))
    return update


def follow_fingers(arm, keep=()):
    """The second finger takes the first one's pose (ready-made and older saved poses only know the game's joints)."""
    for pb in arm.pose.bones:
        if "_hand_03b_" in pb.name and pb.name not in keep:
            src = arm.pose.bones.get(pb.name.replace("_03b_", "_03_"))
            if src is not None:
                pb.matrix_basis = src.matrix_basis.copy()


def keep_shape_changed(self, context):
    if self.type == "ARMATURE":
        apply_keep_shape(self)


def body_bones(arm):
    coll = arm.data.collections.get("Body") if hasattr(arm.data, "collections") else None
    return [b for b in arm.data.bones if coll is None or coll in b.collections.values()] if coll else list(arm.data.bones)


def traveller_meshes(arm):
    return [o for o in bpy.data.objects if o.type == "MESH" and o.find_armature() == arm]


# ---------------------------------------------------------------- outfit pieces (owner 2026-12-06: "Can I hide parts?").
# DryDock sends each outfit slot as its own object ("<name> Backpack"); a piece hidden here is hidden in Blender only
# (the view and Blender's renders): poses sent to DryDock and 3D prints always take every piece, and nothing goes to
# the game.
PIECE_ORDER = ("Head", "Torso", "Chest", "Gloves", "Legs", "Boots", "Backpack", "Cape", "Body")


def _piece_of(name):
    import re
    last = re.sub(r"\.\d+$", "", name).rsplit(" ", 1)[-1]
    return last if last in PIECE_ORDER else "Body"


def traveller_pieces(arm):
    """[(piece, object)] in the outfit's order; a traveller imported before 1.38 is one "Body"."""
    out = [(o.get("harmonious_piece") or _piece_of(o.name), o) for o in traveller_meshes(arm)]
    out.sort(key=lambda x: (PIECE_ORDER.index(x[0]) if x[0] in PIECE_ORDER else len(PIECE_ORDER), x[1].name))
    return out


def piece_hidden(o):
    try:
        return o.hide_get() or o.hide_render
    except RuntimeError:   # not in this view layer
        return o.hide_render


def set_piece_hidden(o, hide):
    try:
        o.hide_set(hide)
    except RuntimeError:
        pass
    o.hide_render = hide


class all_pieces_shown:
    """Every piece shown for a moment (an export or a print), hidden ones hidden again after."""

    def __init__(self, arm):
        self.hidden = [o for _, o in traveller_pieces(arm)] if arm is not None else []
        self.hidden = [o for o in self.hidden if piece_hidden(o)]

    def __enter__(self):
        for o in self.hidden:
            set_piece_hidden(o, False)
        if self.hidden:
            bpy.context.view_layer.update()
        return self

    def __exit__(self, *exc):
        for o in self.hidden:
            set_piece_hidden(o, True)
        return False


class HARMONIOUS_OT_piece(bpy.types.Operator):
    bl_idname = "harmonious.piece"
    bl_label = "Show or hide a part"
    bl_description = ("Show or hide this part of the outfit in Blender (the view and pictures rendered here). "
                      "3D prints and poses sent to DryDock always have every part")
    bl_options = {"REGISTER", "UNDO"}
    piece: bpy.props.StringProperty(default="")

    @classmethod
    def poll(cls, context):
        return find_traveller() is not None

    def execute(self, context):
        arm = find_traveller()
        objs = [o for p, o in traveller_pieces(arm) if self.piece in ("", p)]
        if not objs:
            return {"CANCELLED"}
        hide = False if self.piece == "" else not all(piece_hidden(o) for o in objs)
        for o in objs:
            set_piece_hidden(o, hide)
        redraw()
        return {"FINISHED"}


def bone_at(arm, obj, face, location):
    """The bone that moves the part of the body under a click: the face's vertices, nearest ones counting most,
    voting with their weights."""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        if face < 0 or face >= len(me.polygons):
            return None
        local = obj.matrix_world.inverted() @ location
        verts = list(me.polygons[face].vertices)
        names = {g.index: g.name for g in obj.vertex_groups}
        bones = {b.name for b in body_bones(arm)}
        votes = {}
        for v in verts:
            near = 1.0 / (0.002 + (me.vertices[v].co - local).length)
            for g in obj.data.vertices[v].groups:
                n = names.get(g.group)
                if n in bones and g.weight > 0.001:
                    votes[n] = votes.get(n, 0.0) + g.weight * near
        if not votes:
            return None
        # at a joint the skin belongs to both bones (owner 2026-12-06, a player: "the selector does NOT like
        # elbows"): of the bones with a real share of the click, the one whose own joint is nearest is the one that
        # bends there (an elbow picks the forearm, a knee the shin, a wrist the hand)
        top = max(votes.values())
        near = [n for n, v in votes.items() if v >= 0.3 * top and n in arm.pose.bones]
        if len(near) > 1:
            W = arm.matrix_world
            return min(near, key=lambda n: ((W @ arm.pose.bones[n].head) - location).length)
        return max(votes, key=votes.get)
    finally:
        ev.to_mesh_clear()


# Joints the game skins a part to but that sit at the part's far end: the head's joint is at the top of the head, so
# turning it swings the head round its crown (owner, 2026-11-10). Clicking such a part picks the joint it hangs from.
PIVOT_FROM_PARENT = ("head_Top",)


def pivot_bone(arm, name):
    name = _reach_pick(arm, name)
    b = arm.data.bones.get(name) if name else None
    if b is not None and b.parent is not None and any(name == n or name.endswith("_" + n) for n in PIVOT_FROM_PARENT):
        return b.parent.name
    return name


def show_bone(arm, name, extend=False):
    """Show and select one bone (keeping the others shown with extend); None hides every stick."""
    name = pivot_bone(arm, name)
    body = {x.name for x in body_bones(arm)}
    for b in arm.data.bones:
        keep = extend and not is_hidden(arm, b) and is_selected(arm, b)
        if b.name == name:
            set_hidden(arm, b, False)
            set_selected(arm, b, True)
        elif not keep:
            set_selected(arm, b, False)
            if b.name in body:
                set_hidden(arm, b, True)
    if name:
        arm.data.bones.active = arm.data.bones[name]


# ---------------------------------------------------------------- move hands and feet (owner 2026-11-14)
# "The Move tool does the same as Rotate": every joint only turns (Keep the body's proportions), so G had nothing to
# move. With Move hands and feet on, each hand and foot gets a handle ("IK r hand"…) and each elbow and knee a guide
# ("Bend r elbow"…): clicking a hand picks its handle, G drags it and the arm bends to follow (IK, two joints); clicking
# an elbow, knee, upper arm or thigh picks its guide, which steers which way it bends. Off bakes the pose into the
# joints and takes the handles away. Poses, saving and Reset pose work either way.
REACH = (("r", "arm", "Shoulder", "Elbow", "Wrist", "hand", "elbow"), ("l", "arm", "Shoulder", "Elbow", "Wrist", "hand", "elbow"),
         ("r", "leg", "Hip", "Knee", "Ankle", "foot", "knee"), ("l", "leg", "Hip", "Knee", "Ankle", "foot", "knee"))
REACH_IK, REACH_ROT = "Harmonious reach", "Harmonious reach turn"
# A joint that Move hands and feet left outside its natural range (the IK's limits are measured another way than the
# joint ranges, so a bend the IK allowed can be past them) keeps its range off until the next pose or Reset pose,
# so switching the handles off never moves the traveller (a player 2026-12-08: "the body part jumps slightly").
FREE_JOINT = "harmonious_free"


def clear_free_joints(arm):
    for pb in arm.pose.bones:
        if FREE_JOINT in pb:
            del pb[FREE_JOINT]


def reach_limbs(arm):
    """(upper, mid, end, handle, guide) bone names for each limb this traveller has."""
    out = []
    for s, limb, a, b, c, what, joint in REACH:
        names = ("%s_%s_%s" % (s, limb, a), "%s_%s_%s" % (s, limb, b), "%s_%s_%s" % (s, limb, c))
        if all(arm.data.bones.get(n) for n in names):
            out.append(names + ("IK %s %s" % (s, what), "Bend %s %s" % (s, joint)))
    return out


def is_handle(name):
    return name.startswith("IK ") or name.startswith("Bend ")


def reach_on(arm):
    return any(c.name == REACH_IK for pb in arm.pose.bones for c in pb.constraints)


def _reach_pick(arm, name):
    """With the handles on: the handle or guide that moves the part that was clicked."""
    if not name or not reach_on(arm):
        return name
    for up, mid, end, handle, guide in reach_limbs(arm):
        if name == end or (end.endswith("Ankle") and name.startswith(end[:-5]) and name[len(end) - 5:] in ("Ball", "Toe")):
            return handle
        if name in (up, mid):
            return guide
    return name


def _set_visual(arm, pb, m):
    pb.matrix = m
    bpy.context.view_layer.update()


def set_reach(arm, on):
    """Turns the hand and foot handles on or off without the pose moving."""
    import mathutils
    if bool(on) == reach_on(arm):
        return
    ctx = bpy.context
    limbs = reach_limbs(arm)
    mode = ctx.mode
    if ctx.view_layer.objects.active != arm:
        ctx.view_layer.objects.active = arm
    if not on:
        # bake: remember how every joint looks, drop the IK, put the look back into the joints
        order = [n for up, mid, end, _h, _g in limbs for n in (up, mid, end)]
        keep = {n: arm.pose.bones[n].matrix.copy() for n in order}
        # every reach constraint goes first, the IK on the forearm's/shin's tip bone too: with it still steering, the
        # joints were put back against the IK's arm, and once the tip bone was deleted the hand jumped (5 mm, 8°)
        # (add-on 1.43.0, a player 2026-12-08: "the body part jumps slightly to a new position")
        helpers = {n for *_x, handle, guide in limbs for n in (handle, guide, handle + " tip")}
        for pb in arm.pose.bones:
            if pb.name in order or pb.name in helpers:
                for c in [c for c in pb.constraints if c.name in (REACH_IK, REACH_ROT)]:
                    pb.constraints.remove(c)
        bpy.context.view_layer.update()
        for n in order:
            pb = arm.pose.bones[n]
            pb.use_ik_limit_x = pb.use_ik_limit_y = pb.use_ik_limit_z = False
            _set_visual(arm, pb, keep[n])
        bpy.ops.object.mode_set(mode="EDIT")
        for *_x, handle, guide in limbs:
            for n in (handle, guide, handle + " tip"):
                eb = arm.data.edit_bones.get(n)
                if eb is not None:
                    arm.data.edit_bones.remove(eb)
        bpy.ops.object.mode_set(mode="POSE" if mode == "POSE" else "OBJECT")
        apply_natural(arm)
        bpy.context.view_layer.update()
        for n in order:   # parents first: a joint the ranges would move stays as it is
            pb = arm.pose.bones[n]
            now, was = pb.matrix, keep[n]
            if (now.translation - was.translation).length > 1e-4 or now.to_quaternion().rotation_difference(was.to_quaternion()).angle > 1e-3:
                c = pb.constraints.get(NATURAL)
                if c is not None:
                    c.mute = True
                    pb[FREE_JOINT] = 1
                _set_visual(arm, pb, was)
        return
    look = {n: arm.pose.bones[n].matrix.copy() for up, mid, end, _h, _g in limbs for n in (up, mid, end)}
    bpy.ops.object.mode_set(mode="EDIT")
    ebs = arm.data.edit_bones
    root = ebs.get("ROOT")
    body = arm.data.collections.get("Body") if hasattr(arm.data, "collections") else None
    for up, mid, end, handle, guide in limbs:
        e = ebs[end]
        h = ebs.new(handle)
        h.head, h.tail, h.roll = e.head.copy(), e.tail.copy(), e.roll
        g = ebs.new(guide)
        g.head = ebs[mid].head.copy()
        g.tail = g.head + mathutils.Vector((0, 0, max(0.05, (e.tail - e.head).length * 0.6)))
        for b in (h, g):
            b.parent, b.use_connect, b.use_deform = root, False, False
            if body is not None:
                body.assign(b)
        # the IK's tip: a tiny bone on the forearm/shin sitting where the wrist/ankle starts (Blender's IK reaches with
        # a bone's tail, and the game's forearm and shin bones don't end at the hand and foot)
        t = ebs.new(handle + " tip")
        t.head = e.head.copy()
        t.tail = e.head + (e.tail - e.head).normalized() * 0.001
        t.parent, t.use_connect, t.use_deform = ebs[mid], False, False
    bpy.ops.object.mode_set(mode="POSE")
    fwd, left, up_v = body_frame(arm)
    limits = joint_limits(arm) if getattr(arm, "harmonious_natural", True) else {}
    for up, mid, end, handle, guide in limbs:
        ph, pg = arm.pose.bones[handle], arm.pose.bones[guide]
        for pb in (ph, pg):
            pb.rotation_mode = "QUATERNION"
            pb.lock_location = pb.lock_rotation = (False, False, False)
            pb.lock_scale = (True, True, True)
            if hasattr(pb, "color"):
                pb.color.palette = "THEME04" if pb is ph else "THEME09"
        _set_visual(arm, ph, look[end])
        S, E, Wp = look[up].translation, look[mid].translation, look[end].translation
        bend = E - (S + Wp) / 2
        if bend.length < 0.02 * max(1e-6, (Wp - S).length):   # a straight limb: elbows bend back, knees forward
            bend = -fwd if "arm" in mid else fwd
        span = (E - S).length + (Wp - E).length
        m = pg.matrix.copy()
        m.translation = E + bend.normalized() * span * 0.6
        _set_visual(arm, pg, m)
        pm, pe = arm.pose.bones[mid], arm.pose.bones[end]
        for n in (up, mid, end):
            for c in arm.pose.bones[n].constraints:
                if c.name == NATURAL:
                    c.mute = True   # the IK and the limits would fight; the guide keeps the bend the right way
        tip = arm.pose.bones[handle + " tip"]
        tip.lock_ik_x = tip.lock_ik_y = tip.lock_ik_z = True
        ik = tip.constraints.new("IK")
        ik.name = REACH_IK
        ik.target, ik.subtarget = arm, handle
        ik.pole_target, ik.pole_subtarget = arm, guide
        ik.chain_count, ik.use_tail, ik.use_stretch = 3, True, False   # the tip, the forearm/shin, the upper arm/thigh
        pm.ik_stretch = arm.pose.bones[up].ik_stretch = 0.0
        # the IK keeps to a person's range too, so turning the handles off (back to the limits) doesn't move the pose
        for n in (up, mid):
            pb = arm.pose.bones[n]
            for k, r in zip("xyz", (limits.get(n) or (None, None, None))[:3]):
                setattr(pb, "use_ik_limit_" + k, r is not None)
                if r is not None:
                    setattr(pb, "ik_min_" + k, max(-math.pi, r[0]))
                    setattr(pb, "ik_max_" + k, min(math.pi, r[1]))
        # the pole angle that leaves the limb where it was (it depends on each bone's roll)
        def miss(deg):
            ik.pole_angle = math.radians(deg)
            bpy.context.view_layer.update()
            return (pe.matrix.translation - look[end].translation).length + (pm.matrix.translation - look[mid].translation).length
        best = min(range(-180, 180, 10), key=miss)
        best = min((best + d / 2 for d in range(-10, 11)), key=miss)
        miss(best)
        cr = pe.constraints.new("COPY_ROTATION")
        cr.name = REACH_ROT
        cr.target, cr.subtarget = arm, handle
        bpy.context.view_layer.update()
    for _u, _m, _e, handle, guide in limbs:
        for n in (handle, guide):
            set_hidden(arm, arm.data.bones[n], False)
        set_hidden(arm, arm.data.bones[handle + " tip"], True)
    if mode != "POSE":
        bpy.ops.object.mode_set(mode="OBJECT")


def reach_changed(self, context):
    if self.type == "ARMATURE" and self.get("harmonious_traveller"):
        try:
            set_reach(self, self.harmonious_reach)
        except Exception as error:
            print("LiveLink: move hands and feet:", error)


def run_in_view(fn, missing):
    """Run an operator from outside a click (a timer): operators that import need a 3D view to run in."""
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type != "VIEW_3D":
                continue
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            with bpy.context.temp_override(window=window, area=area, region=region):
                fn()
            return True
    set_status(missing)
    return False


def import_from_editor(who):
    """Run Import my traveller from outside a click (DryDock's Add to Blender): operators need a 3D view to run in."""
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type != "VIEW_3D":
                continue
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            with bpy.context.temp_override(window=window, area=area, region=region):
                bpy.ops.harmonious.import_traveller(who=who)
            return True
    set_status("DryDock sent a traveller, but this Blender has no 3D view open to put it in.")
    return False


class HARMONIOUS_MT_shared(bpy.types.Menu):
    """The travellers other people shared (added in DryDock under Shared travellers): a click brings one in."""
    bl_idname = "HARMONIOUS_MT_shared"
    bl_label = "Shared travellers"

    def draw(self, context):
        if not LINK["shared"]:
            self.layout.label(text="None yet: add codes in DryDock (Traveller, Shared travellers)")
        for k, name in enumerate(LINK["shared"]):
            self.layout.operator(HARMONIOUS_OT_traveller.bl_idname, text=name, icon="USER").who = k + 1


# Sticks that run joint to joint (add-on 1.42.1, a player 2026-12-08: "I have selected right leg … the selected bones
# are one hip, one knee, and the opposite leg ankle and toe"). The glTF importer turns each bone by the game's joint
# axes, and the game's bones lie along their own X, so Blender draws them along Y: sideways. On a real traveller the
# right hip's and knee's sticks reach across to the other leg (heads at x +0.12/+0.17, tails at -0.35/-0.27), and so
# do others. Moving the tails would turn the bones themselves and break the poses, the joint ranges and saved poses, so
# each body bone instead draws a custom shape: one shared two-point line, turned and stretched in the bone's own space
# from its joint to the next one (the pose's aim joint, else the child that carries the chain on). Drawing only.
STICK_SHAPE = "Harmonious stick"


def stick_shape():
    ob = bpy.data.objects.get(STICK_SHAPE)
    if ob is None or ob.type != "MESH":
        me = bpy.data.meshes.new(STICK_SHAPE)
        me.from_pydata([(0.0, 0.0, 0.0), (0.0, 1.0, 0.0)], [(0, 1)], [])
        ob = bpy.data.objects.new(STICK_SHAPE, me)
    return ob


def has_straight_sticks(arm):
    return any(pb.custom_shape is not None and pb.custom_shape.name.startswith(STICK_SHAPE) for pb in arm.pose.bones)


def _stick_next(b, body):
    """The joint a bone's stick runs to (None at the end of a chain)."""
    tail = lambda n: n.rsplit(":", 1)[-1]
    name = tail(b.name)
    want = POSE_AIM.get(name) or POSE_AIM.get("X" + name[1:] if name[:2] in ("l_", "r_") else "")
    if want and want.startswith("X_"):
        want = name[0] + want[1:]
    kids = [c for c in b.children if c.name in body]
    if want:
        hit = next((c for c in b.children_recursive if tail(c.name) == want and c.name in body), None)
        if hit is not None:
            return hit
    if not kids:
        return None
    if len(kids) == 1:
        return kids[0]
    stem = name.rsplit("_", 1)[0]
    same = [c for c in kids if tail(c.name).rsplit("_", 1)[0] == stem]
    return max(same or kids, key=lambda c: len(c.children_recursive))


def straight_sticks(arm):
    from mathutils import Vector
    shape = stick_shape()
    body = {b.name for b in body_bones(arm)}
    y = Vector((0.0, 1.0, 0.0))
    for b in arm.data.bones:
        pb = arm.pose.bones.get(b.name)
        if pb is None or b.name not in body or b.name.startswith(("IK ", "Bend ")):
            continue
        head = b.head_local
        nxt = _stick_next(b, body)
        if nxt is not None and nxt.name.rsplit(":", 1)[-1] == "ROOT":   # ROOT moves freely: no stick to it
            continue
        d = (nxt.head_local - head) if nxt is not None else None
        if d is None or d.length < 0.002:   # the end of a chain (a toe, a fingertip): a short stick on from its parent
            if b.parent is None or (head - b.parent.head_local).length < 0.002:
                continue
            d = head - b.parent.head_local
            d = d.normalized() * min(0.12, max(0.03, d.length * 0.35))
        local = b.matrix_local.to_3x3().inverted() @ d
        if local.length < 1e-6:
            continue
        pb.custom_shape = shape
        pb.use_custom_shape_bone_size = False
        pb.custom_shape_translation = (0.0, 0.0, 0.0)
        pb.custom_shape_rotation_euler = y.rotation_difference(local.normalized()).to_euler("XYZ")
        pb.custom_shape_scale_xyz = (local.length,) * 3
        if hasattr(pb, "custom_shape_wire_width"):
            pb.custom_shape_wire_width = 2.5


def setup_traveller(context, arm, meshes, name):
    """What Import my traveller does to a freshly imported traveller: plain bones, split fingers, a person's joints."""
    arm["harmonious_traveller"] = name
    arm.show_in_front = True
    for m in meshes:   # DryDock 2026.12.07 on: one object per outfit piece ("<name> Backpack")
        m["harmonious_piece"] = _piece_of(m.name)
    tidy_skeleton(arm, meshes)
    try:
        split_fingers(context, arm, meshes)
    except Exception as error:   # the fingers stay together; nothing else is lost
        print("LiveLink: couldn't split the fingers:", error)
    try:
        straight_sticks(arm)
    except Exception as error:   # the bones keep Blender's own sticks
        print("LiveLink: couldn't draw the bones joint to joint:", error)
    apply_keep_shape(arm)
    apply_natural(arm)
    context.view_layer.objects.active = arm
    _CURRENT["name"] = arm.name


def drop_bone_spheres():
    """The glTF importer draws each bone as a sphere (an Icosphere in a glTF_not_exported collection). Remove the
    spheres no bone uses any more, and the collection once it's empty."""
    used = {pb.custom_shape for o in bpy.data.objects if o.type == "ARMATURE" for pb in o.pose.bones if pb.custom_shape}
    for coll in [c for c in bpy.data.collections if c.name.startswith("glTF_not_exported")]:
        for o in list(coll.objects):
            if o.type == "MESH" and o.name.startswith("Icosphere") and o not in used:
                bpy.data.objects.remove(o)
        if not coll.objects and not coll.children:
            bpy.data.collections.remove(coll)


# A traveller dragged into Blender (or brought in with File > Import > glTF) instead of Import my traveller
# (owner 2026-12-06: a player dragged DryDock's .glb in and got a sphere on every bone): the importer can't be told
# not to draw them from inside the file, so the add-on spots a DryDock traveller's skeleton and sets it up as
# Import my traveller would.
TRAVELLER_BONES = {"ROOT", "spine_01", "l_leg_Hip", "r_leg_Hip"}
_ADOPT_SEEN = set()


def looks_like_traveller(arm):
    return arm.type == "ARMATURE" and not arm.get("harmonious_traveller") and TRAVELLER_BONES <= set(arm.data.bones.keys())


def adopt_timer():
    try:
        adopt_dragged()
    except Exception as error:   # never stop the timer
        print("LiveLink: couldn't set up a dragged-in traveller:", error)
    try:
        keep_parts_out()
    except Exception as error:
        print("LiveLink: couldn't tidy a backdrop:", error)
    try:
        straighten_old()
    except Exception as error:
        print("LiveLink: couldn't redraw a traveller's bones:", error)
    return 2.0


_STRAIGHT_SEEN = set()


def straighten_old():
    """A traveller set up by an earlier add-on (in a saved file) gets the joint-to-joint sticks once."""
    for arm in [o for o in bpy.data.objects if o.type == "ARMATURE" and o.get("harmonious_traveller")]:
        key = arm.as_pointer()
        if key in _STRAIGHT_SEEN:
            continue
        _STRAIGHT_SEEN.add(key)
        if not has_straight_sticks(arm):
            straight_sticks(arm)


def adopt_dragged():
    ctx = bpy.context
    if getattr(ctx, "mode", "OBJECT") != "OBJECT":
        return
    for arm in [o for o in bpy.data.objects if o.type == "ARMATURE"]:
        key = arm.as_pointer()
        if key in _ADOPT_SEEN:
            continue
        _ADOPT_SEEN.add(key)
        # only a fresh import: its bones still wear the importer's spheres (a file saved after its own set-up has none)
        if not looks_like_traveller(arm) or not any(pb.custom_shape and not pb.custom_shape.name.startswith(STICK_SHAPE) for pb in arm.pose.bones):
            continue
        meshes = [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm]
        name = arm.name
        if name.split(".")[0] in ("Armature", "Root", "ROOT") and meshes:
            name = meshes[0].name.split(".")[0]
            if _piece_of(meshes[0].name) != "Body":   # "<name> Backpack": one object per outfit piece
                name = name.rsplit(" ", 1)[0]
        for window in ctx.window_manager.windows:
            area = next((a for a in window.screen.areas if a.type == "VIEW_3D"), None)
            if area is None:
                continue
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            with ctx.temp_override(window=window, area=area, region=region):
                setup_traveller(bpy.context, arm, meshes, name)
            break
        else:   # no 3D view (Blender run in the background, as the tests do)
            setup_traveller(ctx, arm, meshes, name)
        drop_bone_spheres()
        set_status("%s is set up for posing: Pose Mode in Your traveller, then click a part of the body. (Next time, Import my traveller does this for you.)" % name)


class HARMONIOUS_OT_traveller(bpy.types.Operator):
    bl_idname = "harmonious.import_traveller"
    bl_label = "Import my traveller"
    bl_description = "Bring in the traveller from the save open in Harmonious DryDock, with its skeleton, ready to pose"
    # 0: the save's own traveller; n: the nth traveller in DryDock's Shared travellers list
    who: bpy.props.IntProperty(default=0, min=0, options={"SKIP_SAVE"})

    @classmethod
    def description(cls, context, props):
        if props.who > 0:
            return "Bring in this shared traveller, built by DryDock from your own game files, with its skeleton, ready to pose"
        return cls.bl_description

    def execute(self, context):
        addr = editor_address()
        if addr is None:
            self.report({"ERROR"}, "Harmonious DryDock isn't running")
            return {"CANCELLED"}
        url, token = addr
        try:
            req = urllib.request.Request(url.replace("/api/live/build", "/api/live/traveller") + ("?who=%d" % self.who if self.who else ""), headers={"X-Live-Token": token})
            with urllib.request.urlopen(req, timeout=120) as res:
                data, name = res.read(), res.headers.get("X-Traveller") or "Traveller"
        except urllib.error.HTTPError as error:
            self.report({"ERROR"}, error.read().decode("utf-8", "replace").strip() or str(error))
            return {"CANCELLED"}
        except (urllib.error.URLError, OSError) as error:
            self.report({"ERROR"}, "Couldn't reach Harmonious DryDock: %s" % error)
            return {"CANCELLED"}
        path = os.path.join(tempfile.gettempdir(), "harmonious_livelink", name + ".glb")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        before = set(bpy.data.objects)
        arm = None
        try:   # bones that point at their children pose most naturally in Blender
            bpy.ops.import_scene.gltf(filepath=path, bone_heuristic="BLENDER")
        except TypeError:
            bpy.ops.import_scene.gltf(filepath=path)
        new = [o for o in bpy.data.objects if o not in before]
        for o in new:
            if o.type == "ARMATURE":
                setup_traveller(context, o, [m for m in new if m.type == "MESH" and m.parent == o], name)
                others = [t for t in travellers() if t != o]
                if others:   # beside the travellers already here, not inside them
                    o.location.x = max(t.location.x for t in others) + 1.4
                arm = o
        drop_bone_spheres()
        if arm is not None:   # straight into Pose mode: click a bone and press R to turn it
            try:
                if context.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                for o in context.view_layer.objects:
                    o.select_set(False)
                arm.select_set(True)
                bpy.ops.object.mode_set(mode="POSE")
                context.scene.tool_settings.transform_pivot_point = "INDIVIDUAL_ORIGINS"
            except RuntimeError:
                pass
        set_status("%s is in the scene, in Pose mode: click a part of the body to show its bone, then press R to turn it. Tab switches between Pose mode and Object mode." % name)
        return {"FINISHED"}


def frame_camera(scene, meshes):
    """A camera looking at the traveller (its meshes: one per outfit piece) from the front, a little to the side,
    when the scene has none."""
    import mathutils
    if not isinstance(meshes, (list, tuple)):
        meshes = [meshes]
    pts = [m.matrix_world @ mathutils.Vector(c) for m in meshes for c in m.bound_box]
    lo = mathutils.Vector([min(p[i] for p in pts) for i in range(3)])
    hi = mathutils.Vector([max(p[i] for p in pts) for i in range(3)])
    centre, height = (lo + hi) / 2, max(hi.z - lo.z, 0.5)
    cam = bpy.data.objects.new("Traveller camera", bpy.data.cameras.new("Traveller camera"))
    scene.collection.objects.link(cam)
    cam.data.lens = 70
    cam.location = centre + mathutils.Vector((height * 0.75, -height * 2.6, height * 0.12))
    cam.rotation_euler = (centre - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam
    if not any(o.type == "LIGHT" for o in scene.objects):
        sun = bpy.data.objects.new("Traveller light", bpy.data.lights.new("Traveller light", "SUN"))
        sun.data.energy = 3.0
        sun.rotation_euler = (0.9, 0.2, 0.6)
        scene.collection.objects.link(sun)


class HARMONIOUS_OT_pick_part(bpy.types.Operator):
    """Click on the traveller in Pose mode: the stick that moves that part appears, selected, ready to turn (R)."""
    bl_idname = "harmonious.pick_part"
    bl_label = "Pick a part to pose"
    bl_options = {"REGISTER", "UNDO"}
    extend: bpy.props.BoolProperty(name="Add to the selection", default=False)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == "ARMATURE" and context.mode == "POSE" and bool(o.get("harmonious_traveller"))

    def invoke(self, context, event):
        from bpy_extras import view3d_utils
        arm, region, rv3d = context.active_object, context.region, context.region_data
        if region is None or rv3d is None:
            return {"PASS_THROUGH"}
        mouse = (event.mouse_region_x, event.mouse_region_y)
        # a stick already showing is picked as usual
        for b in arm.data.bones:
            if is_hidden(arm, b):
                continue
            a = view3d_utils.location_3d_to_region_2d(region, rv3d, arm.matrix_world @ b.head_local)
            c = view3d_utils.location_3d_to_region_2d(region, rv3d, arm.matrix_world @ b.tail_local)
            if a is None or c is None:
                continue
            pb = arm.pose.bones[b.name]
            a = view3d_utils.location_3d_to_region_2d(region, rv3d, arm.matrix_world @ pb.head) or a
            c = view3d_utils.location_3d_to_region_2d(region, rv3d, arm.matrix_world @ pb.tail) or c
            seg = c - a
            t = 0.0 if seg.length_squared == 0 else max(0.0, min(1.0, (mouse[0] - a.x) * seg.x / seg.length_squared + (mouse[1] - a.y) * seg.y / seg.length_squared))
            if ((a + seg * t).x - mouse[0]) ** 2 + ((a + seg * t).y - mouse[1]) ** 2 < 64:
                return {"PASS_THROUGH"}
        origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, mouse)
        direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, mouse)
        name = pick_ray(context, arm, origin, direction)
        if name is None:
            # another traveller's body under the click: pose that one
            for other in travellers():
                if other != arm and pick_ray(context, other, origin, direction) is not None:
                    work_on(context, other, pose=True)
                    show_bone(other, pick_ray(context, other, origin, direction))
                    return {"FINISHED"}
            if not self.extend:
                show_bone(arm, None)
            return {"PASS_THROUGH"}
        show_bone(arm, name, self.extend)
        return {"FINISHED"}


def traveller_label(arm):
    """A traveller's name for the list; two of the same name get Blender's own object name."""
    name = str(arm.get("harmonious_traveller") or arm.name)
    same = [t for t in travellers() if str(t.get("harmonious_traveller")) == name]
    return name if len(same) < 2 else arm.name


def work_on(context, arm, pose=None):
    """Make this the traveller the tools work on: selected and active, in Pose mode when the last one was (or pose=True)."""
    pose = context.mode == "POSE" if pose is None else pose
    if context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for o in context.selected_objects:
        o.select_set(False)
    arm.hide_set(False)
    arm.select_set(True)
    context.view_layer.objects.active = arm
    _CURRENT["name"] = arm.name
    if pose:
        try:
            bpy.ops.object.mode_set(mode="POSE")
            context.scene.tool_settings.transform_pivot_point = "INDIVIDUAL_ORIGINS"
        except RuntimeError:
            pass


class HARMONIOUS_OT_choose_traveller(bpy.types.Operator):
    bl_idname = "harmonious.choose_traveller"
    bl_label = "Work on this traveller"
    bl_description = "Poses, hands, body parts, the multi-tool, lighting and exports work on this traveller"
    bl_options = {"REGISTER", "UNDO"}
    name: bpy.props.StringProperty()

    def execute(self, context):
        arm = bpy.data.objects.get(self.name)
        if arm is None or traveller_of(arm) != arm:
            self.report({"ERROR"}, "That traveller isn't in this file any more")
            return {"CANCELLED"}
        work_on(context, arm)
        set_status("Working on %s." % traveller_label(arm))
        return {"FINISHED"}


def pick_ray(context, arm, origin, direction):
    """The bone for the traveller's body where a ray first hits it, or None."""
    meshes = traveller_meshes(arm)
    dg = context.evaluated_depsgraph_get()
    for _ in range(8):   # look through anything else in the way (a camera, a prop)
        hit, loc, _n, face, obj, _m = context.scene.ray_cast(dg, origin, direction)
        if not hit:
            return None
        obj = obj.original if obj is not None else None
        if obj in meshes:
            return bone_at(arm, obj, face, loc)
        origin = loc + direction * 0.0005
    return None


# Body parts to pose (owner, 2026-11-11): each is the joint(s) it turns at and every stick that belongs to it, by the
# game's joint names. A part shows only when the traveller has it (its joints move part of the body).
BODY_PARTS = (
    ("head", "Head", ("neck_01_01",), r"neck_.*|head_.*"),
    ("torso", "Torso", ("spine_01",), r"spine_.*"),
    ("r_arm", "Right arm", ("r_arm_Clavicle",), r"r_arm_(Clavicle|Shoulder|Elbow)"),
    ("l_arm", "Left arm", ("l_arm_Clavicle",), r"l_arm_(Clavicle|Shoulder|Elbow)"),
    ("r_hand", "Right hand", ("r_arm_Wrist",), r"r_arm_Wrist|r_hand_.*"),
    ("l_hand", "Left hand", ("l_arm_Wrist",), r"l_arm_Wrist|l_hand_.*"),
    # fingers: named by their place from the thumb on this traveller's hand (part_label)
    *[("%s_f%s" % (s, c), "%s finger" % ("Right" if s == "r" else "Left"), ("%s_hand_%s_01" % (s, c),), r"%s_hand_%s_\d+" % (s, c))
      for s in ("r", "l") for c in ("01", "02", "03", "03b", "04")],
    ("r_thumb", "Right thumb", ("r_hand_05_01",), r"r_hand_05_\d+"),
    ("l_thumb", "Left thumb", ("l_hand_05_01",), r"l_hand_05_\d+"),
    ("r_leg", "Right leg", ("r_leg_Hip",), r"r_leg_.*"),
    ("l_leg", "Left leg", ("l_leg_Hip",), r"l_leg_.*"),
    ("backpack", "Backpack", ("backpack_root_Aux",), r"backpack_root_Aux|RetroWing.*"),
    ("drone", "Backpack's camera arm", ("cam_arm1_Aux",), r"cam_arm\d_Aux"),
    ("collar", "Collar", ("Fourth_NeckJNT",), r"Fourth_.*"),
    ("front", "Chest piece and cape front", ("Bp_CF_0_jnt", "Bp_LF_0_jnt", "Bp_RF_0_jnt"), r"Bp_[CLR]F_\d_jnt"),
    ("back", "Cape back", ("Bp_CB_0_jnt", "Bp_LB_0_jnt", "Bp_RB_0_jnt"), r"Bp_[CLR]B_\d_jnt"),
    ("whole", "Whole traveller", ("ROOT",), r"ROOT"),
)


_HAND_KEYS = ("r_hand", "l_hand", "r_thumb", "l_thumb")
PART_GROUPS = (
    ("Body", lambda k: k in ("whole", "head", "torso", "r_arm", "l_arm", "r_leg", "l_leg")),
    ("Hands", lambda k: k in _HAND_KEYS or (len(k) > 3 and k[1:3] == "_f")),
    ("Outfit", lambda k: k in ("backpack", "drone", "collar", "front", "back")),
)

ORDINALS = ("first", "second", "third", "fourth", "fifth")


def part_label(arm, part):
    """A finger's name on this hand: first finger is the one nearest the thumb."""
    key = part[0]
    if len(key) > 3 and key[1:3] == "_f":
        f = hand_frame(arm, key[0])
        chain = key[3:]
        if f is not None and chain in f["chains"]:
            i = f["chains"].index(chain)
            return "%s %s finger" % ("Right" if key[0] == "r" else "Left", ORDINALS[min(i, 4)])
    return part[1]


def part_bones(arm, part):
    """(the joints a part turns at, every stick of it) on this traveller; empty when it doesn't have the part."""
    import re
    _, _, roots, pattern = part
    body = {b.name: b for b in body_bones(arm)}
    tail = lambda n: n.rsplit(":", 1)[-1]
    have = [b for n, b in body.items() if tail(n) in roots]
    if part[0] == "whole":
        have = [arm.data.bones[n] for n in body if tail(n) == "ROOT"] or [b for b in arm.data.bones if b.parent is None]
        return have, have
    return have, [b for n, b in body.items() if re.fullmatch(pattern, tail(n))]


def part_on(arm, part):
    roots, _ = part_bones(arm, part)
    return bool(roots) and all(is_selected(arm, b) and not is_hidden(arm, b) for b in roots)


class HARMONIOUS_OT_body_part(bpy.types.Operator):
    bl_idname = "harmonious.body_part"
    bl_label = "Body part"
    bl_description = "Select this part to turn it (R). Pick as many parts as you like; click again to let go of it"
    bl_options = {"REGISTER", "UNDO"}
    part: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return find_traveller() is not None

    def execute(self, context):
        arm = find_traveller()
        part = next((p for p in BODY_PARTS if p[0] == self.part), None)
        if part is None:
            return {"CANCELLED"}
        if context.mode != "POSE":
            if context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            for o in context.selected_objects:
                o.select_set(False)
            arm.select_set(True)
            context.view_layer.objects.active = arm
            bpy.ops.object.mode_set(mode="POSE")
        roots, sticks = part_bones(arm, part)
        if part_on(arm, part):
            keep = set()
            for other in BODY_PARTS:
                if other is not part and part_on(arm, other):
                    keep.update(b.name for b in part_bones(arm, other)[1])
            for b in roots:
                set_selected(arm, b, False)
            for b in sticks:
                if b.name not in keep and not is_selected(arm, b):
                    set_hidden(arm, b, True)
        else:
            for b in sticks:
                set_hidden(arm, b, False)
            for b in roots:
                set_selected(arm, b, True)
            if roots:
                arm.data.bones.active = roots[0]
            # each part turns round its own joint, also when several are picked
            context.scene.tool_settings.transform_pivot_point = "INDIVIDUAL_ORIGINS"
        redraw()
        return {"FINISHED"}


class HARMONIOUS_OT_body_parts_clear(bpy.types.Operator):
    bl_idname = "harmonious.body_parts_clear"
    bl_label = "Let go of all"
    bl_description = "Deselect every part and hide its bones"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return find_traveller() is not None

    def execute(self, context):
        show_bone(find_traveller(), None)
        redraw()
        return {"FINISHED"}


class HARMONIOUS_OT_show_bones(bpy.types.Operator):
    bl_idname = "harmonious.show_bones"
    bl_label = "Show all bones"
    bl_description = "Show all the bones of the traveller, or hide them again so only the part you click shows"

    @classmethod
    def poll(cls, context):
        return find_traveller() is not None

    def execute(self, context):
        arm = find_traveller()
        bones = body_bones(arm)
        hide = not any(is_hidden(arm, b) for b in bones)
        for b in bones:
            if not (hide and is_selected(arm, b)):
                set_hidden(arm, b, hide)
        return {"FINISHED"}


# ---------------------------------------------------------------- poses (owner, 2026-11-10: "select sitting pose 1
# and the character sits"). A ready-made pose says where each limb points, in the traveller's own frame (forward,
# outward from the body's middle on that side, up), so one pose fits every traveller and both sides mirror. Each
# bone is turned, parents first, so the line to its next joint points that way; then the body is lowered so the
# joints that touch the ground do. Saved poses are the bones' own turns, in small JSON files anyone can share.

# the joint each bone points at (X is l or r)
POSE_AIM = {
    "spine_01": "spine_02", "spine_02": "spine_Top", "spine_Top": "neck_01_01", "neck_01_01": "neck_01_02", "neck_01_02": "head_Top",
    "X_arm_Clavicle": "X_arm_Shoulder", "X_arm_Shoulder": "X_arm_Elbow", "X_arm_Elbow": "X_arm_Wrist", "X_arm_Wrist": "X_hand_03_01",
    "X_leg_Hip": "X_leg_Knee", "X_leg_Knee": "X_leg_Ankle", "X_leg_Ankle": "X_leg_Ball",
}
POSE_ORDER = ["spine_01", "spine_02", "spine_Top", "neck_01_01", "neck_01_02", "X_arm_Clavicle", "X_arm_Shoulder", "X_arm_Elbow",
              "X_arm_Wrist", "X_leg_Hip", "X_leg_Knee", "X_leg_Ankle"]
FEET = ("l_leg_Ball", "r_leg_Ball", "l_leg_Toe", "r_leg_Toe", "l_leg_Ankle", "r_leg_Ankle")

# name: (description, {bone: (forward, outward, up)}, ground contacts {joint: height above the floor} or None, hands)
# "X_" applies to both sides, "l_"/"r_" to one; directions needn't be unit length. A wrist can also say which way the
# palm faces: ((line), (palm)). Hands: {side or "X": a HAND_SHAPES name}; unnamed hands are "relaxed".
# A sixth item is for the whole body: {"pitch": degrees it leans forward as one piece (flying)}; the pose's directions
# stay the world's, so they are written for the body as it leans. And {"plant": {joint, height, lean: {bone: the
# furthest it may lean}}}: a hand set on the floor by leaning those bones as far as this traveller needs.
# Legs hang from the lowest spine bone or beside it, and a hip only reaches 30 degrees back and 135 forward of it,
# so poses that fold the body keep spine_01 near upright and lean from spine_02 up.
LEGS = {"X_leg_Hip": (0, 0.06, -1), "X_leg_Knee": (-0.02, 0.02, -1), "X_leg_Ankle": (1, 0, -0.6)}
WIDE = {"X_leg_Hip": (0, 0.3, -1), "X_leg_Knee": (0, 0.22, -1), "X_leg_Ankle": (1, 0.1, -0.6)}
DOWN = {"X_arm_Shoulder": (0.05, 0.18, -1), "X_arm_Elbow": (0.2, 0.06, -1), "X_arm_Wrist": ((0.1, 0, -1), (0, -1, 0))}
ON_HIP = {"arm_Shoulder": (-0.3, 0.8, -0.75), "arm_Elbow": (0.45, -0.75, -0.5), "arm_Wrist": ((0.55, -0.35, -0.75), (0, -1, 0.15))}


def side_of(part, side):
    return {side + "_" + k: v for k, v in part.items()}


# Poses made by hand in Blender and kept as each bone's own turn (what Save my pose writes): every traveller has the
# same skeleton, so they fit all of them. Ground strike is the owner's (2026-11-25, his ground_strike.blend, made on
# his traveller with the natural limits on), replacing two attempts worked out from directions; Hovering and Fists on
# hips are his too (his Pose_8.blend, the same day), reworked from the ones the directions gave.
POSE_BONES = {"Ground strike": {
    "ROOT": {"rotation": (1, -0, -0, 0), "location": (-0.2647, 0, 0)},
    "l_leg_Hip": {"rotation": (0.79637, 0.13378, 0.58243, 0.09315)},
    "l_leg_Knee": {"rotation": (0.84394, -0.12139, -0.52179, -0.02763)},
    "l_leg_Ankle": {"rotation": (0.99643, -0.03353, 0.07461, 0.0208)},
    "l_leg_Ball": {"rotation": (0.99905, -0.04362, -0, -0)},
    "r_leg_Hip": {"rotation": (0.96499, -0.00651, -0.25933, 0.03869)},
    "r_leg_Knee": {"rotation": (0.92934, -0.00827, -0.36332, -0.06528)},
    "r_leg_Ankle": {"rotation": (0.99732, -0.07143, 0.01025, 0.0124)},
    "r_leg_Ball": {"rotation": (0.93969, 0, -0.34202, 0)},
    "spine_01": {"rotation": (0.81665, 0, -0, 0.57713)},
    "spine_02": {"rotation": (0.99967, 0, -0, 0.02562)},
    "l_arm_Shoulder": {"rotation": (0.81172, 0.37282, -0.39531, 0.21412)},
    "l_arm_Elbow": {"rotation": (0.57993, 0.57327, 0.43114, -0.38621)},
    "l_arm_Wrist": {"rotation": (0.97338, -0.01041, -0.207, 0.0978)},
    "l_hand_03_01": {"rotation": (0.81915, 0, 0, -0.57358)},
    "l_hand_03_02": {"rotation": (0.73728, -0, 0, -0.67559)},
    "l_hand_03_03": {"rotation": (0.86603, 0, 0, -0.5)},
    "l_hand_05_01": {"rotation": (0.96593, -0, -0, -0.25882)},
    "l_hand_05_02": {"rotation": (0.96593, 0, 0, -0.25882)},
    "l_hand_05_03": {"rotation": (0.9763, -0, -0, -0.21644)},
    "l_hand_03b_01": {"rotation": (0.81915, 0, 0, -0.57358)},
    "l_hand_03b_02": {"rotation": (0.73728, 0, -0, -0.67559)},
    "l_hand_03b_03": {"rotation": (0.86603, 0, 0, -0.5)},
    "r_arm_Shoulder": {"rotation": (0.78839, -0.16611, 0.59212, 0.0157)},
    "r_arm_Elbow": {"rotation": (0.95498, -0.2966, -0.00194, 0.00625)},
    "r_arm_Wrist": {"rotation": (0.98454, -0.0179, -0.16517, 0.05547)},
    "r_hand_03_01": {"rotation": (0.81915, 0, -0, -0.57358)},
    "r_hand_03_02": {"rotation": (0.73728, 0, 0, -0.67559)},
    "r_hand_03_03": {"rotation": (0.86603, 0, 0, -0.5)},
    "r_hand_05_01": {"rotation": (0.96593, 0, -0, -0.25882)},
    "r_hand_05_02": {"rotation": (0.96593, 0, 0, -0.25882)},
    "r_hand_05_03": {"rotation": (0.9763, 0, 0, -0.21644)},
    "r_hand_03b_01": {"rotation": (0.81915, 0, -0, -0.57358)},
    "r_hand_03b_02": {"rotation": (0.73728, 0, 0, -0.67559)},
    "r_hand_03b_03": {"rotation": (0.86603, -0, 0, -0.5)},
    "neck_01_02": {"rotation": (0.92388, -0, 0, -0.38268)},
},
    "Hovering": {
        "ROOT": {"rotation": (1, 0, 0, 0), "location": (0.61196, 0, 0)},
        "l_leg_Hip": {"rotation": (0.96195, -0.09391, 0.25642, -0.00889)},
        "l_leg_Knee": {"rotation": (0.87438, -0.01569, -0.48326, -0.04091)},
        "l_leg_Ankle": {"rotation": (0.92299, 0.03717, 0.38184, -0.0301)},
        "r_leg_Hip": {"rotation": (0.99546, 0.07142, 0.03489, -0.05238)},
        "r_leg_Knee": {"rotation": (0.99995, 0.0018, -2e-05, -0.00961)},
        "r_leg_Ankle": {"rotation": (0.93877, 0.01545, 0.34385, -0.01543)},
        "spine_01": {"rotation": (0.99985, 0, 0, -0.01729)},
        "l_arm_Shoulder": {"rotation": (0.97905, 0, -0.04436, -0.19871)},
        "l_arm_Elbow": {"rotation": (0.99748, -0.00051, 0.01348, -0.06973)},
        "l_arm_Wrist": {"rotation": (0.97947, -0.03217, -0.19686, 0.0293)},
        "l_hand_03_01": {"rotation": (0.81915, 0, 0, -0.57358)},
        "l_hand_03_02": {"rotation": (0.73728, 0, 0, -0.67559)},
        "l_hand_03_03": {"rotation": (0.86603, 0, 0, -0.5)},
        "l_hand_05_01": {"rotation": (0.96593, 0, 0, -0.25882)},
        "l_hand_05_02": {"rotation": (0.96593, 0, 0, -0.25882)},
        "l_hand_05_03": {"rotation": (0.9763, 0, 0, -0.21644)},
        "l_hand_03b_01": {"rotation": (0.81915, 0, 0, -0.57358)},
        "l_hand_03b_02": {"rotation": (0.73728, 0, 0, -0.67559)},
        "l_hand_03b_03": {"rotation": (0.86603, 0, 0, -0.5)},
        "r_arm_Shoulder": {"rotation": (0.89638, 0.37514, -0.13612, -0.19298)},
        "r_arm_Elbow": {"rotation": (0.97691, -0.19776, 0.05429, -0.06)},
        "r_arm_Wrist": {"rotation": (0.99021, -0.04297, -0.10331, 0.0835)},
        "r_hand_03_01": {"rotation": (0.69782, 0, 0, -0.71627)},
        "r_hand_03_02": {"rotation": (0.844, 0, 0, -0.53634)},
        "r_hand_03_03": {"rotation": (0.87678, 0, 0, -0.4809)},
        "r_hand_03b_01": {"rotation": (0.72998, 0, 0, -0.68346)},
        "r_hand_03b_02": {"rotation": (0.86601, 0, 0, -0.50003)},
        "r_hand_03b_03": {"rotation": (0.93844, 0, 0, -0.34545)},
        "neck_01_02": {"rotation": (0.9981, 0, 0, 0.06166)},
    },
    "Fists on hips": {
        "ROOT": {"rotation": (1, 0, 0, 0), "location": (0.00447, 0, 0)},
        "l_leg_Hip": {"rotation": (0.99879, 0.0055, -0.04832, 0.00722)},
        "l_leg_Knee": {"rotation": (0.99885, -0.00683, 0.00032, -0.0475)},
        "l_leg_Ankle": {"rotation": (0.99721, 0.05569, -0.01642, -0.04693)},
        "r_leg_Hip": {"rotation": (0.9982, 0.00415, -0.04845, 0.03523)},
        "r_leg_Knee": {"rotation": (0.99885, -0.00683, 0.00032, -0.04749)},
        "r_leg_Ankle": {"rotation": (0.99794, 0.04942, 0.03046, 0.0273)},
        "spine_01": {"rotation": (0.99975, 0, 0, -0.02228)},
        "spine_02": {"rotation": (0.99999, 0, 0, 0.00463)},
        "l_arm_Shoulder": {"rotation": (0.8169, -0.54932, -0.15685, -0.07944)},
        "l_arm_Elbow": {"rotation": (0.64857, 0.23004, 0.68387, -0.24241)},
        "l_arm_Wrist": {"rotation": (0.90543, 0.0832, -0.27291, 0.31432)},
        "l_hand_03_01": {"rotation": (0.81915, 0, 0, -0.57358)},
        "l_hand_03_02": {"rotation": (0.73728, 0, 0, -0.67559)},
        "l_hand_03_03": {"rotation": (0.86603, 0, 0, -0.5)},
        "l_hand_05_01": {"rotation": (0.96593, 0, 0, -0.25882)},
        "l_hand_05_02": {"rotation": (0.96593, 0, 0, -0.25882)},
        "l_hand_05_03": {"rotation": (0.9763, 0, 0, -0.21644)},
        "l_hand_03b_01": {"rotation": (0.81915, 0, 0, -0.57358)},
        "l_hand_03b_02": {"rotation": (0.73728, 0, 0, -0.67559)},
        "l_hand_03b_03": {"rotation": (0.86603, 0, 0, -0.5)},
        "r_arm_Shoulder": {"rotation": (0.8169, -0.54932, -0.15685, -0.07944)},
        "r_arm_Elbow": {"rotation": (0.64707, 0.23422, 0.68229, -0.24683)},
        "r_arm_Wrist": {"rotation": (0.90822, 0.07981, -0.2637, 0.31501)},
        "r_hand_03_01": {"rotation": (0.81915, 0, 0, -0.57358)},
        "r_hand_03_02": {"rotation": (0.73728, 0, 0, -0.67559)},
        "r_hand_03_03": {"rotation": (0.86603, 0, 0, -0.5)},
        "r_hand_05_01": {"rotation": (0.96593, 0, 0, -0.25882)},
        "r_hand_05_02": {"rotation": (0.96593, 0, 0, -0.25882)},
        "r_hand_05_03": {"rotation": (0.9763, 0, 0, -0.21644)},
        "r_hand_03b_01": {"rotation": (0.81915, 0, 0, -0.57358)},
        "r_hand_03b_02": {"rotation": (0.73728, 0, 0, -0.67559)},
        "r_hand_03b_03": {"rotation": (0.86603, 0, 0, -0.5)},
        "neck_01_02": {"rotation": (0.9993, 0, 0, -0.03736)},
    },
}

POSES = [
    ("Standing", "Relaxed, arms by the sides", {**DOWN, **LEGS}, "feet"),
    ("Hands on hips", "Legs apart, elbows out, hands on the hips", {
        "spine_01": (-0.03, 0, 1), **side_of(ON_HIP, "l"), **side_of(ON_HIP, "r"), **WIDE}, "feet", {"X": "grip"}),
    ("Waving", "Right hand up, palm forward, in a friendly wave", {
        **DOWN, "r_arm_Shoulder": (0.15, 1, 0.2), "r_arm_Elbow": (0.2, 0.15, 1), "r_arm_Wrist": ((0.05, 0.3, 1), (1, 0, 0)),
        "neck_01_02": (0.05, 0.12, 1), **LEGS}, "feet", {"r": "open"}),
    ("Pointing", "Right finger pointing ahead, left hand on the hip, leaning back a little", {
        "spine_01": (-0.12, 0, 1), "spine_02": (-0.08, 0, 1), "neck_01_02": (0.18, 0, 1),
        "r_arm_Shoulder": (1, 0.2, 0.2), "r_arm_Elbow": (1, 0.08, 0.18), "r_arm_Wrist": ((1, 0, 0.12), (0, -0.5, -1)),
        **side_of(ON_HIP, "l"),
        "l_leg_Hip": (0.15, 0.12, -1), "r_leg_Hip": (-0.12, 0.1, -1), "X_leg_Knee": (-0.02, 0.04, -1), "X_leg_Ankle": (1, 0.05, -0.6)},
        "feet", {"r": "point", "l": "grip"}),
    ("Salute", "Right hand flat at the brow", {
        **DOWN, "r_arm_Shoulder": (0.3, 1, 0.18), "r_arm_Elbow": (0.3, -0.6, 1), "r_arm_Wrist": ((0.15, -1, 0.15), (0.35, 0.2, -1)),
        "X_leg_Hip": (0, 0.04, -1), "X_leg_Knee": (0, 0, -1), "X_leg_Ankle": (1, 0, -0.6)}, "feet", {"r": "flat"}),
    ("Arms raised", "Both arms up, palms facing in, celebrating", {
        "spine_02": (-0.08, 0, 1), "neck_01_02": (-0.25, 0, 1),
        "X_arm_Shoulder": (0.1, 0.5, 1), "X_arm_Elbow": (0.05, 0.25, 1), "X_arm_Wrist": ((0, 0.12, 1), (0, -1, 0)),
        "X_leg_Hip": (0, 0.15, -1), "X_leg_Knee": (0, 0.05, -1), "X_leg_Ankle": (1, 0, -0.6)}, "feet", {"X": "open"}),
    ("Thumbs up", "Right fist forward with the thumb up", {
        **DOWN, "r_arm_Shoulder": (0.5, 0.2, -1), "r_arm_Elbow": (1, 0, 0.5), "r_arm_Wrist": ((1, -0.1, 0.3), (0, -1, 0)),
        "neck_01_02": (0.05, 0.08, 1), **LEGS}, "feet", {"r": "thumb"}),
    ("Arms crossed", "Arms folded across the chest", {
        "spine_01": (-0.04, 0, 1),
        "X_arm_Shoulder": (0.95, 0.2, -1), "r_arm_Elbow": (0.2, -1, 0.3), "l_arm_Elbow": (0.3, -1, 0.15),
        "X_arm_Wrist": ((0.1, -1, 0.05), (-0.5, 0, -1)), **WIDE}, "feet", {"X": "grip"}),
    ("Hero", "Chest out, chin up, right fist to the sky, left fist on the hip", {
        "spine_01": (-0.06, 0, 1), "spine_02": (-0.05, 0, 1), "neck_01_02": (-0.2, 0, 1),
        "r_arm_Shoulder": (0.1, 0.35, 1), "r_arm_Elbow": (0.05, 0.12, 1), "r_arm_Wrist": ((0, 0.05, 1), (0, -1, 0)),
        **side_of(ON_HIP, "l"), **WIDE}, "feet", {"X": "fist"}),
    ("Running", "Mid-stride, arms pumping", {
        "spine_01": (0.18, 0, 1), "spine_02": (0.08, 0, 1), "neck_01_02": (-0.1, 0, 1),
        "l_arm_Shoulder": (0.55, 0.12, -1), "l_arm_Elbow": (1, -0.05, 0.55), "l_arm_Wrist": ((1, -0.1, 0.4), (0, -1, 0)),
        "r_arm_Shoulder": (-0.6, 0.15, -1), "r_arm_Elbow": (0.25, 0, -1), "r_arm_Wrist": ((0.6, -0.05, -0.6), (0, -1, 0)),
        "r_leg_Hip": (0.85, 0.05, -0.55), "r_leg_Knee": (-0.15, 0, -1), "r_leg_Ankle": (1, 0, -0.4),
        "l_leg_Hip": (-0.45, 0.05, -1), "l_leg_Knee": (-1, 0, -0.55), "l_leg_Ankle": (-0.2, 0, -1)},
        {"l_leg_Ball": 0.03}, {"X": "grip"}),
    ("Thinking", "Hand to the chin", {
        "X_arm_Shoulder": (0.25, 0.12, -1), "X_arm_Elbow": (0.6, -1, 0.05), "X_arm_Wrist": (0.3, -1, 0),
        "r_arm_Shoulder": (0.5, 0.12, -1), "r_arm_Elbow": (0.4, -0.45, 1), "r_arm_Wrist": (0.4, -0.3, 1),
        "neck_01_02": (0.25, 0.1, 1), **LEGS}, "feet", {"r": "half"}),
    ("Sitting on a seat", "Knees bent, hands on the knees (add a seat)", {
        "spine_01": (0.05, 0, 1), "X_arm_Shoulder": (0.45, 0.2, -1), "X_arm_Elbow": (1, 0.05, -0.45), "X_arm_Wrist": ((1, 0, -0.5), (0, 0, -1)),
        "X_leg_Hip": (1, 0.12, 0), "X_leg_Knee": (0.05, 0, -1), "X_leg_Ankle": (1, 0, -0.5)}, "feet"),
    ("Sitting on the ground", "Knees up, forearms resting on them", {
        "spine_01": (0.25, 0, 1), "spine_02": (0.2, 0, 1), "neck_01_02": (-0.05, 0, 1),
        "X_arm_Shoulder": (0.85, 0.3, -0.55), "X_arm_Elbow": (1, -0.05, -0.05), "X_arm_Wrist": ((0.6, 0, -1), (-0.3, -1, 0)),
        "X_leg_Hip": (1, 0.25, 0.55), "X_leg_Knee": (0.35, 0, -1), "X_leg_Ankle": (1, 0, -0.4)}, {"l_leg_Hip": 0.12, "r_leg_Hip": 0.12}),
    # a player 2026-12-08 (Zapper) tried to pose this with Move hands and feet: thighs out and forward, the shins
    # crossed in front (the right one in front), feet under the other knee, hands resting on the knees
    ("Sitting cross-legged", "On the ground, legs crossed, hands on the knees", {
        "spine_01": (0.12, 0, 1), "spine_02": (0.06, 0, 1), "neck_01_02": (0.08, 0, 1),
        "X_arm_Shoulder": (0.3, 0.32, -1), "X_arm_Elbow": (0.75, 0.28, -0.6), "X_arm_Wrist": ((0.7, 0.3, -0.65), (0, 0, -1)),
        "X_leg_Hip": (0.6, 0.78, -0.08), "X_leg_Ankle": (0.5, -0.6, -0.35),
        "r_leg_Knee": (0.3, -1, -0.12), "l_leg_Knee": (0.1, -1, -0.02)},
        {"l_leg_Hip": 0.11, "r_leg_Hip": 0.11}, {"X": "relaxed"}),
    ("Kneeling", "On one knee", {
        "spine_01": (0.08, 0, 1), "X_arm_Shoulder": (0.05, 0.18, -1), "X_arm_Elbow": (0.2, 0.06, -1),
        "l_arm_Shoulder": (0.55, 0.15, -1), "l_arm_Elbow": (1, -0.15, -0.1),
        "l_leg_Hip": (1, 0.12, -0.05), "l_leg_Knee": (0.05, 0, -1), "l_leg_Ankle": (1, 0, -0.5),
        "r_leg_Hip": (0.15, 0.08, -1), "r_leg_Knee": (-1, 0, -0.08), "r_leg_Ankle": (-0.35, 0, -1)}, {"r_leg_Knee": 0.06, "l_leg_Ball": 0.026}),
    # owner 2026-11-25: more hero poses, from reference pictures he sent
    ("Ground strike", "A hero's landing: one knee low, fist driven down, the other arm thrown back, head bowed",
     {"bones": POSE_BONES["Ground strike"]}, None),
    ("Hovering", "Floating off the ground, one leg bent, toes down, arms loose at the sides",
     {"bones": POSE_BONES["Hovering"]}, None),
    ("Fists on hips", "Feet wide, chest out, fists on the hips",
     {"bones": POSE_BONES["Fists on hips"]}, None),
    ("Ready crouch", "Down on the right knee, right fist on the ground, left arm across the raised knee", {
        "spine_01": (0.2, 0, 1), "spine_02": (0.55, 0, 1), "spine_Top": (0.7, 0, 1),
        "neck_01_01": (0.3, 0, 1), "neck_01_02": (0, 0, 1),
        "r_arm_Shoulder": (0.25, 0.1, -1), "r_arm_Elbow": (0.1, 0.05, -1), "r_arm_Wrist": ((0, 0, -1), (-1, 0, 0)),
        "l_arm_Shoulder": (0.8, 0.2, -0.6), "l_arm_Elbow": (0.8, -0.5, -0.2), "l_arm_Wrist": ((0.6, -0.6, -0.5), (0, 0, -1)),
        "l_leg_Hip": (1, 0.25, 0.5), "l_leg_Knee": (0.05, 0, -1), "l_leg_Ankle": (1, 0.1, -0.45),
        "r_leg_Hip": (1, 0.2, -0.8), "r_leg_Knee": (-1, 0, 0.12), "r_leg_Ankle": (-1, 0, -0.4)},
        {"r_leg_Knee": 0.06, "l_leg_Ball": 0.026, "r_leg_Ball": 0.05, "r_arm_Wrist": 0.12}, {"r": "fist"},
        {"plant": {"joint": "r_arm_Wrist", "height": 0.12, "lean": {"spine_01": (0.5, 0, 1), "spine_02": (1.7, 0, 1), "spine_Top": (4, 0, 1), "neck_01_01": (1.2, 0, 1)}}}),
    ("Flying", "In flight: body level, right arm reaching ahead, left fist back, legs trailing", {
        "neck_01_02": (0.5, 0, 1),
        "r_arm_Shoulder": (1, 0.1, 0.5), "r_arm_Elbow": (1, 0.05, 0.5), "r_arm_Wrist": ((1, 0, 0.5), (0, 0, -1)),
        "l_arm_Shoulder": (-0.5, 0.8, -0.25), "l_arm_Elbow": (-0.8, 0.4, -0.2), "l_arm_Wrist": ((-0.8, 0.4, -0.2), (0, -1, 0)),
        "l_leg_Hip": (-0.9, 0.08, -0.45), "l_leg_Knee": (-1, 0.03, -0.35), "l_leg_Ankle": (-1, 0, -0.3),
        "r_leg_Hip": (-0.75, 0.1, -0.7), "r_leg_Knee": (-1, 0, -0.1), "r_leg_Ankle": (-1, 0, -0.2)},
        {"spine_01": 1.3}, {"r": "flat", "l": "fist"}, {"pitch": 65}),
    ("T-pose", "Arms straight out to the sides", {
        "X_arm_Shoulder": (0, 1, 0), "X_arm_Elbow": (0, 1, 0), "X_arm_Wrist": ((0, 1, 0), (0, 0, -1)),
        "X_leg_Hip": (0, 0.05, -1), "X_leg_Knee": (0, 0, -1), "X_leg_Ankle": (1, 0, -0.6)}, "feet", {"X": "open"}),
]


def poses_dir():
    exp = LINK.get("exports")
    base = os.path.dirname(exp) if exp else os.path.join(os.path.expanduser("~"), "Documents", "Harmonious Save Editor")
    return os.path.join(base, "Poses")


def saved_poses():
    d = poses_dir()
    try:
        return sorted(f[:-5] for f in os.listdir(d) if f.lower().endswith(".json"))
    except OSError:
        return []


_POSE_ITEMS = []


def pose_items(self, context):
    """Ready-made poses, then the ones saved in the Poses folder (Blender needs the list kept alive)."""
    global _POSE_ITEMS
    items = [("ready:" + p[0], p[0], p[1]) for p in POSES]
    for n in saved_poses():
        items.append(("saved:" + n, n + " (saved)", "Your saved pose " + n))
    _POSE_ITEMS = items
    return items


def body_frame(arm):
    """The traveller's forward, left and up directions in world space, from the rest skeleton."""
    import mathutils
    W = arm.matrix_world
    b = arm.data.bones
    left = (W @ b["l_leg_Hip"].head_local) - (W @ b["r_leg_Hip"].head_local)
    up = mathutils.Vector((0, 0, 1))
    left = (left - up * left.dot(up)).normalized()
    fwd = up.cross(left).normalized()   # left-handed check below
    toe = (W @ b["l_leg_Toe"].head_local) - (W @ b["l_leg_Ankle"].head_local)
    if toe.dot(fwd) < 0:
        fwd = -fwd
    return fwd, left, up


def clear_pose(arm):
    if reach_on(arm):   # the handles go back with the limbs
        set_reach(arm, False)
        clear_pose(arm)
        set_reach(arm, True)
        return
    clear_free_joints(arm)   # their ranges come back with the next apply_natural (Reset pose, a pose)
    for pb in arm.pose.bones:
        pb.location = (0, 0, 0)
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.rotation_euler = (0, 0, 0)
        pb.scale = (1, 1, 1)
    bpy.context.view_layer.update()


HAND_SHAPES = {   # curl of the fingers, of the thumb, and fingers left straight ("index": the one nearest the thumb)
    "open": (0.0, 0.0, ()), "relaxed": (0.25, 0.15, ()), "half": (0.5, 0.35, ()), "fist": (1.0, 1.0, ()),
    "point": (1.0, 0.8, ("index",)), "thumb": (1.0, -0.6, ()), "flat": (0.05, 0.0, ()), "grip": (0.75, 0.6, ()),
}


def shape_hand(arm, side, shape):
    if shape is None:
        return
    if isinstance(shape, tuple):
        curl, thumb, straight = shape
    elif shape in HAND_SHAPES:
        curl, thumb, straight = HAND_SHAPES[shape]
    else:
        curl, thumb, straight = float(shape), float(shape) * 0.6, ()
    f = hand_frame(arm, side)
    keep = set()
    if f is not None and "index" in straight and f["chains"]:
        keep.add(f["chains"][0])
    set_curl(arm, side, curl, thumb=thumb, keep=keep)
    for c in keep:
        for pb in finger_bones(arm, side, c):
            curl_bone(arm, pb, 0.0)


def _turn(arm, pb, axis, angle, pivot=None):
    """Turn a pose bone (and what hangs from it) round a world axis through its head."""
    import mathutils
    W, Wi = arm.matrix_world, arm.matrix_world.inverted()
    m = W @ pb.matrix
    head = m.to_translation() if pivot is None else pivot
    R = mathutils.Matrix.Rotation(angle, 4, axis)
    pb.matrix = Wi @ (mathutils.Matrix.Translation(head) @ R @ mathutils.Matrix.Translation(-head) @ m)
    bpy.context.view_layer.update()


def _signed_angle(a, b, axis):
    import math
    a = a - axis * a.dot(axis)
    b = b - axis * b.dot(axis)
    if a.length < 1e-6 or b.length < 1e-6:
        return 0.0
    a.normalize()
    b.normalize()
    return math.atan2(axis.dot(a.cross(b)), max(-1.0, min(1.0, a.dot(b))))


def _now(arm, pb, v_world_rest):
    """A direction fixed to a bone, at rest in world space, where the bone has it now."""
    W3 = arm.matrix_world.to_3x3()
    rest = W3 @ pb.bone.matrix_local.to_3x3()
    cur = W3 @ pb.matrix.to_3x3()
    return (cur @ (rest.inverted() @ v_world_rest)).normalized()


def apply_ready_pose(arm, name, spec=None):
    """Aim each bone's line where the pose says (parents first). An upper arm or thigh is also twisted so its elbow or
    knee bends the way a real one does towards the pose's forearm or shin, and the forearm is twisted so the palm faces
    where the pose says (owner 2026-11-13: hands faced the wrong way, the wave looked like a salute of the wrong kind)."""
    import mathutils
    if spec is None:     # Animate gives its own (a step of a run)
        spec = next((p for p in POSES if p[0] == name), None)
    if spec is None:
        return False
    if "bones" in spec[2]:   # a hand-made pose
        return bool(apply_pose_data(arm, {"bones": spec[2]["bones"]}))
    state = {"aims": spec[2]}
    contacts = spec[3]
    opts = spec[5] if len(spec) > 5 else {}
    clear_pose(arm)
    fwd, left, up = body_frame(arm)
    W = arm.matrix_world
    bones = arm.pose.bones
    rest_bones = arm.data.bones
    frames = {s: hand_frame(arm, s) for s in ("l", "r")}

    def entry(bone):
        side = bone[0] if bone[:2] in ("l_", "r_") else ""
        generic = "X_" + bone[2:] if side else bone
        return state["aims"].get(bone) or state["aims"].get(generic), side

    def world(t, side):
        out = left if side != "r" else -left
        return (fwd * t[0] + out * t[1] + up * t[2]).normalized()

    def target(bone):
        t, side = entry(bone)
        if t is None:
            return None
        if isinstance(t[0], (tuple, list)):
            t = t[0]
        return world(t, side)

    def palm(bone):
        t, side = entry(bone)
        if t is None or not isinstance(t[0], (tuple, list)) or len(t) < 2:
            return None
        return world(t[1], side)

    def pos(n):
        return W @ bones[n].head

    def aim(bone, aim_at, t):
        pb = bones[bone]
        v = pos(aim_at) - pos(bone)
        if v.length < 1e-6:
            return
        q = v.normalized().rotation_difference(t)
        axis, angle = q.axis, q.angle
        if angle > 1e-5:
            _turn(arm, pb, axis, angle)

    def bend_twist(parent, joint, end, back):
        """Twist the parent bone round its own line so the joint's one-way bend points at the pose's next line."""
        t = target(joint)
        if t is None or bones.get(end) is None:
            return
        u = (pos(joint) - pos(parent)).normalized()
        want = u.cross(t)   # turning the joint's bend axis the positive way carries the line from u towards t
        if want.length < 0.4:   # (nearly) straight: a twist would only throw the joint sideways
            return
        d = (W @ rest_bones[end].head_local) - (W @ rest_bones[joint].head_local)
        b = d.cross(fwd) if not back else fwd.cross(d)
        if b.length < 1e-6:
            return
        now = _now(arm, bones[joint], b.normalized())
        ang = _signed_angle(now, want.normalized(), u)
        if abs(ang) > 1e-4:
            _turn(arm, bones[parent], u, ang)

    def palm_twist(side):
        """Twist the forearm round its line so the palm faces the pose's way."""
        wrist = "%s_arm_Wrist" % side
        elbow = "%s_arm_Elbow" % side
        want = palm(wrist)
        f = frames.get(side)
        if want is None or f is None or bones.get(wrist) is None:
            return
        line = (pos(wrist) - pos(elbow)).normalized()
        shoulder = "%s_arm_Shoulder" % side
        upper = (pos(elbow) - pos(shoulder)).normalized()
        if upper.dot(line) > 0.9:
            # a straight arm turns at the shoulder too, so the forearm doesn't twist further than a real one can
            ang = _signed_angle(_now(arm, bones[wrist], f["n"]), want, line)
            if abs(ang) > 0.6:
                _turn(arm, bones[shoulder], upper, ang * 0.5)
                line = (pos(wrist) - pos(elbow)).normalized()
        now = _now(arm, bones[wrist], f["n"])
        ang = _signed_angle(now, want, line)
        if abs(ang) > 1e-4:
            _turn(arm, bones[elbow], line, ang)

    def run(aims, ground):
        """Puts the whole pose on from rest and stands it on the floor."""
        import math
        state["aims"] = aims
        clear_pose(arm)
        root, hips = bones.get("ROOT"), bones.get("spine_01")
        if opts.get("pitch") and root is not None and hips is not None:
            # round the hips, head forward. The axis is worked out from up and forward: the real skeleton's "l_" side
                # is at -X (it is turned to face Blender's front view), so its left is not where a stand-in's was and
                # the first Flying leaned over backwards (owner 2026-11-25)
                _turn(arm, root, up.cross(fwd).normalized(), math.radians(opts["pitch"]), pivot=W @ hips.head)
        if opts.get("pelvis") and root is not None and bones.get("l_leg_Hip") is not None and bones.get("r_leg_Hip") is not None:
            # Animate: the hips turn (round up) and tip (round forward) by themselves, between the two hip joints
            for axis, angle in ((up, opts["pelvis"][0]), (fwd, opts["pelvis"][1])):
                if abs(angle) > 1e-4:
                    _turn(arm, root, axis, angle, pivot=(W @ bones["l_leg_Hip"].head + W @ bones["r_leg_Hip"].head) / 2)
        for key in POSE_ORDER:
            for bone in ([key.replace("X_", s + "_", 1) for s in ("l", "r")] if key.startswith("X_") else [key]):
                pb, aim_at = bones.get(bone), POSE_AIM.get(key, "").replace("X_", bone[:2], 1)
                t = target(bone)
                if pb is None or t is None or bones.get(aim_at) is None:
                    continue
                aim(bone, aim_at, t)
                side = bone[0]
                if bone.endswith("_arm_Shoulder"):
                    bend_twist(bone, "%s_arm_Elbow" % side, "%s_arm_Wrist" % side, False)
                elif bone.endswith("_leg_Hip"):
                    bend_twist(bone, "%s_leg_Knee" % side, "%s_leg_Ankle" % side, True)
                elif bone.endswith("_arm_Elbow"):
                    palm_twist(side)
                elif bone.endswith("_arm_Wrist"):
                    # the wrist's bend moves the palm a little: settle the forearm's twist and the wrist together
                    for _ in range(3):
                        palm_twist(side)
                        aim(bone, aim_at, t)
        if ground:
            touch_down(arm, ground)

    plant = opts.get("plant")
    if plant and isinstance(contacts, dict) and bones.get(plant["joint"]) is not None:
        # A hand on the floor (owner 2026-11-25: the fist hung in the air, the body folded double): how far the
        # chest must lean depends on the traveller's own arms and legs, so the lean is found, between the pose's own
        # and the furthest it allows, with the feet kept on the floor. Travellers whose arms are too short stop at
        # the furthest lean.
        import math
        feet = {k: v for k, v in contacts.items() if k != plant["joint"]}

        def leaned(k):
            aims = dict(spec[2])
            for bone, far in plant["lean"].items():
                near = spec[2][bone]
                a0, a1 = math.atan2(near[0], near[2]), math.atan2(far[0], far[2])
                a = a0 + (a1 - a0) * k
                aims[bone] = (math.sin(a), 0, math.cos(a))
            return aims

        def gap(k):
            run(leaned(k), feet)
            return (W @ bones[plant["joint"]].head).z - plant["height"]

        lo, hi = 0.0, 1.0
        if gap(lo) <= 0:
            k = lo
        elif gap(hi) >= 0:
            k = hi
        else:
            for _ in range(5):   # each try poses the whole body again: to about 2 cm
                k = (lo + hi) / 2
                if gap(k) > 0:
                    lo = k
                else:
                    hi = k
            k = hi
        run(leaned(k), feet)
        arm["harmonious_plant"] = round(k, 3)
    else:
        run(spec[2], contacts)
    for pb in bones:   # bones only turn (the body keeps its proportions)
        if not free_bone(pb):
            pb.location = (0, 0, 0)
        pb.scale = (1, 1, 1)
    return True


def touch_down(arm, contacts):
    """Lower (or raise) the whole traveller so the pose's ground contacts touch the floor."""
    import mathutils
    W, Wi, bones = arm.matrix_world, arm.matrix_world.inverted(), arm.pose.bones
    rest = {n: (W @ arm.data.bones[n].head_local).z for n in FEET if arm.data.bones.get(n)}
    want = {n: rest[n] for n in rest} if contacts == "feet" else contacts
    drop = min(((W @ bones[n].head).z - h for n, h in want.items() if bones.get(n) is not None), default=0)
    root = bones.get("ROOT")
    if root is not None and abs(drop) > 1e-4:
        m = W @ root.matrix
        root.matrix = Wi @ (mathutils.Matrix.Translation((0, 0, -drop)) @ m)
        bpy.context.view_layer.update()


def _is_cape(pb):
    return pb.name.lower().startswith("cape_")


def drape_capes(arm, margin=0.04):
    """A cape hangs from the upper back (three chains of six joints, ~1.45 m on the owner's Korvax): in a low pose its
    joints keep hanging and go through the floor, and lift_clear then stood the whole traveller on its cape (Sitting on
    the ground floated 0.85 m up, 2026-12-09). Each joint that would go under the floor is bent so the rest of the
    chain lies along it, going the way the cape already went (else away from the body)."""
    import mathutils
    W, Wi, bones = arm.matrix_world, arm.matrix_world.inverted(), arm.pose.bones
    tops = [pb for pb in bones if _is_cape(pb) and not (pb.parent and _is_cape(pb.parent))]
    if not tops:
        return 0
    bpy.context.view_layer.update()
    root = bones.get("ROOT")
    mid = W @ (root.head if root is not None else mathutils.Vector())
    floor = W.translation.z
    n = 0
    for pb in tops:
        while pb is not None:
            kids = [c for c in pb.children if _is_cape(c)]
            if not kids:
                break
            kid = kids[0]
            h, c = W @ pb.head, W @ kid.head
            if c.z < floor + margin:
                d = c - h
                length = d.length
                flat = mathutils.Vector((d.x, d.y, 0))
                if flat.length < 1e-3:
                    flat = mathutils.Vector((h.x - mid.x, h.y - mid.y, 0))
                if flat.length > 1e-3 and length > 1e-4:
                    flat.normalize()
                    dz = max(-length, min(0.0, floor + margin - h.z))
                    want = flat * (length * length - dz * dz) ** 0.5 + mathutils.Vector((0, 0, dz))
                    q = d.normalized().rotation_difference(want.normalized())
                    turn = (mathutils.Matrix.Translation(h) @ q.to_matrix().to_4x4()
                            @ mathutils.Matrix.Translation(-h))
                    pb.matrix = Wi @ (turn @ (W @ pb.matrix))
                    bpy.context.view_layer.update()
                    n += 1
            pb = kid
    return n


def lift_clear(arm):
    """Raise the traveller until no part of the body is under the floor: joints sit inside the body, so a knee or a
    boot's sole can be a few centimetres below a joint that touches (seen on the owner's traveller, 2026-11-25)."""
    import mathutils
    root = arm.pose.bones.get("ROOT")
    bodies = [o for o in bpy.data.objects if o.type == "MESH" and o.parent == arm and o.find_armature() == arm]
    if root is None or not bodies:
        return
    dg = bpy.context.evaluated_depsgraph_get()
    low = None
    for o in bodies:
        e = o.evaluated_get(dg)
        for c in e.bound_box:
            z = (e.matrix_world @ mathutils.Vector(c)).z
            low = z if low is None else min(low, z)
    if low is not None and low < -0.002:
        W, Wi = arm.matrix_world, arm.matrix_world.inverted()
        root.matrix = Wi @ (mathutils.Matrix.Translation((0, 0, -low)) @ (W @ root.matrix))
        bpy.context.view_layer.update()


def pose_data(arm):
    out = {"harmonious_pose": 1, "bones": {}}
    for pb in arm.pose.bones:
        if is_handle(pb.name):
            continue
        # what shows (the IK's result when the handles are on), as this joint's own turn
        q = arm.convert_space(pose_bone=pb, matrix=pb.matrix, from_space="POSE", to_space="LOCAL").to_quaternion()
        if abs(q.w - 1) > 1e-6 or (free_bone(pb) and pb.location.length > 1e-6):
            e = {"rotation": [round(x, 6) for x in q]}
            if free_bone(pb):
                e["location"] = [round(x, 6) for x in pb.location]
            out["bones"][pb.name] = e
    return out


def apply_pose_data(arm, data):
    clear_pose(arm)
    n = 0
    for name, e in (data.get("bones") or {}).items():
        pb = arm.pose.bones.get(name)
        if pb is None:
            continue
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = e.get("rotation", (1, 0, 0, 0))
        if "location" in e and free_bone(pb):
            pb.location = e["location"]
        n += 1
    bpy.context.view_layer.update()
    return n


def pose_traveller(context, key):
    """Puts the pose on with the joint limits off, then turns them on again (also when the pose can't be read)."""
    arm = find_traveller()
    reach = arm is not None and reach_on(arm)
    if reach:
        set_reach(arm, False)
    try:
        return _pose_traveller(context, key)
    finally:
        if arm is not None:
            apply_natural(arm)
            bpy.context.view_layer.update()
            # the limits can move a leg a little: the feet touch the floor again
            spec = next((p for p in POSES if "ready:" + p[0] == key), None)
            if spec is not None and spec[3]:
                touch_down(arm, spec[3])
                drape_capes(arm)
                lift_clear(arm)
            if reach:
                set_reach(arm, True)


def _pose_traveller(context, key):
    arm = find_traveller()
    if arm is None:
        return "Import your traveller first"
    clear_free_joints(arm)
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
    natural_mute(arm, True)
    kind, _, name = key.partition(":")
    if kind == "ready":
        if not apply_ready_pose(arm, name):
            return "There's no pose called " + name
    else:
        try:
            with open(os.path.join(poses_dir(), name + ".json"), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as error:
            return "Couldn't read the pose %s: %s" % (name, error)
        if not apply_pose_data(arm, data):
            return "The pose %s has no bones this traveller has" % name
        follow_fingers(arm, keep=set((data.get("bones") or {}).keys()))
        apply_natural(arm)
        return ""
    spec = next((p for p in POSES if p[0] == name), None)
    if spec is not None and "bones" in spec[2]:   # a hand-made pose brings its own fingers
        follow_fingers(arm, keep=set(spec[2]["bones"].keys()))
        apply_natural(arm)
        return ""
    follow_fingers(arm)
    apply_natural(arm)
    # the hands' shapes go on the fingers' hinges, which apply_natural has just set up
    hands = spec[4] if spec is not None and len(spec) > 4 else {}
    for side in ("l", "r"):
        shape = hands.get(side, hands.get("X", "relaxed"))
        shape_hand(arm, side, shape)
        curl = HAND_SHAPES.get(shape, (0,))[0] if isinstance(shape, str) else 0.0
        context.scene["harmonious_curl_" + side] = float(curl)
    bpy.context.view_layer.update()
    return ""


_POSING = {"busy": False}


# Which pose a traveller is in is kept on the traveller (owner 2026-11-23: with several in a file, clicking another one
# still showed the first one's pose, as if the click hadn't taken). The Poses panel's dropdown is labelled from it.
POSE_KEY = "harmonious_pose_key"


def remember_pose(arm, key):
    if arm is not None:
        if key:
            arm[POSE_KEY] = key
        elif POSE_KEY in arm:
            del arm[POSE_KEY]


def pose_label(arm):
    """The pose a traveller was last put in, for the dropdown: its name, or that it has none yet."""
    kind, _, name = str(arm.get(POSE_KEY) or "").partition(":") if arm is not None else ("", "", "")
    if not name:
        return "No pose yet"
    return name + (" (saved)" if kind == "saved" else "")


def pose_changed(self, context):
    """Picking a pose in the list puts it on straight away (owner 2026-11-13: no separate Pose button)."""
    if _POSING["busy"] or find_traveller() is None:
        return
    _POSING["busy"] = True
    try:
        key = self.harmonious_pose
        err = pose_traveller(context, key)
        if not err:
            remember_pose(find_traveller(), key)
        set_status(err or ("Posed: " + key.partition(":")[2]))
    finally:
        _POSING["busy"] = False


class HARMONIOUS_OT_pose_pick(bpy.types.Operator):
    """The Poses dropdown: a pose for the traveller being worked on."""
    bl_idname = "harmonious.pose_pick"
    bl_label = "Pose"
    bl_description = "Pick a pose and the traveller takes it at once: ready-made ones, then yours from the Poses folder"
    bl_options = {"REGISTER", "UNDO"}
    pose: bpy.props.EnumProperty(name="Pose", items=pose_items)

    @classmethod
    def poll(cls, context):
        return find_traveller() is not None

    def execute(self, context):
        arm, key = find_traveller(), self.pose
        _POSING["busy"] = True   # the scene's list follows, without posing a second time
        try:
            err = pose_traveller(context, key)
            if err:
                self.report({"ERROR"}, err)
                return {"CANCELLED"}
            remember_pose(arm, key)
            try:
                context.scene.harmonious_pose = key
            except TypeError:
                pass
        finally:
            _POSING["busy"] = False
        set_status("Posed %s: %s" % (traveller_label(arm), key.partition(":")[2]))
        return {"FINISHED"}


class HARMONIOUS_OT_pose(bpy.types.Operator):
    bl_idname = "harmonious.pose"
    bl_label = "Pose"
    bl_description = "Put the traveller in the pose picked above (you can change any bone after)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return find_traveller() is not None

    def execute(self, context):
        key = context.scene.harmonious_pose
        err = pose_traveller(context, key)
        if err:
            self.report({"ERROR"}, err)
            return {"CANCELLED"}
        remember_pose(find_traveller(), key)
        set_status("Posed: " + key.partition(":")[2])
        return {"FINISHED"}


class HARMONIOUS_OT_pose_reset(bpy.types.Operator):
    bl_idname = "harmonious.pose_reset"
    bl_label = "Reset pose"
    bl_description = "Put every bone back where the traveller was imported"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return find_traveller() is not None

    def execute(self, context):
        arm = find_traveller()
        clear_pose(arm)
        apply_natural(arm)   # joints Move hands and feet left free get their ranges back
        remember_pose(arm, None)
        for side in ("l", "r"):
            context.scene["harmonious_curl_" + side] = 0.0
            arm["harmonious_curl_" + side] = 0.0
        set_status("Pose reset")
        return {"FINISHED"}


class HARMONIOUS_OT_pose_save(bpy.types.Operator):
    bl_idname = "harmonious.pose_save"
    bl_label = "Save my pose"
    bl_description = "Keep this pose in the Poses folder to use again or share; it fits any traveller"
    name: bpy.props.StringProperty(name="Name", default="My pose")

    @classmethod
    def poll(cls, context):
        return find_traveller() is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        name = "".join(c for c in self.name.strip() if c not in '<>:"/\\|?*').strip() or "My pose"
        d = poses_dir()
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, name + ".json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(pose_data(find_traveller()), f, indent=1)
        _POSING["busy"] = True   # it's already on: just show it in the list
        try:
            context.scene.harmonious_pose = "saved:" + name
            remember_pose(find_traveller(), "saved:" + name)
        finally:
            _POSING["busy"] = False
        set_status("Saved the pose to " + p)
        self.report({"INFO"}, "Saved " + p)
        return {"FINISHED"}


class HARMONIOUS_OT_poses_folder(bpy.types.Operator):
    bl_idname = "harmonious.poses_folder"
    bl_label = "Open the poses folder"
    bl_description = "Your saved poses; put pose files others share here to use them"

    def execute(self, context):
        d = poses_dir()
        os.makedirs(d, exist_ok=True)
        bpy.ops.wm.path_open(filepath=d)
        return {"FINISHED"}


def _posed_glb(context, arm):
    """The traveller as posed now, as a .glb: the pose baked into the mesh, the textures packed in (JPEG), with the
    multi-tool in their hand if they hold one."""
    meshes = traveller_meshes(arm) + [o for o in held_tools(arm) if o.type == "MESH"]
    if not meshes:
        raise RuntimeError("The traveller has no mesh")
    set_glow(arm, context.scene.harmonious_glow)   # glowing lenses and screens go along (as emissive)
    view = context.view_layer
    mode, active = context.mode, view.objects.active
    picked = [o for o in view.objects if o.select_get()]
    path = os.path.join(tempfile.gettempdir(), "harmonious_livelink", "pose.glb")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        if mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for o in view.objects:
            o.select_set(False)
        for m in meshes:
            m.select_set(True)
        view.objects.active = meshes[0]
        opts = dict(filepath=path, export_format="GLB", use_selection=True, export_apply=True, export_skins=False,
                    export_animations=False, export_yup=True, export_image_format="JPEG", export_jpeg_quality=88)
        try:
            bpy.ops.export_scene.gltf(**opts)
        except TypeError:   # an older exporter without some of these
            for k in ("export_jpeg_quality", "export_image_format", "export_animations"):
                opts.pop(k, None)
            bpy.ops.export_scene.gltf(**opts)
    finally:
        for o in view.objects:
            o.select_set(o in picked)
        view.objects.active = active
        if mode == "POSE" and active is not None and active.type == "ARMATURE":
            try:
                bpy.ops.object.mode_set(mode="POSE")
            except RuntimeError:
                pass
    with open(path, "rb") as f:
        return f.read()


def posed_glb(context, arm):
    with all_pieces_shown(arm):   # DryDock gets every part, hidden or not
        return _posed_glb(context, arm)


# ---------------------------------------------------------------- a corvette in 3D (owner, 2026-11-12)
# The editor can't draw a corvette's hull from the game files, but this .blend has it: every visible mesh (Charon
# Forge's parts, instances made real for the export) goes to the editor as one .glb, which the Traveller page turns.
def build_glb(context):
    dg = context.evaluated_depsgraph_get()
    skip = set()
    arm = find_traveller()
    if arm is not None:
        skip.update(traveller_meshes(arm))
        skip.update(held_tools(arm))
    skip.update(o for o in bpy.data.objects if o.get(PREVIEW_TAG) or o.get(GROUND_TAG) or o.get(FILM_TAG))
    coll = bpy.data.collections.new("_harmonious_ship_export")
    context.scene.collection.children.link(coll)
    made = []
    try:
        for inst in dg.object_instances:
            ob = inst.object
            if ob.type != "MESH" or ob.original in skip:
                continue
            src = inst.instance_object if inst.is_instance else ob
            if src is not None and getattr(src.original, "hide_render", False):
                continue
            try:
                me = bpy.data.meshes.new_from_object(ob, preserve_all_data_layers=False, depsgraph=dg)
            except Exception:
                continue
            if not me.polygons:
                bpy.data.meshes.remove(me)
                continue
            o = bpy.data.objects.new("part", me)
            o.matrix_world = inst.matrix_world.copy()
            coll.objects.link(o)
            made.append(o)
        if not made:
            raise RuntimeError("There's nothing to send in this file")
        view = context.view_layer
        mode, active = context.mode, view.objects.active
        picked = [o for o in view.objects if o.select_get()]
        path = os.path.join(tempfile.gettempdir(), "harmonious_livelink", "ship.glb")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            if mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            for o in view.objects:
                o.select_set(False)
            for o in made:
                o.select_set(True)
            view.objects.active = made[0]
            opts = dict(filepath=path, export_format="GLB", use_selection=True, export_apply=False,
                        export_animations=False, export_yup=True, export_image_format="JPEG", export_jpeg_quality=85)
            try:
                bpy.ops.export_scene.gltf(**opts)
            except TypeError:
                for k in ("export_jpeg_quality", "export_image_format", "export_animations"):
                    opts.pop(k, None)
                bpy.ops.export_scene.gltf(**opts)
        finally:
            for o in view.objects:
                o.select_set(o in picked)
            view.objects.active = active
        with open(path, "rb") as f:
            return f.read(), len(made)
    finally:
        for o in made:
            me = o.data
            bpy.data.objects.remove(o, do_unlink=True)
            if me.users == 0:
                bpy.data.meshes.remove(me)
        bpy.data.collections.remove(coll)


class HARMONIOUS_OT_send_ship(bpy.types.Operator):
    bl_idname = "harmonious.send_ship"
    bl_label = "Send the corvette in 3D"
    bl_description = "Send this corvette's model to the editor's Holograms page, to turn and place on your picture"

    def execute(self, context):
        addr = editor_address()
        if addr is None:
            self.report({"ERROR"}, "Harmonious DryDock isn't running")
            return {"CANCELLED"}
        scene = context.scene
        name = scene.harmonious_target_name if scene.harmonious_target_slot >= 0 else ""
        if not name:
            self.report({"ERROR"}, "Choose which corvette this file is (This file updates) first")
            return {"CANCELLED"}
        try:
            data, n = build_glb(context)
        except (RuntimeError, OSError) as error:
            self.report({"ERROR"}, "Couldn't export the corvette: %s" % error)
            return {"CANCELLED"}
        url, token = addr
        try:
            req = urllib.request.Request(url.replace("/api/live/build", "/api/live/ship") + "?name=" + urllib.parse.quote(name),
                                         data=data, method="POST", headers={"X-Live-Token": token, "Content-Type": "model/gltf-binary"})
            with urllib.request.urlopen(req, timeout=300) as res:
                json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            self.report({"ERROR"}, error.read().decode("utf-8", "replace").strip() or str(error))
            return {"CANCELLED"}
        except (urllib.error.URLError, OSError, ValueError) as error:
            self.report({"ERROR"}, "Couldn't reach Harmonious DryDock: %s" % error)
            return {"CANCELLED"}
        set_status("%s sent in 3D (%d parts, %d MB): pick it on the Holograms page" % (name, n, max(1, len(data) // 1048576)))
        self.report({"INFO"}, "Sent %s in 3D" % name)
        return {"FINISHED"}


# ---------------------------------------------------------------- a multi-tool in the hand (owner, 2026-11-10)
# The editor sends the save's multi-tools; one comes in as a textured model and rides on the right hand's weapon
# socket (r_hand_socket_Aux), so it follows every pose.
HAND_SOCKETS = ("r_hand_socket_Aux", "r_arm_Wrist")
# the turn from the socket to the multi-tool's own axes (checked on the owner's traveller and multi-tools)


_TOOL_ITEMS = []


def tool_items(self, context):
    global _TOOL_ITEMS
    _TOOL_ITEMS = [(str(i), n or "Multi-tool %d" % (i + 1), "Put %s in your traveller's hand" % (n or "this multi-tool")) for i, n in enumerate(LINK.get("tools") or [])] or [("-1", "No multi-tools (open a save in the editor)", "")]
    return _TOOL_ITEMS


def held_tools(arm):
    return [o for o in bpy.data.objects if o.get("harmonious_tool") and o.parent == arm]


def hold_tool(context, arm, data, name):
    """Bring in a multi-tool .glb and put it in the traveller's right hand; replaces one held before."""
    import mathutils
    for o in held_tools(arm):
        bpy.data.objects.remove(o, do_unlink=True)
    path = os.path.join(tempfile.gettempdir(), "harmonious_livelink", "tool.glb")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    before = set(bpy.data.objects)
    mode = context.mode
    if mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.import_scene.gltf(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]
    socket = next((n for n in HAND_SOCKETS if arm.pose.bones.get(n)), None)
    if socket is None:
        raise RuntimeError("This traveller has no hand to hold it")
    pb = arm.pose.bones[socket]
    # the editor already placed the tool where the hand's socket is at rest; move it on with the hand's pose
    # the socket bone's frame: the arm runs along -X, the fingers curl towards +Y, the thumb is at +Z; the tool's
    # barrel comes in along +Z and its handle along -Y, so turn it barrel forward with the handle out of the fist
    grip = mathutils.Matrix(((0, 0, -1, 0), (-1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 0, 1)))
    # the game puts a tool's grip at its origin, so the socket's place is where the hand holds it
    follow = arm.matrix_world @ pb.matrix @ grip @ pb.bone.matrix_local.inverted() @ arm.matrix_world.inverted()
    for o in new:
        if o.type != "MESH":
            continue
        rest = o.matrix_world.copy()
        o.parent = arm
        o.parent_type = "BONE"
        o.parent_bone = socket
        o["harmonious_tool"] = name
        o.matrix_world = follow @ rest
    for o in new:   # the importer's empty parents aren't needed
        if o.type != "MESH" and o.name in bpy.data.objects:
            bpy.data.objects.remove(o, do_unlink=True)
    view = context.view_layer
    for o in view.objects:
        o.select_set(False)
    arm.select_set(True)
    view.objects.active = arm
    if mode == "POSE":
        bpy.ops.object.mode_set(mode="POSE")
    return len([o for o in held_tools(arm)])


class HARMONIOUS_OT_hold_tool(bpy.types.Operator):
    bl_idname = "harmonious.hold_tool"
    bl_label = "Hold it"
    bl_description = "Put the multi-tool picked above in your traveller's right hand; it follows every pose"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return find_traveller() is not None and bool(LINK.get("tools"))

    def execute(self, context):
        addr = editor_address()
        if addr is None:
            self.report({"ERROR"}, "Harmonious DryDock isn't running")
            return {"CANCELLED"}
        i = int(context.scene.harmonious_tool or -1)
        if i < 0:
            return {"CANCELLED"}
        url, token = addr
        try:
            req = urllib.request.Request(url.replace("/api/live/build", "/api/live/tool") + "?i=%d" % i, headers={"X-Live-Token": token})
            with urllib.request.urlopen(req, timeout=120) as res:
                data = res.read()
        except urllib.error.HTTPError as error:
            self.report({"ERROR"}, error.read().decode("utf-8", "replace").strip() or str(error))
            return {"CANCELLED"}
        except (urllib.error.URLError, OSError) as error:
            self.report({"ERROR"}, "Couldn't reach Harmonious DryDock: %s" % error)
            return {"CANCELLED"}
        name = (LINK.get("tools") or [""])[i] if i < len(LINK.get("tools") or []) else "Multi-tool"
        try:
            hold_tool(context, find_traveller(), data, name)
        except RuntimeError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        set_status("%s is in your traveller's hand" % name)
        return {"FINISHED"}


class HARMONIOUS_OT_drop_tool(bpy.types.Operator):
    bl_idname = "harmonious.drop_tool"
    bl_label = "Put it away"
    bl_description = "Take the multi-tool out of your traveller's hand"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        arm = find_traveller()
        return arm is not None and bool(held_tools(arm))

    def execute(self, context):
        for o in held_tools(find_traveller()):
            bpy.data.objects.remove(o, do_unlink=True)
        return {"FINISHED"}


class HARMONIOUS_OT_send_pose(bpy.types.Operator):
    bl_idname = "harmonious.send_pose"
    bl_label = "Send the pose to DryDock (3D)"
    bl_description = "Send your posed traveller to Harmonious DryDock in 3D, to turn and place on the Holograms page"

    @classmethod
    def poll(cls, context):
        return find_traveller() is not None

    def execute(self, context):
        addr = editor_address()
        if addr is None:
            self.report({"ERROR"}, "Harmonious DryDock isn't running")
            return {"CANCELLED"}
        arm = find_traveller()
        try:
            data = posed_glb(context, arm)
        except (RuntimeError, OSError) as error:
            self.report({"ERROR"}, "Couldn't export the pose: %s" % error)
            return {"CANCELLED"}
        url, token = addr
        name = str(arm.get("harmonious_traveller") or LINK.get("traveller") or "Traveller")
        try:
            req = urllib.request.Request(url.replace("/api/live/build", "/api/live/pose") + "?name=" + urllib.parse.quote(name),
                                         data=data, method="POST", headers={"X-Live-Token": token, "Content-Type": "model/gltf-binary"})
            with urllib.request.urlopen(req, timeout=120) as res:
                out = json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            self.report({"ERROR"}, error.read().decode("utf-8", "replace").strip() or str(error))
            return {"CANCELLED"}
        except (urllib.error.URLError, OSError, ValueError) as error:
            self.report({"ERROR"}, "Couldn't reach Harmonious DryDock: %s" % error)
            return {"CANCELLED"}
        set_status("Sent to the editor in 3D (%d MB): open the Holograms page" % max(1, len(data) // 1048576))
        self.report({"INFO"}, "Sent " + out.get("name", "the pose"))
        return {"FINISHED"}


# ---------------------------------------------------------------- lighting and render quality (owner, 2026-11-11)
# Ready-made lights round the traveller, placed from where the camera looks (key from the camera's left, rim behind),
# so they fit whichever way the shot is framed. They live in their own collection and are replaced each time.
LIGHTINGS = (
    ("STUDIO", "Studio", "A key light, a soft fill and a cool rim light behind for a glowing edge"),
    ("HERO", "Hero", "Low and dramatic: strong rim lights on both sides, a dark front"),
    ("SUNSET", "Sunset", "Warm low sun from the side, cool blue shadows"),
    ("SPACE", "Space", "One hard light like a distant star, with a coloured rim"),
    ("DAYLIGHT", "Daylight", "A bright sun high up and a blue sky, like a planet at noon"),
    ("OVERCAST", "Overcast", "Soft, even light from all round, hardly any shadow"),
    ("NEON", "Neon", "Pink and cyan lights from either side, like a night city or the Space Anomaly"),
    ("MOONLIGHT", "Moonlight", "A cool, dim light from above and behind on a dark blue night"),
    ("CAMPFIRE", "Campfire", "Warm orange light from low in front, deep shadows above"),
    ("SPOTLIGHT", "Spotlight", "One light straight down from above, dark all round"),
    ("KEEP", "Keep my lights", "Use the lights already in the scene"),
)
# (kind, where: camera-relative right, front, up; size, power at 3 m, colour); "world": ambient colour and strength
LIGHT_RIGS = {
    "STUDIO": {"world": ((0.05, 0.06, 0.08), 0.5), "lights": (
        ("AREA", (-0.8, 1.0, 0.7), 1.6, 900, (1.0, 0.96, 0.9)),
        ("AREA", (1.0, 0.7, 0.2), 2.4, 280, (0.8, 0.88, 1.0)),
        ("AREA", (0.3, -1.2, 0.9), 1.0, 1300, (0.65, 0.9, 1.0)))},
    "HERO": {"world": ((0.02, 0.02, 0.03), 0.3), "lights": (
        ("AREA", (-0.6, 0.6, -0.15), 1.0, 500, (1.0, 0.92, 0.85)),
        ("AREA", (-1.1, -1.0, 0.6), 0.6, 1600, (0.55, 0.85, 1.0)),
        ("AREA", (1.1, -1.0, 0.6), 0.6, 1600, (0.55, 0.85, 1.0)))},
    "SUNSET": {"world": ((0.18, 0.24, 0.42), 0.7), "lights": (
        ("SUN", (-1.0, 0.45, 0.2), 3.0, 7.0, (1.0, 0.55, 0.28)),
        ("AREA", (0.9, -0.9, 0.7), 1.0, 700, (1.0, 0.62, 0.4)))},
    "SPACE": {"world": ((0.01, 0.015, 0.03), 0.4), "lights": (
        ("SUN", (-1.0, 0.35, 0.35), 0.5, 7.0, (1.0, 0.98, 0.95)),
        ("AREA", (1.0, -1.0, 0.4), 0.8, 1800, (0.2, 0.85, 0.8)))},
    "DAYLIGHT": {"world": ((0.45, 0.62, 0.9), 0.9), "lights": (
        ("SUN", (-0.5, 0.6, 1.2), 1.5, 5.0, (1.0, 0.97, 0.92)),
        ("AREA", (0.8, 0.9, 0.1), 3.0, 200, (0.75, 0.85, 1.0)))},
    "OVERCAST": {"world": ((0.62, 0.66, 0.72), 1.2), "lights": (
        ("AREA", (0.0, 0.4, 1.4), 5.0, 900, (0.95, 0.97, 1.0)),
        ("AREA", (-1.0, 0.9, 0.3), 4.0, 300, (0.95, 0.97, 1.0)),
        ("AREA", (1.0, 0.9, 0.3), 4.0, 300, (0.95, 0.97, 1.0)))},
    "NEON": {"world": ((0.03, 0.01, 0.05), 0.4), "lights": (
        ("AREA", (-1.2, 0.3, 0.3), 1.2, 1500, (1.0, 0.2, 0.7)),
        ("AREA", (1.2, 0.3, 0.3), 1.2, 1500, (0.1, 0.85, 1.0)),
        ("AREA", (0.0, 1.0, 0.6), 1.5, 250, (0.85, 0.75, 1.0)))},
    "MOONLIGHT": {"world": ((0.03, 0.05, 0.12), 0.5), "lights": (
        ("SUN", (0.5, -0.8, 1.0), 1.0, 2.5, (0.6, 0.72, 1.0)),
        ("AREA", (-0.9, 0.8, 0.2), 2.0, 120, (0.4, 0.5, 0.85)))},
    "CAMPFIRE": {"world": ((0.04, 0.025, 0.02), 0.3), "lights": (
        ("AREA", (0.2, 0.9, -0.35), 0.8, 1400, (1.0, 0.45, 0.15)),
        ("AREA", (-0.6, -0.9, 0.7), 0.8, 500, (0.4, 0.55, 1.0)))},
    "SPOTLIGHT": {"world": ((0.01, 0.01, 0.015), 0.15), "lights": (
        ("AREA", (0.0, 0.15, 1.6), 0.5, 2600, (1.0, 0.97, 0.92)),)},
}
# A shadow on the ground (owner 2026-12-08): a floor under the traveller that only shows the shadows falling on it, so
# the picture stays see-through. Cycles has a shadow catcher for this; EEVEE gets a material that turns the floor's
# own darkness into how solid it is.
GROUND_TAG = "harmonious_ground"


def ground_object():
    return next((o for o in bpy.data.objects if o.get(GROUND_TAG)), None)


def _ground_material(cycles):
    name = "Harmonious ground (%s)" % ("Cycles" if cycles else "EEVEE")
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    if cycles:   # the shadow catcher does the work; a plain white floor for its bounce
        bsdf = nt.nodes.new("ShaderNodeBsdfDiffuse")
        bsdf.inputs["Color"].default_value = (0.8, 0.8, 0.8, 1)
        nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
        return mat
    diffuse = nt.nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Color"].default_value = (1, 1, 1, 1)
    to_rgb = nt.nodes.new("ShaderNodeShaderToRGB")
    bw = nt.nodes.new("ShaderNodeRGBToBW")
    ramp = nt.nodes.new("ShaderNodeValToRGB")   # dark floor = solid shadow, lit floor = clear
    ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[0].color = 0.0, (0.8, 0.8, 0.8, 1)
    ramp.color_ramp.elements[1].position, ramp.color_ramp.elements[1].color = 0.2, (0, 0, 0, 1)
    clear = nt.nodes.new("ShaderNodeBsdfTransparent")
    dark = nt.nodes.new("ShaderNodeEmission")
    dark.inputs["Color"].default_value = (0, 0, 0, 1)
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(diffuse.outputs[0], to_rgb.inputs[0])
    nt.links.new(to_rgb.outputs["Color"], bw.inputs[0])
    nt.links.new(bw.outputs[0], ramp.inputs[0])
    # fade out away from the traveller, so a far, dimmer floor doesn't read as shadow
    coord = nt.nodes.new("ShaderNodeTexCoord")
    dist = nt.nodes.new("ShaderNodeVectorMath")
    dist.operation = "LENGTH"
    fade = nt.nodes.new("ShaderNodeMapRange")
    fade.inputs["From Min"].default_value, fade.inputs["From Max"].default_value = 0.12, 0.45
    fade.inputs["To Min"].default_value, fade.inputs["To Max"].default_value = 1.0, 0.0
    times = nt.nodes.new("ShaderNodeMath")
    times.operation = "MULTIPLY"
    times.use_clamp = True
    nt.links.new(coord.outputs["Object"], dist.inputs[0])
    nt.links.new(dist.outputs["Value"], fade.inputs["Value"])
    nt.links.new(ramp.outputs["Color"], times.inputs[0])
    nt.links.new(fade.outputs["Result"], times.inputs[1])
    nt.links.new(times.outputs[0], mix.inputs[0])
    nt.links.new(clear.outputs[0], mix.inputs[1])
    nt.links.new(dark.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    for attr, val in (("surface_render_method", "BLENDED"), ("blend_method", "BLEND")):
        try:
            setattr(mat, attr, val)
            break
        except (AttributeError, TypeError):
            continue
    return mat


def ground_update(scene):
    """Put the shadow floor under the current traveller (or take it away), with the material for the render engine."""
    import mathutils
    o = ground_object()
    arm = find_traveller()
    if not scene.harmonious_ground or arm is None:
        if o is not None:
            data = o.data
            bpy.data.objects.remove(o, do_unlink=True)
            if data is not None and data.users == 0:
                bpy.data.meshes.remove(data)
        return None
    bpy.context.view_layer.update()
    centre, height = traveller_box(arm)
    pts = [p.matrix_world @ mathutils.Vector(c) for p in traveller_meshes(arm) for c in p.bound_box]
    floor = min((p.z for p in pts), default=arm.matrix_world.translation.z)
    if o is None:
        mesh = bpy.data.meshes.new("Ground shadow")
        mesh.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
        o = bpy.data.objects.new("Ground shadow", mesh)
        o[GROUND_TAG] = 1
        scene.collection.objects.link(o)
    size = max(height, 0.5) * 6
    o.location = (centre.x, centre.y, floor)
    o.scale = (size, size, 1)
    o.is_shadow_catcher = True
    if hasattr(o, "visible_shadow"):
        o.visible_shadow = False
    cycles = scene.render.engine == "CYCLES"
    mat = _ground_material(cycles)
    if o.data.materials:
        o.data.materials[0] = mat
    else:
        o.data.materials.append(mat)
    return o


def ground_changed(self, context):
    ground_update(self)


GLOW_RE = r"lens|screen|scanline|display|visor|glow|light|panning|refiner_on|statbar|ui(dull|misc)|fx"


def traveller_box(arm):
    """Centre and height of the traveller (its meshes as posed)."""
    import mathutils
    pts = [o.matrix_world @ mathutils.Vector(c) for o in traveller_meshes(arm) for c in o.bound_box]
    if not pts:
        return arm.matrix_world.translation.copy(), 1.8
    lo = mathutils.Vector([min(p[i] for p in pts) for i in range(3)])
    hi = mathutils.Vector([max(p[i] for p in pts) for i in range(3)])
    return (lo + hi) / 2, max(hi.z - lo.z, 0.5)


def light_traveller(scene, arm, rig):
    """Put the ready-made lights round the traveller (and the world's ambient colour); KEEP leaves the scene alone."""
    import mathutils
    if rig not in LIGHT_RIGS:
        return 0
    coll = bpy.data.collections.get("Harmonious lights")
    if coll is None:
        coll = bpy.data.collections.new("Harmonious lights")
        scene.collection.children.link(coll)
    for o in list(coll.objects):
        data = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if data is not None and data.users == 0:
            bpy.data.lights.remove(data)
    # the lights that frame_camera adds when there's no light at all would add to these
    for o in list(scene.objects):
        if o.type == "LIGHT" and o.name.startswith("Traveller light"):
            bpy.data.objects.remove(o, do_unlink=True)
    centre, height = traveller_box(arm)
    up = mathutils.Vector((0, 0, 1))
    cam = scene.camera
    front = (cam.matrix_world.translation - centre) if cam is not None else mathutils.Vector((0, -1, 0))
    front.z = 0
    front = front.normalized() if front.length > 1e-6 else mathutils.Vector((0, -1, 0))
    right = front.cross(up).normalized()
    dist = height * 1.7
    k = (dist / 3.0) ** 2   # light power was set for 3 m away
    spec = LIGHT_RIGS[rig]
    for i, (kind, (r, f, u), size, power, colour) in enumerate(spec["lights"]):
        data = bpy.data.lights.new("Harmonious %s %d" % (rig.lower(), i + 1), kind)
        data.color = colour
        if kind == "SUN":
            data.energy = power
            data.angle = math.radians(size)
        else:
            data.energy = power * k
            data.size = size * height / 1.8
        o = bpy.data.objects.new(data.name, data)
        coll.objects.link(o)
        o.location = centre + (right * r + front * f + up * u) * dist
        o.rotation_euler = (centre - o.location).to_track_quat("-Z", "Y").to_euler()
    world = scene.world or bpy.data.worlds.new("Harmonious world")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg is not None:
        bg.inputs[0].default_value = (*spec["world"][0], 1.0)
        bg.inputs[1].default_value = spec["world"][1]
    scene["harmonious_lit"] = rig
    return len(spec["lights"])


def set_glow(arm, on, strength=4.0):
    """The game's lenses, screens and visor light up (they glow in Cycles and light what's near them)."""
    import re
    n = 0
    for o in traveller_meshes(arm):
        for m in o.data.materials:
            if m is None or not m.use_nodes or not re.search(GLOW_RE, m.name, re.I):
                continue
            bsdf = next((x for x in m.node_tree.nodes if x.type == "BSDF_PRINCIPLED"), None)
            if bsdf is None:
                continue
            ec = bsdf.inputs.get("Emission Color") or bsdf.inputs.get("Emission")
            es = bsdf.inputs.get("Emission Strength")
            if ec is None:
                continue
            for l in list(ec.links):
                m.node_tree.links.remove(l)
            if on:
                src = bsdf.inputs["Base Color"].links[0].from_socket if bsdf.inputs["Base Color"].links else None
                if src is not None:
                    m.node_tree.links.new(src, ec)
                else:
                    ec.default_value = bsdf.inputs["Base Color"].default_value
                if es is not None:
                    es.default_value = strength
                n += 1
            else:
                ec.default_value = (0, 0, 0, 1)
                if es is not None:
                    es.default_value = 0.0
    return n


def set_quality(scene, best):
    """Best: Cycles with a denoiser, on the graphics card when Blender has one set up. Quick: EEVEE."""
    r = scene.render
    if best:
        r.engine = "CYCLES"
        scene.cycles.samples = 96
        scene.cycles.use_denoising = True
        try:
            prefs = bpy.context.preferences.addons["cycles"].preferences
            prefs.refresh_devices() if hasattr(prefs, "refresh_devices") else prefs.get_devices()
            if prefs.compute_device_type != "NONE" and any(d.use and d.type != "CPU" for d in prefs.devices):
                scene.cycles.device = "GPU"
            else:
                scene.cycles.device = "CPU"
        except Exception:
            scene.cycles.device = "CPU"
        return
    for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        try:
            r.engine = engine
            return
        except TypeError:
            continue


class HARMONIOUS_OT_light(bpy.types.Operator):
    bl_idname = "harmonious.light"
    bl_label = "Light it"
    bl_description = "Put the chosen lights round your traveller now (look in Rendered view: Z, Rendered)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return find_traveller() is not None

    def execute(self, context):
        scene = context.scene
        arm = find_traveller()
        if scene.camera is None:
            meshes = traveller_meshes(arm)
            if meshes:
                frame_camera(scene, meshes)
        n = light_traveller(scene, arm, scene.harmonious_lighting)
        set_glow(arm, scene.harmonious_glow)
        self.report({"INFO"}, "%d lights placed" % n if n else "Your own lights are kept")
        return {"FINISHED"}


class HARMONIOUS_OT_select_light(bpy.types.Operator):
    bl_idname = "harmonious.select_light"
    bl_label = "Select this light"
    bl_description = "Leave Pose mode and select this light, so G moves it and R turns it"
    bl_options = {"REGISTER", "UNDO"}
    name: bpy.props.StringProperty()

    def execute(self, context):
        o = bpy.data.objects.get(self.name)
        if o is None:
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for x in context.selected_objects:
            x.select_set(False)
        o.hide_set(False)
        o.select_set(True)
        context.view_layer.objects.active = o
        self.report({"INFO"}, "%s selected: G moves it, R turns it (over the 3D view)" % o.name)
        return {"FINISHED"}


def scene_lights(scene):
    """The Harmonious lights first, then any others in the scene."""
    coll = bpy.data.collections.get("Harmonious lights")
    ours = [o for o in coll.objects if o.type == "LIGHT"] if coll is not None else []
    return ours + [o for o in scene.objects if o.type == "LIGHT" and o not in ours]


def glow_changed(self, context):
    arm = find_traveller()
    if arm is not None:
        set_glow(arm, self.harmonious_glow)


class HARMONIOUS_OT_picture(bpy.types.Operator):
    bl_idname = "harmonious.pose_picture"
    bl_label = "Render a picture"
    bl_description = ("Render what the camera sees, with your lights, backdrop and quality, to a PNG with a transparent background in "
                      "the Exports folder (a camera looking at your traveller is added if there's none). It shows on DryDock's Holograms page")

    def execute(self, context):
        import datetime
        scene = context.scene
        arm = find_traveller()
        name = (arm.get("harmonious_traveller") if arm is not None else None) or "Traveller"
        if scene.camera is None:
            meshes = [o for o in scene.objects if o.type == "MESH" and (arm is None or o.parent == arm or any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers))]
            if not meshes:
                self.report({"ERROR"}, "Import your traveller first, or add a camera")
                return {"CANCELLED"}
            frame_camera(scene, meshes)
        if arm is not None:
            if scene.harmonious_lighting != "KEEP" and scene.get("harmonious_lit") != scene.harmonious_lighting:
                light_traveller(scene, arm, scene.harmonious_lighting)
            set_glow(arm, scene.harmonious_glow)
        best = scene.harmonious_quality == "BEST"
        set_quality(scene, best)
        quick_shadow = scene.harmonious_ground and not best and arm is not None
        if quick_shadow:   # EEVEE can't catch shadows on a see-through floor: a short Cycles render does
            set_quality(scene, True)
            scene.cycles.samples = 24
        ground_update(scene)
        r = scene.render
        r.film_transparent = True
        r.image_settings.file_format = "PNG"
        r.image_settings.color_mode = "RGBA"
        if r.resolution_x == 1920 and r.resolution_y == 1080:   # Blender's default: make it a portrait picture
            r.resolution_x, r.resolution_y = 1080, 1350
        folder = LINK.get("exports") or (os.path.dirname(bpy.data.filepath) if bpy.data.filepath else os.path.expanduser("~"))
        os.makedirs(folder, exist_ok=True)
        out = os.path.join(folder, "%s pose %s.png" % (name, datetime.datetime.now().strftime("%Y-%m-%d %H%M%S")))
        r.filepath = out
        try:
            bpy.ops.render.render(write_still=True)
        finally:
            if quick_shadow:   # back to EEVEE for the view
                set_quality(scene, False)
                ground_update(scene)
        set_status("Saved " + out)
        self.report({"INFO"}, "Saved " + out)
        return {"FINISHED"}


class HARMONIOUS_OT_pose_mode(bpy.types.Operator):
    bl_idname = "harmonious.pose_mode"
    bl_label = "Pose Mode"
    bl_description = "Pose mode on the traveller, or back to Object mode, where other add-ons (Base Builder, Charon Forge) show their tools again"
    bl_options = {"REGISTER", "UNDO"}
    mode: bpy.props.EnumProperty(items=(("TOGGLE", "Toggle", ""), ("POSE", "Pose Mode", ""), ("OBJECT", "Object Mode", "")), default="TOGGLE")

    @classmethod
    def poll(cls, context):
        return find_traveller() is not None

    @classmethod
    def description(cls, context, props):
        if props.mode == "POSE":
            return ("Pose the traveller. Click a part of the body: its bone shows and R turns it. Shift+click adds another part; "
                    "a click on empty space hides the bones. Tab switches between Pose Mode and Object Mode")
        if props.mode == "OBJECT":
            return "Done posing: back to Object mode, where other add-ons (Base Builder, Charon Forge) show their tools again"
        return cls.bl_description

    def execute(self, context):
        arm = find_traveller()
        want = self.mode if self.mode != "TOGGLE" else ("OBJECT" if context.mode == "POSE" else "POSE")
        if want == "OBJECT":
            if context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            return {"FINISHED"}
        if context.mode == "POSE" and context.active_object == arm:
            return {"FINISHED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for o in context.selected_objects:
            o.select_set(False)
        arm.hide_set(False)
        arm.select_set(True)
        context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="POSE")
        # every part turns at its own joint, the way a real one does
        context.scene.tool_settings.transform_pivot_point = "INDIVIDUAL_ORIGINS"
        return {"FINISHED"}


class HARMONIOUS_OT_tab(bpy.types.Operator):
    """Tab on a traveller (owner 2026-12-06, a player: "if you hit tab, it resets the pose"): Blender's Tab opens the
    skeleton's Edit Mode, which shows the body in its rest position, and editing bones there would change the
    traveller's proportions. On a traveller, Tab switches between Pose Mode and Object Mode instead; anything else keeps
    Blender's own Tab (this one's poll fails and the key goes on)."""
    bl_idname = "harmonious.tab"
    bl_label = "Pose Mode / Object Mode"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return context.mode in ("POSE", "OBJECT") and o is not None and traveller_of(o) is not None

    def execute(self, context):
        arm = traveller_of(context.active_object)
        _CURRENT["name"] = arm.name
        return bpy.ops.harmonious.pose_mode(mode="OBJECT" if context.mode == "POSE" else "POSE")


def has_traveller():
    arm = find_traveller()
    return arm is not None and bool(arm.get("harmonious_traveller"))


# The posing panels (add-on 2.0.0, owner 2026-12-08: the panel had become messy). Pose Mode holds only the two
# modes (what they do is in their tooltips), Pose everything that shapes the pose, then Body parts and Multi-tool.
def draw_who(layout, arm):
    """With several travellers in the file: who the tools work on, one button each."""
    everyone = travellers()
    if len(everyone) < 2:
        return
    col = layout.column(align=True)
    col.label(text="Working on: " + traveller_label(arm), **ic("traveller", "ARMATURE_DATA"))
    for t in everyone:
        col.operator(HARMONIOUS_OT_choose_traveller.bl_idname, text=traveller_label(t), depress=t == arm, icon="USER").name = t.name


class HARMONIOUS_PT_mode(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Pose Mode"
    bl_idname = "HARMONIOUS_PT_ll2_mode"
    bl_order = 6
    header_icon = ("s_mode", "POSE_HLT")

    @classmethod
    def poll(cls, context):
        return has_traveller()

    def draw(self, context):
        layout = self.layout
        posing = context.mode == "POSE"
        row = layout.row(align=True)
        row.scale_y = 1.3
        row.operator(HARMONIOUS_OT_pose_mode.bl_idname, text="Pose Mode", depress=posing, **ic("s_mode", "POSE_HLT")).mode = "POSE"
        row.operator(HARMONIOUS_OT_pose_mode.bl_idname, text="Object Mode", depress=not posing, icon="OBJECT_DATAMODE").mode = "OBJECT"


class HARMONIOUS_PT_poses(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Pose"
    bl_idname = "HARMONIOUS_PT_ll2_poses"
    bl_order = 7
    header_icon = ("s_pose", "ARMATURE_DATA")

    @classmethod
    def poll(cls, context):
        return has_traveller()

    def draw(self, context):
        layout = self.layout
        arm = find_traveller()
        if len(travellers()) > 1:   # whose pose this is
            layout.label(text="Posing: " + traveller_label(arm), **ic("traveller", "ARMATURE_DATA"))
        # the dropdown shows this traveller's own pose (the scene's list, kept for scripts, is one for the whole file)
        row = layout.row(align=True)
        row.label(text="", **ic("s_pose", "POSE_HLT"))
        row.operator_menu_enum(HARMONIOUS_OT_pose_pick.bl_idname, "pose", text=pose_label(arm))
        row = layout.row(align=True)
        row.operator(HARMONIOUS_OT_pose_reset.bl_idname, text="Reset", icon="LOOP_BACK")
        row.operator(HARMONIOUS_OT_pose_save.bl_idname, text="Save my pose", icon="FILE_TICK")
        row.operator(HARMONIOUS_OT_poses_folder.bl_idname, text="", icon="FILE_FOLDER")
        col = layout.column(align=True)
        col.prop(arm, "harmonious_keep_shape")
        col.prop(arm, "harmonious_natural")
        row = layout.row(align=True)
        row.prop(arm, "harmonious_reach", toggle=True, **ic("s_move", "CON_KINEMATIC"))
        shown = not any(is_hidden(arm, b) for b in body_bones(arm))
        row.operator(HARMONIOUS_OT_show_bones.bl_idname, text="Hide bones" if shown else "Show bones", icon="HIDE_OFF" if not shown else "HIDE_ON")
        pieces = traveller_pieces(arm)
        if len(pieces) > 1:
            box = layout.box()
            open_ = context.scene.harmonious_show_hide_parts
            box.prop(context.scene, "harmonious_show_hide_parts", text="Hide parts", icon="TRIA_DOWN" if open_ else "TRIA_RIGHT", emboss=False)
            if not open_:
                return
            grid = box.grid_flow(columns=2, even_columns=True, align=True)
            for piece, o in pieces:
                off = piece_hidden(o)
                grid.operator(HARMONIOUS_OT_piece.bl_idname, text=piece, depress=not off,
                              icon="HIDE_ON" if off else "HIDE_OFF").piece = piece
            if any(piece_hidden(o) for _, o in pieces):
                box.operator(HARMONIOUS_OT_piece.bl_idname, text="Show every part", icon="RESTRICT_VIEW_OFF").piece = ""


class HARMONIOUS_PT_parts(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Body parts"
    bl_idname = "HARMONIOUS_PT_ll2_parts"
    bl_order = 8
    bl_options = {"DEFAULT_CLOSED"}
    header_icon = ("s_parts", "BONE_DATA")

    @classmethod
    def poll(cls, context):
        return has_traveller()

    def draw(self, context):
        layout = self.layout
        arm = find_traveller()
        # grouped so the list scans (owner 2026-11-14): the body, the hands and fingers, and what's worn
        for title, keys in PART_GROUPS:
            parts = [p for p in BODY_PARTS if keys(p[0]) and part_bones(arm, p)[0]]
            if not parts:
                continue
            layout.label(text=title)
            grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
            for part in parts:
                grid.operator(HARMONIOUS_OT_body_part.bl_idname, text=part_label(arm, part), depress=part_on(arm, part)).part = part[0]
        layout.operator(HARMONIOUS_OT_body_parts_clear.bl_idname, icon="X")
        hands = layout.box()
        hands.label(text="Hands: open to fist", **ic("s_parts", "HAND"))
        col = hands.column(align=True)
        col.prop(arm, "harmonious_curl_r", slider=True)   # this traveller's own sliders
        col.prop(arm, "harmonious_curl_l", slider=True)


class HARMONIOUS_PT_tool(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Multi-tool"
    bl_idname = "HARMONIOUS_PT_ll2_tool"
    bl_order = 9
    header_icon = ("s_tool", "TOOL_SETTINGS")

    @classmethod
    def poll(cls, context):
        return has_traveller()

    def draw(self, context):
        layout = self.layout
        layout.prop(context.scene, "harmonious_tool", text="")
        row = layout.row(align=True)
        row.operator(HARMONIOUS_OT_hold_tool.bl_idname, **ic("s_tool", "HAND"))
        row.operator(HARMONIOUS_OT_drop_tool.bl_idname, icon="X")

# ------------------------------------------------------------------ a corvette (or any .blend) behind the traveller
# Blender's Ctrl+V only pastes what was copied with Ctrl+C in Blender, and Append wants a folder inside the file, so the
# add-on brings a whole .blend's scene in (owner 2026-11-13: "is it not possible to add a copy/paste function?").
BACKDROP = "harmonious_backdrop"
_BLEND_ITEMS = []


def blend_items(self, context):
    """The .blend files the editor remembers for corvettes and bases (newest first), for the Add list."""
    global _BLEND_ITEMS
    items = []
    for i, b in enumerate(LINK.get("blends") or []):
        f = b.get("file") or ""
        if f:
            items.append((f, "%s (%s)" % (b.get("name") or "Corvette", os.path.basename(f)), f))
    if not items:
        items = [("", "No corvette files yet", "Send a build from Blender, or link a .blend in Shipwright, and it shows here")]
    _BLEND_ITEMS = items
    return items


def _layer_tree(lc, out, hidden=False):
    """{collection: excluded or hidden} for every collection under a layer collection."""
    for c in lc.children:
        off = hidden or c.exclude or c.hide_viewport or c.collection.hide_viewport
        out[c.collection] = off
        _layer_tree(c, out, off)
    return out


def _bounds(objs):
    """World box of objects as they show, collection instances (Charon Forge's parts) included."""
    import mathutils
    pts = []

    def walk(o, M, depth=0):
        if o.type == "MESH" and o.data is not None and len(o.data.vertices):
            pts.extend(M @ o.matrix_world @ mathutils.Vector(c) for c in o.bound_box)
        if o.instance_type == "COLLECTION" and o.instance_collection is not None and depth < 6:
            coll = o.instance_collection
            inner = M @ o.matrix_world @ mathutils.Matrix.Translation(-coll.instance_offset)
            for x in coll.all_objects:
                walk(x, inner, depth + 1)
    for o in objs:
        walk(o, mathutils.Matrix.Identity(4))
    if not pts:
        return None
    lo = mathutils.Vector([min(p[i] for p in pts) for i in range(3)])
    hi = mathutils.Vector([max(p[i] for p in pts) for i in range(3)])
    return lo, hi


def add_blend(context, path):
    """Bring a .blend's scene into this one, in a collection of its own with an empty to move it by, behind the
    traveller. Returns (the new collection, how many objects) or raises with a reason."""
    import mathutils
    path = bpy.path.abspath(path)
    if not path or not os.path.isfile(path):
        raise RuntimeError("That .blend file wasn't found")
    if bpy.data.filepath and os.path.normcase(os.path.abspath(bpy.data.filepath)) == os.path.normcase(os.path.abspath(path)):
        raise RuntimeError("That's this file")
    scene = context.scene
    before = set(bpy.data.scenes)
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.scenes = list(src.scenes)
    got = [x for x in bpy.data.scenes if x not in before]
    if not got:
        raise RuntimeError("The file has no scene to bring in")
    sc = max(got, key=lambda x: len(x.objects))
    name = os.path.splitext(os.path.basename(path))[0]
    holder = bpy.data.collections.new(name)
    holder[BACKDROP] = path
    scene.collection.children.link(holder)
    off = _layer_tree(sc.view_layers[0].layer_collection, {}) if sc.view_layers else {}
    for c in list(sc.collection.children):
        holder.children.link(c)
    for o in list(sc.collection.objects):
        holder.objects.link(o)
    for x in got:
        bpy.data.scenes.remove(x)
    return _make_backdrop(context, holder, name, off)


def _make_backdrop(context, holder, name, off):
    """What add_blend and add_starship share: holder's contents become a model drawn by one empty behind the traveller."""
    import mathutils
    # cameras, lights and travellers of that file would change this picture
    for o in list(holder.all_objects):
        if o.type in ("CAMERA", "LIGHT") or o.get("harmonious_traveller") or (o.parent is not None and o.parent.get("harmonious_traveller")):
            for c in list(o.users_collection):
                c.objects.unlink(o)
    # The build shows through one empty that instances it (owner 2026-11-13: parenting every part to an empty drew a
    # dotted relationship line from each of its hundreds of parts). Everything that came in sits in "<name> parts",
    # left out of the view; what showed in that file is gathered in "<name> model", which the empty draws. What was
    # hidden or left out there (Charon Forge's part library) stays out of the model.
    hidden = lambda c: off.get(c, False) or c.hide_viewport
    parts = bpy.data.collections.new(name + " parts")
    model = bpy.data.collections.new(name + " model")
    for c in list(holder.children):
        holder.children.unlink(c)
        parts.children.link(c)
        if not hidden(c):
            model.children.link(c)
    stack = [c for c in model.children]
    while stack:
        c = stack.pop()
        for cc in list(c.children):
            if hidden(cc):
                c.children.unlink(cc)
                if cc.name not in parts.children:
                    parts.children.link(cc)
            else:
                stack.append(cc)
    for o in list(holder.objects):
        holder.objects.unlink(o)
        model.objects.link(o)
    parts.children.link(model)
    holder.children.link(parts)
    objs = list(model.all_objects)
    context.view_layer.update()
    # placed by what shows in the picture (hidden helpers can lie far off)
    box = _bounds([o for o in objs if not o.hide_get() and not o.hide_viewport and not o.hide_render]) or _bounds(objs)
    parts[PARTS_TAG] = 1
    keep_parts_out()
    empty = bpy.data.objects.new(name + " (move me)", None)
    empty.instance_type = "COLLECTION"
    empty.instance_collection = model
    empty.empty_display_type = "ARROWS"
    holder.objects.link(empty)
    # behind the traveller, its keel on the floor
    arm = find_traveller()
    if box is not None:
        lo, hi = box
        centre = (lo + hi) / 2
        model.instance_offset = (centre.x, centre.y, lo.z)
        empty.empty_display_size = max(1.0, (hi - lo).length * 0.1)
        size = max((hi - lo).x, (hi - lo).y)
        if arm is not None:
            fwd, left, up = body_frame(arm)
            c, _h = traveller_box(arm)
            spot = mathutils.Vector((c.x, c.y, 0)) - fwd * (size * 0.5 + 3.0)
        else:
            spot = mathutils.Vector((0, 0, 0))
        empty.location = (spot.x, spot.y, arm.matrix_world.translation.z if arm is not None else 0.0)
    context.view_layer.update()
    return holder, len(objs)


PARTS_TAG = "harmonious_parts"   # a backdrop's "<name> parts": always left out of the view (its empty draws them)


def _layer_of(lc, coll):
    if lc.collection == coll:
        return lc
    for x in lc.children:
        found = _layer_of(x, coll)
        if found is not None:
            return found
    return None


def keep_parts_out():
    """Every backdrop's "<name> parts" stays left out of every view layer, or the build shows twice: once itself and
    once through its empty (owner 2026-12-08: each ship showed twice in his Blender, whose outliner had them ticked).
    Run when a backdrop is made and every 2 s (adopt_timer), so a file made earlier is put right too."""
    for holder in backdrops():
        if holder.get(EDITABLE_TAG):
            continue
        parts = [c for c in holder.children if c.get(PARTS_TAG) or c.name == holder.name + " parts"]
        for sc in bpy.data.scenes:
            for vl in sc.view_layers:
                for c in parts:
                    lc = _layer_of(vl.layer_collection, c)
                    if lc is not None and not lc.exclude:
                        lc.exclude = True


EDITABLE_TAG = "harmonious_editable"


def _make_parts_backdrop(context, holder, name):
    """A starship as its own objects, one per part (DryDock names them: cockpit, hull, wings, landing gear…), all
    hung on one empty "<name> (move me)" behind the traveller: move the empty to move the ship, or click a part to
    move just that (owner 2026-12-08: "I can't change or move any of the parts"). Starships have a handful of parts,
    so there's no collection instance (that's for corvettes' hundreds) and nothing shows twice."""
    import mathutils
    objs = list(holder.all_objects)
    context.view_layer.update()
    box = _bounds([o for o in objs if o.type == "MESH"]) or _bounds(objs)
    empty = bpy.data.objects.new(name + " (move me)", None)
    empty.empty_display_type = "ARROWS"
    holder.objects.link(empty)
    holder[EDITABLE_TAG] = 1
    arm = find_traveller()
    offset = mathutils.Vector((0, 0, 0))
    if box is not None:
        lo, hi = box
        centre = (lo + hi) / 2
        offset = mathutils.Vector((centre.x, centre.y, lo.z))
        empty.empty_display_size = max(1.0, (hi - lo).length * 0.1)
        size = max((hi - lo).x, (hi - lo).y)
        if arm is not None:
            fwd, left, up = body_frame(arm)
            c, _h = traveller_box(arm)
            spot = mathutils.Vector((c.x, c.y, 0)) - fwd * (size * 0.5 + 3.0)
            empty.location = (spot.x, spot.y, arm.matrix_world.translation.z)
    for o in objs:
        if o.parent is None:
            o.parent = empty
            o.matrix_parent_inverse = mathutils.Matrix.Translation(-offset)
    context.view_layer.update()
    return holder, len(objs)


def add_starship(context, data, name):
    """A starship from the save (DryDock's textured .glb) as a backdrop, like a corvette .blend (owner 2026-12-08, a
    player: "can I also import ships? … interceptors or exotic ships"). Returns (the collection, how many objects)."""
    import tempfile
    fd, tmp = tempfile.mkstemp(suffix=".glb")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        holder = bpy.data.collections.new(name)
        holder[BACKDROP] = "starship:" + name
        context.scene.collection.children.link(holder)
        layer = next((lc for lc in context.view_layer.layer_collection.children if lc.collection == holder), None)
        keep = context.view_layer.active_layer_collection
        if layer is not None:
            context.view_layer.active_layer_collection = layer
        try:
            bpy.ops.import_scene.gltf(filepath=tmp)
        finally:
            context.view_layer.active_layer_collection = keep
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    if not holder.all_objects:
        bpy.data.collections.remove(holder)
        raise RuntimeError("The starship came in empty")
    for o in list(holder.all_objects):
        o.select_set(False)
    return _make_parts_backdrop(context, holder, name)


_SHIP_ITEMS = []


def ship_items(self, context):
    global _SHIP_ITEMS
    _SHIP_ITEMS = [(str(i), n or "Starship %d" % (i + 1), "Bring %s in as a backdrop" % (n or "this starship")) for i, n in enumerate(LINK.get("ships") or [])] or [("-1", "No starships (open a save in DryDock)", "")]
    return _SHIP_ITEMS


class HARMONIOUS_OT_add_starship(bpy.types.Operator):
    bl_idname = "harmonious.add_starship"
    bl_label = "Add a starship"
    bl_description = ("Bring one of your save's starships into this scene behind your traveller, textured in its own "
                      "colours, with an empty to move it by. Its parts are the ones DryDock shows for it (Choose parts sets them)")
    bl_options = {"REGISTER", "UNDO"}
    # SAVE: the open save's starships; DOCK: the Dock Yard's (newest version of each, add-on 1.40.0); SEND: the one
    # version the Dock Yard's Send to Blender picked (send_id from the check-in)
    source: bpy.props.EnumProperty(items=(("SAVE", "Save", ""), ("DOCK", "Dock Yard", ""), ("SEND", "Sent", "")), default="SAVE", options={"SKIP_SAVE"})
    send_id: bpy.props.IntProperty(default=0, options={"SKIP_SAVE", "HIDDEN"})

    def execute(self, context):
        addr = editor_address()
        if addr is None:
            self.report({"ERROR"}, "Harmonious DryDock isn't running")
            return {"CANCELLED"}
        if self.source == "SEND":
            i, names, frm = self.send_id, None, "send"
        else:
            prop, key, frm = ("harmonious_dock_ship", "dock", "dock") if self.source == "DOCK" else ("harmonious_ship", "ships", "save")
            try:
                i = int(getattr(context.scene, prop))
            except (TypeError, ValueError):
                i = -1
            names = LINK.get(key) or []
            if not 0 <= i < len(names):
                return {"CANCELLED"}
        url, token = addr
        try:
            req = urllib.request.Request(url.replace("/api/live/build", "/api/live/starship") + "?i=%d&from=%s" % (i, frm), headers={"X-Live-Token": token})
            with urllib.request.urlopen(req, timeout=180) as res:
                data = res.read()
        except urllib.error.HTTPError as error:
            self.report({"ERROR"}, error.read().decode("utf-8", "replace").strip() or str(error))
            return {"CANCELLED"}
        except (urllib.error.URLError, OSError) as error:
            self.report({"ERROR"}, "Couldn't reach Harmonious DryDock: %s" % error)
            return {"CANCELLED"}
        try:
            name = names[i] if names else (LINK.get("sent_name") or "Starship")
            holder, n = add_starship(context, data, name or "Starship")
        except RuntimeError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        # what it is and the colours it shows, kept on the backdrop so it can be repainted later (add-on 1.41.0)
        try:
            got = editor_call("/api/live/starship/ref?i=%d&from=%s" % (i, frm), timeout=120)
            info = json.loads(got.decode("utf-8"))
            if info.get("colours"):
                holder[SHIP_REF] = json.dumps(info["ref"])
                holder[SHIP_COLS] = holder[SHIP_COLS0] = json.dumps(info["colours"])
                holder[SHIP_SW] = json.dumps(info.get("swatches") or [])
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError):
            pass
        set_status("%s is in the scene (move it by its empty)" % holder.name)
        redraw()
        return {"FINISHED"}


# ---- Ship colours (add-on 1.41.0, owner 2026-12-08: "Is there a way to change the color in Blender?") ----
# A starship backdrop keeps what it is (SHIP_REF) and its colours (SHIP_COLS; SHIP_COLS0 = as it came in). The
# Colours box edits one backdrop's colours at a time (Scene.harmonious_colour_ship); a change asks DryDock to
# repaint the ship's layered textures in those colours (only the paint layers change, as in DryDock) and swaps the
# new pictures into the ship's materials. The save is never touched.
SHIP_REF, SHIP_COLS, SHIP_COLS0 = "harmonious_ship_ref", "harmonious_ship_colours", "harmonious_ship_colours0"
# The game's own swatches for the ship (add-on 1.43.0, owner 2026-12-08: colours off the colour wheel came out as the
# nearest swatch in the game, "can we change it so that you can ONLY choose the colors the game recognizes?"): DryDock
# reads them from the game (customisationcolourpalettes.mbin: SHIP, or SHIP_METALLIC by the ship's PaletteID) and the
# Colours box offers only those. An older DryDock sends none, and the colour wheel stays.
SHIP_SW = "harmonious_ship_swatches"


def ship_swatches(holder):
    try:
        sw = json.loads(holder.get(SHIP_SW) or "[]")
        return [x for x in sw if isinstance(x, dict) and len(x.get("rgb") or []) >= 3]
    except (ValueError, TypeError):
        return []


def nearest_swatch(rgb, sw):
    """(index, distance) of the swatch nearest a colour"""
    best, bd = -1, 9.0
    for k, x in enumerate(sw):
        d = sum((float(x["rgb"][q]) - float(rgb[q])) ** 2 for q in range(3))
        if d < bd:
            best, bd = k, d
    return best, bd


def _png(rgb, size=32):
    """A small square PNG of one colour with a thin dark rim, for a swatch button."""
    c = bytes(max(0, min(255, round(float(v) * 255))) for v in rgb[:3])
    edge = bytes(max(0, x - 70) for x in c)
    rows = b""
    for y in range(size):
        rows += b"\0" + b"".join((edge if x in (0, size - 1) or y in (0, size - 1) else c) for x in range(size))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def swatch_icon(rgb):
    """A swatch's colour as an icon number (0 when previews can't be made)."""
    try:
        pv = previews()
        key = "sw_%02x%02x%02x" % tuple(max(0, min(255, round(float(v) * 255))) for v in rgb[:3])
        if key not in pv:
            folder = os.path.join(tempfile.gettempdir(), "harmonious_livelink_swatches")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, key + ".png")
            if not os.path.exists(path):
                with open(path, "wb") as f:
                    f.write(_png(rgb))
            pv.load(key, path, "IMAGE")
        return pv[key].icon_id
    except Exception:
        return 0
PAINT = {"due": 0.0, "ship": None, "busy": False, "result": None, "error": None, "loading": False, "note": "", "painted": None}


def editor_call(path, body=None, timeout=180):
    """A request to DryDock with the live token (GET, or POST of a JSON body); the answer's bytes."""
    addr = editor_address()
    if addr is None:
        raise OSError("Harmonious DryDock isn't running")
    url, token = addr
    headers = {"X-Live-Token": token}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url.replace("/api/live/build", path), data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read()


def ship_colour_backdrops():
    return [c for c in backdrops() if c.get(SHIP_REF)]


def colour_changed(self, context):
    if PAINT["loading"]:
        return
    holder = bpy.data.collections.get(context.scene.harmonious_colour_ship)
    if holder is None or not holder.get(SHIP_REF):
        return
    holder[SHIP_COLS] = json.dumps([{"p": x.p, "a": x.a, "name": x.label, "rgb": [round(v, 4) for v in x.colour]}
                                    for x in context.scene.harmonious_ship_colours])
    paint_soon(holder.name)


def paint_soon(name, wait=0.8):
    """Repaint once the colour has settled (a colour picker changes it at every step)."""
    PAINT["due"], PAINT["ship"] = time.time() + wait, name
    if not bpy.app.timers.is_registered(paint_timer):
        bpy.app.timers.register(paint_timer, first_interval=0.2)


def ship_look(holder):
    """The ref's look with the backdrop's colours put in (others the ship had stay)."""
    ref = json.loads(holder[SHIP_REF])
    look = ref.get("look") or {}
    if not isinstance(look, dict):
        look = {}
    cols = [dict(c) for c in (look.get("c") or [])]
    for x in json.loads(holder.get(SHIP_COLS) or "[]"):
        rgb = [float(v) for v in x["rgb"]][:3] + [1.0]
        hit = next((c for c in cols if str(c.get("p", "")).lstrip("^").lower() == x["p"].lower() and str(c.get("a", "")).lower() == x["a"].lower()), None)
        if hit is not None:
            hit["c"] = rgb
        else:
            cols.append({"p": x["p"], "a": x["a"], "c": rgb})
    look["c"] = cols
    ref["look"] = look
    return ref


def paint_timer():
    if PAINT["busy"]:
        return 0.3
    if PAINT["result"] is not None or PAINT["error"] is not None:
        name, data, err = PAINT["ship"], PAINT["result"], PAINT["error"]
        PAINT["result"] = PAINT["error"] = None
        holder = bpy.data.collections.get(PAINT.get("painted") or "")
        if err:
            set_status("Couldn't repaint it: %s" % err)
            PAINT["note"] = "Couldn't repaint it: %s" % err
        elif holder is not None:
            n = apply_ship_paint(holder, data)
            set_status("Repainted %s (%d materials)" % (holder.name, n))
            PAINT["note"] = "Repainted %d materials" % n if n else "Nothing to repaint: none of its pictures matched"
        redraw()
        if PAINT["due"] == 0:
            return None
    if PAINT["due"] == 0:
        return None
    if time.time() < PAINT["due"]:
        return 0.2
    holder = bpy.data.collections.get(PAINT["ship"] or "")
    PAINT["due"] = 0
    if holder is None or not holder.get(SHIP_REF):
        return None
    ref, PAINT["painted"], PAINT["busy"] = ship_look(holder), holder.name, True
    set_status("Painting %s…" % holder.name)
    redraw()

    def work():
        try:
            PAINT["result"] = editor_call("/api/live/starship/paint", {"ref": ref})
        except urllib.error.HTTPError as error:
            PAINT["error"] = error.read().decode("utf-8", "replace").strip() or str(error)
        except (urllib.error.URLError, OSError) as error:
            PAINT["error"] = "Couldn't reach Harmonious DryDock: %s" % error
        finally:
            PAINT["busy"] = False
    threading.Thread(target=work, daemon=True).start()
    return 0.3


def glb_colour_images(data):
    """{material name: its base colour picture's bytes} from a .glb."""
    import struct
    off, doc, blob = 12, None, b""
    while off + 8 <= len(data):
        n, kind = struct.unpack_from("<II", data, off)
        chunk = data[off + 8:off + 8 + n]
        if kind == 0x4E4F534A:
            doc = json.loads(chunk.decode("utf-8"))
        elif kind == 0x004E4942:
            blob = chunk
        off += 8 + n
    out = {}
    for m in (doc or {}).get("materials", []):
        t = (m.get("pbrMetallicRoughness") or {}).get("baseColorTexture")
        if not t:
            continue
        try:
            img = doc["images"][doc["textures"][t["index"]]["source"]]
            bv = doc["bufferViews"][img["bufferView"]]
            o = bv.get("byteOffset", 0)
            out[m.get("name", "")] = (blob[o:o + bv["byteLength"]], img.get("mimeType", "image/jpeg"))
        except (KeyError, IndexError, TypeError):
            continue
    return out


def _base_name(name):
    import re
    return re.sub(r"\.\d{3}$", "", name)


def _colour_node(mat):
    """The picture node that feeds the material's Base Color (directly or through a node or two)."""
    if not mat or not mat.use_nodes:
        return None
    bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        return None
    todo, seen = [bsdf.inputs["Base Color"]], set()
    for _ in range(4):
        nxt = []
        for sock in todo:
            for link in sock.links:
                node = link.from_node
                if node.type == "TEX_IMAGE":
                    return node
                if node.name not in seen:
                    seen.add(node.name)
                    nxt += [i for i in node.inputs if i.is_linked]
        todo = nxt
    return None


def apply_ship_paint(holder, data):
    """Swap the repainted pictures into the backdrop's own materials; how many changed."""
    import tempfile
    pics = glb_colour_images(data)
    # Blender keeps names to 63 bytes, and a second copy of a ship gets .001 materials
    by = {}
    for k, v in pics.items():
        by[k] = v
        by[k.encode("utf-8")[:63].decode("utf-8", "ignore")] = v
    done, images = 0, {}
    mats = {s.material for o in holder.all_objects if o.type == "MESH" for s in o.material_slots if s.material}
    for mat in mats:
        pic = by.get(_base_name(mat.name))
        node = _colour_node(mat)
        if pic is None or node is None:
            continue
        key = id(pic[0])
        if key not in images:
            fd, tmp = tempfile.mkstemp(suffix=".png" if pic[1] == "image/png" else ".jpg")
            with os.fdopen(fd, "wb") as f:
                f.write(pic[0])
            img = bpy.data.images.load(tmp)
            img.pack()
            img.name = "%s %s" % (holder.name, _base_name(mat.name))
            try:
                os.remove(tmp)
            except OSError:
                pass
            images[key] = img
        old = node.image
        node.image = images[key]
        if old is not None and old.users == 0:
            bpy.data.images.remove(old)
        done += 1
    return done


def load_colours(context, holder):
    """Put a backdrop's colours in the Colours box."""
    scene = context.scene
    PAINT["loading"] = True
    try:
        scene.harmonious_ship_colours.clear()
        for x in json.loads(holder.get(SHIP_COLS) or "[]"):
            it = scene.harmonious_ship_colours.add()
            it.p, it.a, it.label = x["p"], x["a"], x.get("name") or x["p"]
            it.colour = [min(1.0, max(0.0, float(v))) for v in x["rgb"][:3]]
    finally:
        PAINT["loading"] = False


class HarmoniousShipColour(bpy.types.PropertyGroup):
    p: bpy.props.StringProperty()
    a: bpy.props.StringProperty()
    label: bpy.props.StringProperty()
    colour: bpy.props.FloatVectorProperty(name="Colour", subtype="COLOR_GAMMA", size=3, min=0.0, max=1.0,
                                          default=(1.0, 1.0, 1.0), update=colour_changed)


class HARMONIOUS_OT_ship_colours(bpy.types.Operator):
    bl_idname = "harmonious.ship_colours"
    bl_label = "Ship colours"
    bl_description = "Change this starship's colours. DryDock repaints it (only in Blender: your save isn't changed)"
    bl_options = {"REGISTER", "UNDO"}
    name: bpy.props.StringProperty()
    action: bpy.props.EnumProperty(items=(("OPEN", "Open", ""), ("CLOSE", "Close", ""), ("RESET", "Reset", ""), ("SEND", "Send", "")), default="OPEN")

    @classmethod
    def description(cls, context, props):
        if props.action == "RESET":
            return "Put back the colours it came in with"
        if props.action == "SEND":
            return ("Send these colours to DryDock: it asks which ship in your save gets them and switches off its old colours "
                    "so the game shows them. Nothing reaches the game until you press Save to game in DryDock")
        return "Close the colours" if props.action == "CLOSE" else "Change this starship's colours (only in Blender: your save isn't changed)"

    def execute(self, context):
        scene = context.scene
        if self.action == "CLOSE":
            scene.harmonious_colour_ship = ""
            return {"FINISHED"}
        holder = bpy.data.collections.get(self.name)
        if holder is None or not holder.get(SHIP_REF):
            return {"CANCELLED"}
        if self.action == "RESET":
            holder[SHIP_COLS] = holder.get(SHIP_COLS0) or holder.get(SHIP_COLS)
            paint_soon(holder.name, 0)
        if self.action == "SEND":   # owner 2026-12-08: the colours into the game, through DryDock
            cols = [{"p": x["p"], "a": x["a"], "rgb": [round(float(v), 4) for v in x["rgb"][:3]]} for x in json.loads(holder.get(SHIP_COLS) or "[]")]
            try:
                editor_call("/api/live/starship/colours", {"ref": json.loads(holder[SHIP_REF]), "colours": cols}, timeout=10)
            except urllib.error.HTTPError as error:
                self.report({"ERROR"}, error.read().decode("utf-8", "replace").strip() or str(error))
                return {"CANCELLED"}
            except (urllib.error.URLError, OSError) as error:
                self.report({"ERROR"}, "Couldn't reach Harmonious DryDock: %s" % error)
                return {"CANCELLED"}
            PAINT["note"], PAINT["painted"] = "Sent to DryDock: pick the ship there", holder.name
            self.report({"INFO"}, "Sent to DryDock. Switch to it to choose which ship in your save gets them.")
            return {"FINISHED"}
        if not holder.get(SHIP_SW):   # a backdrop added before the swatches: ask DryDock for them once
            try:
                info = json.loads(editor_call("/api/live/starship/ref", {"ref": json.loads(holder[SHIP_REF])}, timeout=60).decode("utf-8"))
                holder[SHIP_SW] = json.dumps(info.get("swatches") or [])
            except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError):
                pass
        scene.harmonious_colour_ship = holder.name
        load_colours(context, holder)
        return {"FINISHED"}


class HARMONIOUS_OT_ship_swatch(bpy.types.Operator):
    """Paint this part of the ship in one of the game's own colours"""
    bl_idname = "harmonious.ship_swatch"
    bl_label = "Ship colour"
    bl_options = {"INTERNAL"}
    i: bpy.props.IntProperty(options={"SKIP_SAVE"})
    k: bpy.props.IntProperty(options={"SKIP_SAVE"})

    @classmethod
    def description(cls, context, props):
        holder = bpy.data.collections.get(context.scene.harmonious_colour_ship)
        sw = ship_swatches(holder) if holder else []
        return sw[props.k].get("name", "Colour") if 0 <= props.k < len(sw) else "A colour the game offers"

    def execute(self, context):
        scene = context.scene
        holder = bpy.data.collections.get(scene.harmonious_colour_ship)
        sw = ship_swatches(holder) if holder else []
        if not (0 <= self.k < len(sw)) or not (0 <= self.i < len(scene.harmonious_ship_colours)):
            return {"CANCELLED"}
        scene.harmonious_ship_colours[self.i].colour = [float(v) for v in sw[self.k]["rgb"][:3]]   # repaints (colour_changed)
        return {"FINISHED"}


_DOCK_ITEMS = []


def dock_items(self, context):
    global _DOCK_ITEMS
    _DOCK_ITEMS = [(str(i), n or "Ship %d" % (i + 1), "Bring %s in from the Dock Yard" % (n or "this ship")) for i, n in enumerate(LINK.get("dock") or [])] or [("-1", "No Dock Yard starships (or all are in your save)", "")]
    return _DOCK_ITEMS


def backdrops():
    return [c for c in bpy.data.collections if c.get(BACKDROP)]


class HARMONIOUS_OT_add_blend(bpy.types.Operator):
    bl_idname = "harmonious.add_blend"
    bl_label = "Add a corvette .blend"
    bl_description = "Bring a corvette (or any .blend) into this scene behind your traveller, to use as a backdrop: its parts come in as they are in that file, with an empty to move it by"
    bl_options = {"REGISTER", "UNDO"}
    filepath: bpy.props.StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    filter_glob: bpy.props.StringProperty(default="*.blend", options={"HIDDEN"})
    browse: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE", "HIDDEN"})

    def invoke(self, context, event):
        if self.browse or not self.filepath:
            context.window_manager.fileselect_add(self)
            return {"RUNNING_MODAL"}
        return self.execute(context)

    def execute(self, context):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            holder, n = add_blend(context, self.filepath)
        except (RuntimeError, OSError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        empty = next((o for o in holder.objects if o.type == "EMPTY" and o.name.endswith("(move me)")), None)
        if empty is not None:
            for x in context.selected_objects:
                x.select_set(False)
            empty.select_set(True)
            context.view_layer.objects.active = empty
        set_status("Added %s (%d parts): G moves it, R turns it" % (holder.name, n))
        self.report({"INFO"}, "Added %s: G moves it, R turns it, S scales it" % holder.name)
        return {"FINISHED"}


class HARMONIOUS_OT_backdrop(bpy.types.Operator):
    bl_idname = "harmonious.backdrop"
    bl_label = "Backdrop"
    bl_description = "Select it to move (G), turn (R) or scale (S) it, or take it out of this file"
    bl_options = {"REGISTER", "UNDO"}
    name: bpy.props.StringProperty()
    action: bpy.props.EnumProperty(items=(("SELECT", "Select", ""), ("REMOVE", "Remove", "")))

    @classmethod
    def description(cls, context, props):
        return "Take it out of this file" if props.action == "REMOVE" else "Select it: G moves it, R turns it, S scales it"

    def execute(self, context):
        holder = bpy.data.collections.get(self.name)
        if holder is None:
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        empty = next((o for o in holder.objects if o.type == "EMPTY" and o.name.endswith("(move me)")), None)
        if self.action == "SELECT":
            for x in context.selected_objects:
                x.select_set(False)
            if empty is not None:
                empty.hide_set(False)
                empty.select_set(True)
                context.view_layer.objects.active = empty
            return {"FINISHED"}
        colls = [holder] + list(holder.children_recursive)
        for o in list(holder.all_objects):
            if all(c in colls for c in o.users_collection):
                bpy.data.objects.remove(o, do_unlink=True)
        names = list(dict.fromkeys(c.name for c in colls))   # a collection can sit under two parents (the model)
        for n in reversed(names):
            c = bpy.data.collections.get(n)
            if c is not None:
                bpy.data.collections.remove(c)
        bpy.data.orphans_purge(do_recursive=True) if hasattr(bpy.data, "orphans_purge") else None
        return {"FINISHED"}


SHARE_TIP = ("Light your traveller here, frame it in Camera view, then go to Export: the picture and the 3D pose both go "
             "to DryDock's Holograms page.")


class HARMONIOUS_OT_tip(bpy.types.Operator):
    """A "?" that shows its text when the pointer rests on it."""
    bl_idname = "harmonious.tip"
    bl_label = ""
    bl_options = {"INTERNAL"}
    text: bpy.props.StringProperty(options={"SKIP_SAVE"})

    @classmethod
    def description(cls, context, props):
        return props.text

    def execute(self, context):
        return {"CANCELLED"}


def view3d(context):
    """The 3D view the panel is in (or the first one on screen)."""
    sp = getattr(context, "space_data", None)
    if sp is not None and sp.type == "VIEW_3D":
        return sp
    for area in (context.screen.areas if context.screen else ()):
        if area.type == "VIEW_3D":
            return area.spaces.active
    return None


def traveller_camera(context, make=True):
    scene = context.scene
    cam = scene.camera
    if cam is None and make:
        arm = find_traveller()
        meshes = traveller_meshes(arm) if arm is not None else []
        if not meshes:
            return None
        frame_camera(scene, meshes)
        cam = scene.camera
    if cam is not None and cam.type == "CAMERA":
        cam.data.show_passepartout = True
        cam.data.passepartout_alpha = 0.85   # outside the picture goes dark in the camera's view
    return cam


class HARMONIOUS_OT_camera(bpy.types.Operator):
    bl_idname = "harmonious.camera"
    bl_label = "Traveller camera"
    bl_description = "Select the camera that takes the picture (one is added looking at your traveller if there's none): G moves it, R turns it"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return find_traveller() is not None

    def execute(self, context):
        cam = traveller_camera(context)
        if cam is None:
            self.report({"ERROR"}, "Import your traveller first")
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for x in context.selected_objects:
            x.select_set(False)
        cam.hide_set(False)
        cam.select_set(True)
        context.view_layer.objects.active = cam
        self.report({"INFO"}, "Camera selected: G moves it, R turns it (over the 3D view)")
        return {"FINISHED"}


class HARMONIOUS_OT_camera_view(bpy.types.Operator):
    bl_idname = "harmonious.camera_view"
    bl_label = "See what the camera sees"
    bl_description = ("Look through the camera: the bright frame is exactly the picture. With Frame by moving the view on, "
                      "turning, zooming and panning the view moves the camera with it")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return find_traveller() is not None and view3d(context) is not None

    def execute(self, context):
        sp = view3d(context)
        r3d = sp.region_3d
        if r3d.view_perspective == "CAMERA":
            r3d.view_perspective = "PERSP"
            sp.lock_camera = False
            return {"FINISHED"}
        if traveller_camera(context) is None:
            self.report({"ERROR"}, "Import your traveller first")
            return {"CANCELLED"}
        r3d.view_perspective = "CAMERA"
        try:   # fill the view with the camera's frame
            with context.temp_override(area=next(a for a in context.screen.areas if a.spaces.active == sp)):
                bpy.ops.view3d.view_center_camera()
        except Exception:
            pass
        return {"FINISHED"}


class HARMONIOUS_OT_clean_view(bpy.types.Operator):
    bl_idname = "harmonious.clean_view"
    bl_label = "Clean view"
    bl_description = "Hide the lines and boxes of the camera, lights, bones and grid in this view, to see just your traveller (the picture isn't changed)"

    @classmethod
    def poll(cls, context):
        return view3d(context) is not None

    def execute(self, context):
        sp = view3d(context)
        clean = sp.overlay.show_overlays and sp.show_gizmo
        sp.overlay.show_overlays = not clean
        sp.show_gizmo = not clean
        return {"FINISHED"}


def clean_view_on(context):
    sp = view3d(context)
    return sp is not None and not (sp.overlay.show_overlays and sp.show_gizmo)


def lighting_changed(self, context):
    """Picking a lighting puts the lights in at once (owner 2026-11-13)."""
    arm = find_traveller()
    if arm is None or self.harmonious_lighting == "KEEP":
        return
    traveller_camera(context)
    light_traveller(self, arm, self.harmonious_lighting)
    set_glow(arm, self.harmonious_glow)
    ground_update(self)


class HARMONIOUS_PT_import(LiveLinkPanel, bpy.types.Panel):
    """Everything that comes in from DryDock (add-on 2.0.0, owner 2026-12-08): travellers, the build this file sends
    to your save, and backdrops (ships and .blends brought in as scenery)."""
    bl_label = "Import"
    bl_idname = "HARMONIOUS_PT_ll_import"
    bl_order = 3
    header_icon = ("s_import", "IMPORT")

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        # travellers
        box = layout.box()
        if LINK["state"] == "none":
            box.label(text="Travellers: open DryDock and a save", **ic("s_person", "USER"))
        elif LINK.get("traveller"):
            box.label(text="Traveller: " + LINK["traveller"], **ic("s_person", "USER"))
        else:
            box.label(text="Travellers: open a save in DryDock", **ic("s_person", "USER"))
        col = box.column(align=True)
        row = col.row(align=True)
        row.enabled = bool(LINK.get("traveller"))
        row.operator(HARMONIOUS_OT_traveller.bl_idname, **ic("s_import", "IMPORT"))
        row = col.row(align=True)   # the travellers other people shared, kept in DryDock
        row.enabled = LINK["state"] != "none"
        row.menu(HARMONIOUS_MT_shared.bl_idname, text="Import a shared traveller" + (" (%d)" % len(LINK["shared"]) if LINK["shared"] else ""), icon="COMMUNITY")
        # the build this file sends to the save
        draw_build(context, layout)
        # scenery
        box = layout.box()
        box.label(text="Backdrops (scenery, not sent to your save)", **ic("s_ship", "SCENE_DATA"))
        col = box.column(align=True)
        col.label(text="A starship from your save")
        row = col.row(align=True)
        row.prop(scene, "harmonious_ship", text="")
        add = row.row(align=True)
        add.enabled = bool(LINK.get("ships"))
        add.operator(HARMONIOUS_OT_add_starship.bl_idname, text="Add", icon="ADD").source = "SAVE"
        if LINK.get("dock"):
            col = box.column(align=True)
            col.label(text="A starship from the Dock Yard")
            row = col.row(align=True)
            row.prop(scene, "harmonious_dock_ship", text="")
            row.operator(HARMONIOUS_OT_add_starship.bl_idname, text="Add", icon="ADD").source = "DOCK"
        col = box.column(align=True)
        col.label(text="A corvette or base (its .blend)")
        row = col.row(align=True)
        row.prop(scene, "harmonious_blend", text="")
        add = row.row(align=True)
        add.enabled = bool(scene.harmonious_blend)
        op = add.operator(HARMONIOUS_OT_add_blend.bl_idname, text="Add", icon="ADD")
        op.filepath = scene.harmonious_blend
        col.operator(HARMONIOUS_OT_add_blend.bl_idname, text="Choose any .blend file…", icon="FILE_FOLDER").browse = True


class HARMONIOUS_PT_scene(LiveLinkPanel, bpy.types.Panel):
    """What has been brought in (owner 2026-12-08: Import shows what can come in; what's in the scene, its colours and
    the buttons to pick it go here): the travellers, who the tools work on, and the backdrops with their colours."""
    bl_label = "Your scene"
    bl_idname = "HARMONIOUS_PT_ll2_scene"
    bl_order = 5
    header_icon = ("s_ship", "OUTLINER_COLLECTION")

    @classmethod
    def poll(cls, context):
        return bool(travellers()) or bool(backdrops())

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        everyone = travellers()
        if everyone:
            box = layout.box()
            arm = find_traveller()
            box.label(text="Travellers" + (" (the tools work on the one picked)" if len(everyone) > 1 else ""), **ic("s_person", "USER"))
            col = box.column(align=True)
            for t in everyone:
                col.operator(HARMONIOUS_OT_choose_traveller.bl_idname, text=traveller_label(t), depress=t == arm and len(everyone) > 1, icon="USER").name = t.name
        have = backdrops()
        if have:
            lst = layout.box()
            lst.label(text="Ships and backdrops", **ic("s_ship", "SCENE_DATA"))
            for c in have:
                row = lst.row(align=True)
                sel = row.operator(HARMONIOUS_OT_backdrop.bl_idname, text=c.name, icon="RESTRICT_SELECT_OFF")
                sel.name, sel.action = c.name, "SELECT"
                if c.get(SHIP_REF):
                    open_ = scene.harmonious_colour_ship == c.name
                    cb = row.operator(HARMONIOUS_OT_ship_colours.bl_idname, text="", icon="COLOR", depress=open_)
                    cb.name, cb.action = c.name, ("CLOSE" if open_ else "OPEN")
                rm = row.operator(HARMONIOUS_OT_backdrop.bl_idname, text="", icon="X")
                rm.name, rm.action = c.name, "REMOVE"
                if c.get(SHIP_REF) and scene.harmonious_colour_ship == c.name:
                    cbox = lst.box()
                    cbox.label(text="Colours", icon="COLOR")
                    if PAINT["busy"] or (PAINT["due"] and PAINT["ship"] == c.name):
                        cbox.label(text="Painting…", icon="TIME")
                    elif PAINT.get("note") and PAINT.get("painted") == c.name:
                        cbox.label(text=PAINT["note"], icon="CHECKMARK" if PAINT["note"].startswith("Repainted") else "INFO")
                    cc = cbox.column(align=True)
                    sw = ship_swatches(c)
                    if sw:
                        cbox.label(text="Only the game's own colours", icon="INFO")
                    for i, x in enumerate(scene.harmonious_ship_colours):
                        if not sw:
                            r2 = cc.row(align=True)
                            r2.label(text=x.label)
                            r2.prop(x, "colour", text="")
                            continue
                        k, d = nearest_swatch(x.colour, sw)
                        head = cc.row(align=True)
                        head.label(text=x.label)
                        head.label(text=(sw[k].get("name", "") if d < 0.0004 else "Now: not a game colour"), icon_value=swatch_icon(x.colour))
                        grid = cc.grid_flow(row_major=True, columns=10, even_columns=True, even_rows=True, align=True)
                        for n, s in enumerate(sw):
                            op = grid.operator(HARMONIOUS_OT_ship_swatch.bl_idname, text="", icon_value=swatch_icon(s["rgb"]), depress=(n == k and d < 0.0004))
                            op.i, op.k = i, n
                        cc.separator()
                    rs = cbox.operator(HARMONIOUS_OT_ship_colours.bl_idname, text="Put back its own colours", icon="LOOP_BACK")
                    rs.name, rs.action = c.name, "RESET"
                    row = cbox.row()
                    row.scale_y = 1.2
                    row.enabled = LINK["state"] != "none"
                    sd = row.operator(HARMONIOUS_OT_ship_colours.bl_idname, text="Send colours to DryDock (for the game)", **ic("s_export", "EXPORT"))
                    sd.name, sd.action = c.name, "SEND"


class HARMONIOUS_PT_light(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Lighting"
    bl_idname = "HARMONIOUS_PT_ll2_light"
    bl_order = 4
    header_icon = ("s_light", "LIGHT_AREA")

    @classmethod
    def poll(cls, context):
        return has_traveller()

    def draw_header_preset(self, context):
        self.layout.operator(HARMONIOUS_OT_tip.bl_idname, text="", icon="QUESTION", emboss=False).text = SHARE_TIP

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        row = layout.row(align=True)
        row.label(text="", **ic("s_light", "LIGHT"))
        row.prop(scene, "harmonious_lighting", text="")
        layout.prop(scene, "harmonious_glow")
        layout.prop(scene, "harmonious_ground")
        lights = scene_lights(scene)
        if lights:
            lb = layout.box()
            lb.label(text="Lights (click one, then G or R)", icon="LIGHT")
            for o in lights:
                col = lb.column(align=True)
                col.operator(HARMONIOUS_OT_select_light.bl_idname, text=o.name, icon="RESTRICT_SELECT_OFF", depress=o.select_get() and context.mode == "OBJECT").name = o.name
                row = col.row(align=True)
                row.prop(o.data, "energy", text="Power")
                row.prop(o.data, "color", text="")
            if scene.harmonious_lighting != "KEEP":
                tip = lb.column(align=True)
                tip.scale_y = 0.8
                for line in wrap("Changed them? Set Lighting to Keep my lights so they stay."):
                    tip.label(text=line)


class HARMONIOUS_PT_camera(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Camera view"
    bl_idname = "HARMONIOUS_PT_ll_camera"
    bl_order = 10
    header_icon = ("s_camera", "VIEW_CAMERA")

    @classmethod
    def poll(cls, context):
        return has_traveller()

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        cam = scene.camera
        col = layout.column(align=True)
        col.operator(HARMONIOUS_OT_camera.bl_idname, depress=cam is not None and cam.select_get() and context.mode == "OBJECT", **ic("s_camera", "CAMERA_DATA"))
        sp = view3d(context)
        through = sp is not None and sp.region_3d is not None and sp.region_3d.view_perspective == "CAMERA"
        col.operator(HARMONIOUS_OT_camera_view.bl_idname, text="Back to the normal view" if through else "See what the camera sees",
                     icon="VIEW_CAMERA" if not through else "VIEW_PERSPECTIVE", depress=through)
        if through and sp is not None:
            col.prop(sp, "lock_camera", text="Frame by moving the view", icon="LOCKED" if sp.lock_camera else "UNLOCKED")
        clean = clean_view_on(context)
        col.operator(HARMONIOUS_OT_clean_view.bl_idname, text="Show the lines again" if clean else "Clean view (hide lines and boxes)",
                     icon="HIDE_ON" if clean else "HIDE_OFF", depress=clean)

# ------------------------------------------------------------------ 3D printing (owner 2026-11-13, a Discord idea:
# miniatures of your traveller). The game's model is many overlapping pieces with paper-thin cloth and open edges,
# which slicers can't print, so the posed traveller is made into one solid: every piece thickened (Solidify, so cloth
# gets a printable wall), then rebuilt as one closed surface (voxel Remesh, which also fuses the overlaps), standing on
# a round base, scaled so the figure is the height asked for, and written as a binary STL in millimetres.
# Sizes (owner 2026-11-13: a 32 mm figure lacks detail; let people print bigger, with the detail growing with it)
PRINT_SIZES = (
    ("TABLETOP", "Tabletop miniature (32 mm)", "Board-game size", 32.0),
    ("HEROIC", "Heroic miniature (54 mm)", "Bigger display miniature", 54.0),
    ("FIGURE", "Action figure (6 in, 152 mm)", "Action figure size", 152.0),
    ("COLLECTOR", "Collector figure (12 in, 305 mm)", "Large statue size", 305.0),
    ("CUSTOM", "Custom height", "Any height you type in", 0.0),
)
PRINT_DETAIL = (
    ("AUTO", "Auto", "Picked for the size: more detail the bigger the print"),
    ("QUICK", "Quick", "Coarse and fast: a test print"),
    ("NORMAL", "Normal", "Good for miniatures"),
    ("HIGH", "High", "Sharper, for bigger prints"),
    ("ULTRA", "Ultra", "As sharp as the game's model allows; a big file, slower to make (needs plenty of memory)"),
    ("ORIGINAL", "Game mesh as is", "Every triangle of the game's model, not fused into one solid: the most detail, but thin cloth "
                 "and overlapping pieces are left for your slicer or a mesh-repair tool to sort out"),
)
PRINT_VOXELS = {"QUICK": 250, "NORMAL": 420, "HIGH": 700, "ULTRA": 1000}   # voxels over the figure's height


def print_height(scene):
    size = next((x for x in PRINT_SIZES if x[0] == scene.harmonious_print_size), None)
    return size[3] if size and size[3] > 0 else scene.harmonious_print_height


def print_detail(scene, height_mm=None):
    d = scene.harmonious_print_detail
    if d != "AUTO":
        return d
    h = height_mm or print_height(scene)
    return "NORMAL" if h <= 40 else "HIGH" if h <= 100 else "ULTRA"


def print_base_mm(scene, height_mm=None):
    """The base's diameter: the size typed in, or one that fits the figure (25 mm for tabletop)."""
    if scene.harmonious_print_base_mm > 0:
        return scene.harmonious_print_base_mm
    h = height_mm or print_height(scene)
    return max(25.0, round(h * 0.6 / 5) * 5)


def print_estimate(detail):
    """Rough triangles and STL size for a detail level (measured on the owner's traveller)."""
    n = 150000 if detail == "ORIGINAL" else int(6.5 * PRINT_VOXELS.get(detail, 420) ** 2)
    return n, n * 50 / 1048576
PRINT_WALL_MM = 0.8    # thinnest wall a printer manages well
PRINT_BASE_MM = 3.0    # base thickness
PRINT_MAX_INPUT = 1500000   # triangles the solid is made from at most


def _print_meshes(arm):
    out = list(traveller_meshes(arm))
    for t in held_tools(arm):
        out.extend(o for o in [t] + list(t.children_recursive) if o.type == "MESH")
    return [o for o in out if o.visible_get() or not o.hide_render]


def write_stl(path, mesh, scale, shift):
    """Binary STL of a mesh's triangles, coordinates × scale after adding shift (so millimetres, resting on z = 0)."""
    import struct
    import numpy as np
    mesh.calc_loop_triangles()
    nv, nt = len(mesh.vertices), len(mesh.loop_triangles)
    co = np.empty(nv * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", co)
    co = (co.reshape(nv, 3) + np.array(shift, dtype=np.float32)) * np.float32(scale)
    tri = np.empty(nt * 3, dtype=np.int32)
    mesh.loop_triangles.foreach_get("vertices", tri)
    tri = tri.reshape(nt, 3)
    a, b, c = co[tri[:, 0]], co[tri[:, 1]], co[tri[:, 2]]
    n = np.cross(b - a, c - a)
    ln = np.linalg.norm(n, axis=1)
    n = n / np.where(ln > 0, ln, 1)[:, None]
    rec = np.zeros(nt, dtype=[("n", "<f4", 3), ("a", "<f4", 3), ("b", "<f4", 3), ("c", "<f4", 3), ("x", "<u2")])
    rec["n"], rec["a"], rec["b"], rec["c"] = n, a, b, c
    with open(path, "wb") as f:
        f.write(b"Harmonious LiveLink miniature".ljust(80, b" "))
        f.write(struct.pack("<I", nt))
        f.write(rec.tobytes())
    return nt


PREVIEW_TAG = "harmonious_print_preview"
PREVIEW_NAME = "Print preview"


PRINT_SHIP_SIZES = (
    ("SMALL", "Small (100 mm long)", "Fits a desk", 100.0),
    ("MEDIUM", "Medium (150 mm long)", "A display model", 150.0),
    ("LARGE", "Large (250 mm long)", "A big display piece", 250.0),
    ("SAME", "Same scale as the figure", "Matches the traveller's print size (corvettes come out very big)", -1.0),
    ("CUSTOM", "Custom length", "Any length you type in", 0.0),
)
_PRINT_ITEMS = []


SCENE_BUILD = "SCENE"   # the print target that is this file's own build (a corvette or base opened in Blender)


def scene_build_objects(scene, first=False):
    """What this file's own build is made of: every visible mesh or instancing empty that isn't the traveller, a
    multi-tool in their hand, a print preview or a backdrop (owner 2026-11-13: the corvette's own .blend had no way
    to print). first=True stops at the first one (to know there is one)."""
    skip = set()
    arm = find_traveller()
    if arm is not None:
        skip.add(arm)
        skip.update(traveller_meshes(arm))
        for t in held_tools(arm):
            skip.add(t)
            skip.update(t.children_recursive)
    for c in backdrops():
        skip.update(c.all_objects)
    out = []
    for o in scene.objects:
        if o in skip or o.get(PREVIEW_TAG) or o.get(GROUND_TAG) or o.get(FILM_TAG) or o.hide_render or not o.visible_get():
            continue
        if (o.type == "MESH" and o.data is not None and len(o.data.vertices)) or \
                (o.instance_type == "COLLECTION" and o.instance_collection is not None):
            out.append(o)
            if first:
                break
    return out


def scene_build_name(scene):
    if scene.harmonious_target_slot >= 0 and scene.harmonious_target_name:
        return scene.harmonious_target_name
    base = base_info(scene)
    if base and base.get("name"):
        return base["name"]
    return os.path.splitext(os.path.basename(bpy.data.filepath))[0] if bpy.data.filepath else "Build"


def print_targets(self, context):
    """What can be printed: the traveller, this file's own build, then each corvette added as a backdrop. Numbered so
    a stored pick doesn't slide onto another one when the traveller comes or goes."""
    global _PRINT_ITEMS
    items = []
    if find_traveller() is not None:
        items.append(("TRAVELLER", "Your traveller", "Your posed traveller with the multi-tool in their hand", ICON_ID("printme"), 0))
    sc = context.scene if context is not None else bpy.context.scene
    if sc is not None and scene_build_objects(sc, first=True):
        items.append((SCENE_BUILD, scene_build_name(sc) + " (this file)", "The build in this file, as it shows in the 3D view", ICON_ID("printship"), 1))
    for i, c in enumerate(backdrops()):
        items.append(("SHIP:" + c.name, c.name, "The backdrop " + c.name, ICON_ID("printship"), 2 + i))
    if not items:
        items.append(("NONE", "Nothing to print yet", "Import your traveller or open a corvette or base", 0, 99))
    _PRINT_ITEMS = items
    return items


def print_target(scene):
    """The panel's pick, or the first thing that can be printed when the pick has gone."""
    try:
        t = scene.harmonious_print_target
    except Exception:
        t = ""
    ids = [x[0] for x in print_targets(None, bpy.context)]
    return t if t in ids else ids[0]


def print_ship(scene):
    """None for the traveller, SCENE_BUILD for this file's build, else the backdrop's collection."""
    t = print_target(scene)
    if t == SCENE_BUILD:
        return SCENE_BUILD
    return bpy.data.collections.get(t[5:]) if t.startswith("SHIP:") else None


def can_print(context):
    return print_target(context.scene) != "NONE"


class HARMONIOUS_OT_print_pick(bpy.types.Operator):
    """The print's subject is kept as text, picked from this menu: a stored enum number slid onto another item (or
    none) when the traveller came or went."""
    bl_idname = "harmonious.print_pick"
    bl_label = "Print"
    bl_description = "What to print: your traveller, this file's corvette or base, or a backdrop"
    bl_property = "target"
    target: bpy.props.EnumProperty(items=print_targets)

    def execute(self, context):
        context.scene.harmonious_print_target = self.target
        return {"FINISHED"}


def print_size(scene, ship=None, model_size=None):
    """The print's measured size in mm: the figure's height, or a ship's length."""
    if ship is None:
        return print_height(scene)
    size = next((x for x in PRINT_SHIP_SIZES if x[0] == scene.harmonious_print_ship_size), PRINT_SHIP_SIZES[1])
    if size[0] == "CUSTOM":
        return scene.harmonious_print_ship_mm
    if size[0] == "SAME" and model_size:
        arm = find_traveller()
        if arm is not None:
            fig = traveller_box(arm)[1]
            return max(20.0, model_size * print_height(scene) / max(fig, 1e-3))
        return 150.0
    return size[3]


def make_print(context):
    """The print model for the panel's settings: (solid, scale, measured size, name, offset to stand a preview at)."""
    sc = context.scene
    arm = find_traveller()
    ship = print_ship(sc)
    fwd, left, up = body_frame(arm) if arm is not None else (None, None, None)
    if ship is None:
        if arm is None:
            raise RuntimeError("Import your traveller first")
        h = print_height(sc)
        solid, scale, H = make_print_mesh(context, arm, h, sc.harmonious_print_base, print_base_mm(sc, h), print_detail(sc, h))
        name = str(arm.get("harmonious_traveller") or LINK.get("traveller") or "Traveller")
        return solid, scale, H, h, name, -left * H * 0.9
    import mathutils
    if ship == SCENE_BUILD:
        box = _bounds(scene_build_objects(sc))
        name = scene_build_name(sc)
    else:
        box = _bounds([backdrop_empty(ship)]) if backdrop_empty(ship) is not None else None
        name = ship.name
    L = max((box[1] - box[0]).x, (box[1] - box[0]).y, (box[1] - box[0]).z) if box else 40.0
    mm = print_size(sc, ship, L)
    base = sc.harmonious_print_base_mm if sc.harmonious_print_base_mm > 0 else max(40.0, min(140.0, round(mm * 0.45 / 5) * 5))
    solid, scale, H = make_print_mesh(context, arm, mm, True, base, print_detail(sc, mm), ship=ship, stand=sc.harmonious_print_stand)
    side = (-left if left is not None else mathutils.Vector((1, 0, 0)))
    return solid, scale, H, mm, name, side * (H * 1.1)


def print_traveller(context, arm, height_mm, base, base_mm, detail, keep):
    """Make the posed traveller printable and write it; returns (file, triangles, size in mm (w, d, h))."""
    solid, scale, H = make_print_mesh(context, arm, height_mm, base, base_mm, detail)
    return _print_out(context, arm, solid, scale, H, height_mm, keep)


def print_size_mm(mesh, scale):
    xs = [v.co.x for v in mesh.vertices]
    ys = [v.co.y for v in mesh.vertices]
    zs = [v.co.z for v in mesh.vertices]
    return tuple((max(a) - min(a)) * scale * 1000 for a in (xs, ys, zs))


def _traveller_bmesh(context, arm):
    import bmesh
    dg = context.evaluated_depsgraph_get()
    bm = bmesh.new()
    for o in _print_meshes(arm):
        ev = o.evaluated_get(dg)
        tmp = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=False, depsgraph=dg)
        tmp.transform(o.matrix_world)
        bm.from_mesh(tmp)
        bpy.data.meshes.remove(tmp)
    return bm


def backdrop_empty(holder):
    """The empty that moves a backdrop: the one that instances its model, or a starship's handle."""
    return next((o for o in holder.objects if o.instance_type == "COLLECTION" and o.instance_collection is not None), None) \
        or next((o for o in holder.objects if o.type == "EMPTY" and o.name.endswith("(move me)")), None)


def _np_mesh(data, M=None):
    """A mesh's vertices (n×3, transformed by M), loop vertex indices and polygon loop starts, as numpy arrays."""
    import numpy as np
    n = len(data.vertices)
    co = np.empty(n * 3, dtype=np.float32)
    data.vertices.foreach_get("co", co)
    co = co.reshape(n, 3)
    if M is not None:
        R = np.array([[M[i][j] for j in range(3)] for i in range(3)], dtype=np.float32)
        t = np.array([M[i][3] for i in range(3)], dtype=np.float32)
        co = co @ R.T + t
    lv = np.empty(len(data.loops), dtype=np.int32)
    data.loops.foreach_get("vertex_index", lv)
    ls = np.empty(len(data.polygons), dtype=np.int32)
    data.polygons.foreach_get("loop_start", ls)
    return co, lv, ls


def _np_join(pieces):
    import numpy as np
    cos, lvs, lss = [], [], []
    nv = nl = 0
    for co, lv, ls in pieces:
        cos.append(co)
        lvs.append(lv + nv)
        lss.append(ls + nl)
        nv += len(co)
        nl += len(lv)
    return np.concatenate(cos), np.concatenate(lvs), np.concatenate(lss)


def _np_to_mesh(name, co, lv, ls):
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(co))
    me.vertices.foreach_set("co", co.ravel())
    me.loops.add(len(lv))
    me.loops.foreach_set("vertex_index", lv)
    me.polygons.add(len(ls))
    me.polygons.foreach_set("loop_start", ls)
    me.update()
    return me


def _np_cone(radius1, radius2, depth, at, segments=96):
    """A capped cylinder (cone) as numpy arrays, centred at `at`."""
    import bmesh
    import mathutils
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=segments, radius1=radius1, radius2=radius2, depth=depth,
                          matrix=mathutils.Matrix.Translation(at))
    tmp = bpy.data.meshes.new("print cone")
    bm.to_mesh(tmp)
    bm.free()
    out = _np_mesh(tmp)
    bpy.data.meshes.remove(tmp)
    return out


def _ship_arrays(holder):
    """A backdrop's build (or, for SCENE_BUILD, this file's own build) as numpy arrays in world space (its parts,
    collection instances made real). Charon Forge corvettes run to millions of triangles, so this stays in numpy
    rather than bmesh (bmesh ran out of memory), and nothing is removed while parts are read (that left stale
    references and crashed Blender)."""
    import mathutils
    parts = []

    def walk(o, M, depth=0):
        if o.type == "MESH" and o.data is not None and len(o.data.vertices) and not o.hide_render:
            parts.append((o.data, M @ o.matrix_world))
        if o.instance_type == "COLLECTION" and o.instance_collection is not None and depth < 6:
            coll = o.instance_collection
            inner = M @ o.matrix_world @ mathutils.Matrix.Translation(-coll.instance_offset)
            for x in list(coll.all_objects):   # (a parented part's matrix_world already holds its parent's)
                walk(x, inner, depth + 1)

    if holder == SCENE_BUILD:
        for x in scene_build_objects(bpy.context.scene):
            walk(x, mathutils.Matrix.Identity(4))
    else:
        empty = backdrop_empty(holder)
        if empty is None:
            return None
        coll = empty.instance_collection
        if coll is None:   # a starship's own parts, hung on its handle
            for x in list(holder.all_objects):
                walk(x, mathutils.Matrix.Identity(4))
        else:
            inner = empty.matrix_world @ mathutils.Matrix.Translation(-coll.instance_offset)
            for x in list(coll.all_objects):
                walk(x, inner)
    if not parts:
        return None
    return _np_join([_np_mesh(d, M) for d, M in parts])


def _flight_stand(co, size_mm, base_mm, to_model):
    """Lift the ship (co, in place) and return a round base and a peg up to the lowest part of the hull near its
    middle, as arrays to join."""
    import numpy as np
    clear = to_model(max(25.0, size_mm * 0.18))
    co[:, 2] += clear
    floor = float(co[:, 2].min()) - clear
    cx, cy = float(co[:, 0].mean()), float(co[:, 1].mean())
    span = float(max(np.ptp(co[:, 0]), np.ptp(co[:, 1])))
    d2 = (co[:, 0] - cx) ** 2 + (co[:, 1] - cy) ** 2
    hx, hy, hz = cx, cy, float(co[:, 2].min())   # no vertex near the middle (a big flat panel): its lowest level
    for r in (0.03, 0.06, 0.12, 0.25):
        near = d2 < (span * r) ** 2
        if near.any():
            i = int(np.argmin(np.where(near, co[:, 2], np.inf)))
            hx, hy, hz = float(co[i][0]), float(co[i][1]), float(co[i][2])
            break
    depth = to_model(4.0)
    base = _np_cone(to_model(base_mm / 2), to_model(base_mm / 2) * 0.95, depth, (hx, hy, floor + depth / 2))
    top = hz + to_model(2.0)
    r = max(2.5, size_mm * 0.012)   # a thicker peg for a bigger ship
    peg = _np_cone(to_model(r), to_model(r * 0.8), top - floor, (hx, hy, floor + (top - floor) / 2), segments=32)
    return [base, peg]


def make_print_mesh(context, arm, height_mm, base, base_mm, detail, ship=None, stand="STAND"):
    with all_pieces_shown(arm if ship is None else None):   # a print has every part, hidden in Blender or not
        return _make_print_mesh(context, arm, height_mm, base, base_mm, detail, ship, stand)


def _make_print_mesh(context, arm, height_mm, base, base_mm, detail, ship=None, stand="STAND"):
    """The printable solid (a new mesh at the model's own size), the print scale and the model's measured size: the
    traveller's height, or a ship's longest side (ship: a backdrop collection; stand: STAND puts it on a flight stand,
    FLAT leaves it to rest on the plate)."""
    import bmesh
    import mathutils
    import numpy as np
    if ship is not None:
        arr = _ship_arrays(ship)
        if arr is None:
            raise RuntimeError("There's nothing to print")
        co, lv, ls = arr
        H = max(float(np.ptp(co[:, 0])), float(np.ptp(co[:, 1])), float(np.ptp(co[:, 2])), 1e-3)   # its longest side
        scale = height_mm / H / 1000.0
        to_model = lambda mm: mm / 1000.0 / scale
        pieces = [(co, lv, ls)]
        if stand == "STAND":
            pieces += _flight_stand(co, height_mm, base_mm, to_model)
        me = _np_to_mesh("Miniature", *_np_join(pieces))
        del co, lv, ls, pieces, arr
    else:
        bm = _traveller_bmesh(context, arm)
        if not bm.verts:
            bm.free()
            raise RuntimeError("There's nothing to print")
        zs = [v.co.z for v in bm.verts]
        lo_z, hi_z = min(zs), max(zs)
        H = max(hi_z - lo_z, 1e-3)
        scale = height_mm / H / 1000.0   # model metres -> print metres
        to_model = lambda mm: mm / 1000.0 / scale
        if base:
            # under the feet: the figure's footprint centre, its top a little above the soles so they fuse with it
            pts = [v.co for v in bm.verts if v.co.z < lo_z + H * 0.06] or [v.co for v in bm.verts]
            cx = sum(p.x for p in pts) / len(pts)
            cy = sum(p.y for p in pts) / len(pts)
            depth = to_model(PRINT_BASE_MM)
            top = lo_z + to_model(0.4)
            bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=96, radius1=to_model(base_mm / 2),
                                  radius2=to_model(base_mm / 2) * 0.97, depth=depth,
                                  matrix=mathutils.Matrix.Translation((cx, cy, top - depth / 2)))
        me = bpy.data.meshes.new("Miniature")
        bm.to_mesh(me)
        bm.free()
    ob = bpy.data.objects.new("Miniature", me)
    context.scene.collection.objects.link(ob)
    try:
        if detail == "ORIGINAL":   # the game's own triangles, left for the slicer to fuse
            return me.copy(), scale, H
        # Thin cloth gets a printable wall; a corvette's millions of triangles go straight to the voxel rebuild
        # (a wall on 6 million triangles, or thinning them first, ran out of memory; the hull's parts are closed)
        if len(me.polygons) <= PRINT_MAX_INPUT:
            sol = ob.modifiers.new("Wall", "SOLIDIFY")
            sol.thickness = to_model(PRINT_WALL_MM)
            sol.offset = 0.0
            sol.use_even_offset = False   # even thickness throws sharp corners metres out (it ran out of memory)
        rem = ob.modifiers.new("Solid", "REMESH")
        rem.mode = "VOXEL"
        rem.voxel_size = H / PRINT_VOXELS.get(detail, 420)
        rem.adaptivity = 0.0
        rem.use_smooth_shade = True
        context.view_layer.update()
        dg = context.evaluated_depsgraph_get()
        solid = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), preserve_all_data_layers=False, depsgraph=dg)
        return solid, scale, H
    finally:
        bpy.data.objects.remove(ob, do_unlink=True)
        bpy.data.meshes.remove(me)


def _print_out(context, arm, solid, scale, H, height_mm, keep, name=None, offset=None):
    """Write the print model as an STL (and keep a copy to look at when asked)."""
    import datetime
    if not len(solid.vertices):
        raise RuntimeError("The solid came out empty")
    zs = [v.co.z for v in solid.vertices]
    shift = (0.0, 0.0, -min(zs))
    name = name or str(arm.get("harmonious_traveller") or LINK.get("traveller") or "Traveller")
    folder = LINK.get("exports") or (os.path.dirname(bpy.data.filepath) if bpy.data.filepath else os.path.expanduser("~"))
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, "%s print %dmm %s.stl" % (name, round(height_mm), datetime.datetime.now().strftime("%Y-%m-%d %H%M%S")))
    nt = write_stl(out, solid, scale * 1000.0, shift)
    xs = [v.co.x for v in solid.vertices]
    ys = [v.co.y for v in solid.vertices]
    size = ((max(xs) - min(xs)) * scale * 1000, (max(ys) - min(ys)) * scale * 1000, (max(zs) - min(zs)) * scale * 1000)
    if keep:
        show_preview(context, arm, solid, scale, H, offset)
    else:
        bpy.data.meshes.remove(solid)
    return out, nt, size


def clear_preview():
    for o in [o for o in bpy.data.objects if o.get(PREVIEW_TAG)]:
        data = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if data is not None and data.users == 0:
            bpy.data.meshes.remove(data)


def show_preview(context, arm, solid, scale, H, offset=None):
    """The print model beside the traveller, at the traveller's size, in a plain grey like a printed figure before
    it's painted; left out of pictures, 3D sends and ship sends."""
    clear_preview()
    ob = bpy.data.objects.new(PREVIEW_NAME, solid)
    ob[PREVIEW_TAG] = 1
    ob["harmonious_print_mm"] = list(print_size_mm(solid, scale))
    context.scene.collection.objects.link(ob)
    mat = bpy.data.materials.get("Harmonious print grey") or bpy.data.materials.new("Harmonious print grey")
    mat.diffuse_color = (0.55, 0.56, 0.58, 1.0)
    mat.roughness = 0.55
    try:
        mat.use_nodes = True
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = (0.55, 0.56, 0.58, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.55
    except Exception:
        pass
    solid.materials.clear()
    solid.materials.append(mat)
    for poly in solid.polygons:
        poly.use_smooth = True
    ob.hide_render = True
    if offset is None:   # the model is built where the traveller stands: beside them
        fwd, left, up = body_frame(arm)
        offset = -left * H * 0.9
    ob.location = (offset[0], offset[1], 0.0)
    return ob


class HARMONIOUS_OT_print_preview(bpy.types.Operator):
    bl_idname = "harmonious.print_preview"
    bl_label = "Preview the print"
    bl_description = ("Make the print model and stand it beside what you're printing in plain grey, as it comes off a printer, "
                      "to look over before you export it (nothing is saved)")
    bl_options = {"REGISTER", "UNDO"}
    remove: bpy.props.BoolProperty(options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return can_print(context)

    def execute(self, context):
        if self.remove:
            clear_preview()
            return {"FINISHED"}
        sc = context.scene
        arm = find_traveller()
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            solid, scale, H, mm, name, offset = make_print(context)
        except (RuntimeError, ValueError) as error:
            self.report({"ERROR"}, "Couldn't make the print model: %s" % error)
            return {"CANCELLED"}
        ob = show_preview(context, arm, solid, scale, H, offset)
        for x in context.selected_objects:
            x.select_set(False)
        ob.select_set(True)
        context.view_layer.objects.active = ob
        try:   # bring it into view
            if context.area is not None and context.area.type == "VIEW_3D":
                bpy.ops.view3d.view_selected()
        except RuntimeError:
            pass
        w, d, z = ob["harmonious_print_mm"]
        set_status("Print preview: %.0f × %.0f × %.0f mm, %s triangles" % (w, d, z, "{:,}".format(len(solid.polygons))))
        return {"FINISHED"}


class HARMONIOUS_OT_print(bpy.types.Operator):
    bl_idname = "harmonious.print"
    bl_label = "Export for 3D printing"
    bl_description = ("Make what you picked (your posed traveller, this file's corvette or base, or a backdrop) one solid, printable "
                      "model at the size you set, and save it as an STL in millimetres to the Exports folder")

    @classmethod
    def poll(cls, context):
        return can_print(context)

    def execute(self, context):
        sc = context.scene
        arm = find_traveller()
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            solid, scale, H, mm, name, offset = make_print(context)
            out, nt, size = _print_out(context, arm, solid, scale, H, mm, sc.harmonious_print_keep, name, offset)
        except (RuntimeError, OSError, ValueError) as error:
            self.report({"ERROR"}, "Couldn't make the print: %s" % error)
            return {"CANCELLED"}
        msg = "Saved %s (%s triangles, %.0f × %.0f × %.0f mm)" % (os.path.basename(out), "{:,}".format(nt), *size)
        set_status(msg)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


PICTURE_STEPS = (
    "Pose your traveller: pick a pose in Pose, or go to Pose Mode, click parts of the body and turn them (R).",
    "Optional: put a ship, corvette or any .blend behind them: Import, Backdrops.",
    "Pick a lighting in Lighting.",
    "In Camera view, press Traveller camera, then See what the camera sees, and move the view to frame the picture.",
    "Quality (here in Export): Best for the finished picture (slower), Quick to check.",
    "Press Render a picture. It's saved to the Exports folder and shows on DryDock's Holograms page, ready for a background, glyphs and text.",
)


class HARMONIOUS_PT_export(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Export"
    bl_idname = "HARMONIOUS_PT_ll2_export"
    bl_order = 2
    header_icon = ("s_export", "EXPORT")

    @classmethod
    def poll(cls, context):
        return has_traveller()

    def draw(self, context):
        layout = self.layout
        big = layout.row()
        big.scale_y = 1.3
        big.operator(HARMONIOUS_OT_picture.bl_idname, **ic("s_picture", "RENDER_STILL"))
        row = layout.row(align=True)
        row.label(text="Quality")
        row.prop(context.scene, "harmonious_quality", expand=True)
        send = layout.row()
        send.enabled = LINK["state"] != "none"
        send.operator(HARMONIOUS_OT_send_pose.bl_idname, **ic("s_export", "EXPORT"))
        # owner 2026-11-14 (a tester "barely figured out how to get that image to show up"): the whole way, in order
        sc = context.scene
        steps = layout.box()
        steps.prop(sc, "harmonious_show_steps", text="Make a picture, step by step", icon="TRIA_DOWN" if sc.harmonious_show_steps else "TRIA_RIGHT", emboss=False)
        if sc.harmonious_show_steps:
            for n, text in enumerate(PICTURE_STEPS, 1):
                lines = wrap(text, 37)
                col = steps.column(align=True)
                col.scale_y = 0.8
                for k, line in enumerate(lines):
                    col.label(text=("%d.  " % n if k == 0 else "     ") + line)


class HARMONIOUS_PT_print(LiveLinkPanel, bpy.types.Panel):
    """3D printing in its own panel, in neon green (owner 2026-11-13): it works without a traveller, so a corvette's
    or base's own .blend can be printed too."""
    bl_label = "3D print"
    bl_idname = "HARMONIOUS_PT_ll_print"
    bl_order = 11
    header_icon = ("print", "MOD_SOLIDIFY")

    def draw(self, context):
        layout = self.layout
        sc = context.scene
        target = print_target(sc)
        if target == "NONE":
            note = layout.column(align=True)
            note.scale_y = 0.8
            for line in wrap("Nothing to print yet. Open a corvette or base .blend, or import your traveller.", 40):
                note.label(text=line)
            return
        row = layout.row(align=True)
        row.label(text="", **ic("printship" if target != "TRAVELLER" else "printme", "MOD_SOLIDIFY"))
        label = next((x[1] for x in _PRINT_ITEMS if x[0] == target), target)
        row.operator_menu_enum(HARMONIOUS_OT_print_pick.bl_idname, "target", text=label)
        ship = print_ship(sc)
        col = layout.column(align=True)
        if ship is None:
            size = col.row(align=True)
            size.label(text="", **ic("printsize", "FIXED_SIZE"))
            size.prop(sc, "harmonious_print_size", text="")
            if sc.harmonious_print_size == "CUSTOM":
                col.prop(sc, "harmonious_print_height")
            h = print_height(sc)
            row = col.row(align=True)
            row.prop(sc, "harmonious_print_base", text="Round base")
            sub = row.row(align=True)
            sub.enabled = sc.harmonious_print_base
            sub.prop(sc, "harmonious_print_base_mm", text="Base (mm)" if sc.harmonious_print_base_mm > 0 else "Base: fits (%d mm)" % print_base_mm(sc, h))
        else:
            size = col.row(align=True)
            size.label(text="", **ic("printsize", "FIXED_SIZE"))
            size.prop(sc, "harmonious_print_ship_size", text="")
            if sc.harmonious_print_ship_size == "CUSTOM":
                col.prop(sc, "harmonious_print_ship_mm")
            h = print_size(sc, ship) if sc.harmonious_print_ship_size != "SAME" else 150.0
            stand = col.row(align=True)
            stand.label(text="", **ic("printstand", "OUTLINER_OB_EMPTY"))
            stand.prop(sc, "harmonious_print_stand", expand=True)
        layout.prop(sc, "harmonious_print_detail", text="Detail")
        d = print_detail(sc, h)
        n, mb = print_estimate(d)
        note = layout.column(align=True)
        note.scale_y = 0.8
        if sc.harmonious_print_detail == "AUTO":
            note.label(text="Auto picks %s for %d mm" % (next(x[1] for x in PRINT_DETAIL if x[0] == d), round(h)))
        note.label(text="About %s triangles, %d MB" % ("{:,}".format(round(n, -4)), max(1, round(mb))))
        if d == "ORIGINAL":
            for line in wrap("Not one solid: your slicer or a mesh-repair tool fuses the pieces.", 40):
                note.label(text=line, icon="INFO" if line.startswith("Not") else "NONE")
        prev = next((o for o in bpy.data.objects if o.get(PREVIEW_TAG)), None)
        row = layout.row(align=True)
        row.operator(HARMONIOUS_OT_print_preview.bl_idname, text="Preview again" if prev else "Preview the print", **ic("printeye", "HIDE_OFF"))
        if prev is not None:
            row.operator(HARMONIOUS_OT_print_preview.bl_idname, text="", icon="X").remove = True
            mm = prev.get("harmonious_print_mm")
            if mm:
                info = layout.column(align=True)
                info.scale_y = 0.8
                info.label(text="Preview: %.0f × %.0f × %.0f mm (W × D × H)" % tuple(mm), icon="INFO")
                for line in wrap("The grey model beside it is the print. Look it over in Solid view, close up for detail.", 40):
                    info.label(text=line)
        big = layout.row()
        big.scale_y = 1.3
        big.operator(HARMONIOUS_OT_print.bl_idname, **ic("printsave", "EXPORT"))
        if find_traveller() is not None and not backdrops():
            hint = layout.column(align=True)
            hint.scale_y = 0.8
            for line in wrap("To print a corvette beside your traveller, add it as a backdrop (Import, Backdrops).", 40):
                hint.label(text=line)
        tip = layout.column(align=True)
        tip.scale_y = 0.8
        for line in wrap("One solid STL in millimetres, ready to slice, saved to the Exports folder. Takes up to a minute. For your own prints; the models are Hello Games'.", 40):
            tip.label(text=line)


class HARMONIOUS_PT_support(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Support the creator"
    bl_idname = "HARMONIOUS_PT_ll2_support"
    bl_order = 1
    header_icon = "FUND"
    bl_options = {"DEFAULT_CLOSED"}  # one line until opened (owner, 2026-11-06: open was too in-your-face)

    def draw(self, context):
        layout = self.layout
        text = layout.column(align=True)
        text.scale_y = 0.8
        for line in wrap("LiveLink and Harmonious DryDock are free, made by Pastullio the Harmonious. If they help you, you can support the work or come and say hello:", 40):
            text.label(text=line)
        col = layout.column(align=True)
        for label, url, icon in SUPPORT:
            col.operator("wm.url_open", text=label, icon=icon).url = url
        layout.label(text="More free tools")
        col = layout.column(align=True)
        for label, url, icon in TOOLS:
            col.operator("wm.url_open", text=label, icon=icon).url = url


# ------------------------------------------------------------------ Animate (add-on 1.44.0, owner 2026-12-15: "something like
# a text window, where the user types in... have my character run up to his ship, get in and take off. click. it runs
# whatever it needs to do"). What is typed is read here, with no service and no key: film_read turns the words into
# steps, FilmTraveller and FilmShip act them out frame by frame, film_camera films them and film_world builds a place.
# Everything is worked out first and then written as keyframes: the skeleton's turns on its joints, the way across the
# ground on the traveller's object, a ship's flight on its backdrop's "(move me)" empty. Only travellers and backdrops
# are ever moved: the build this file sends to the save (its parts) is never animated.
FILM = "harmonious_film"            # scene: JSON of what was made and what to put back
FILM_TAG = "harmonious_film_set"    # objects, collections, worlds and actions that Clear takes away

_SHIP_WORDS = r"(?:star\s?ship|space\s?ship|ship|corvette|fighter|hauler|shuttle|explorer|interceptor|cockpit|vessel)s?"
_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "fifteen": 15, "twenty": 20, "thirty": 30, "half": 0.5}
# (what it does, who does it, the words). The earliest match wins, then the first in this list. "any": whoever is meant.
# How someone carries themselves: words said about them, verbs that say it by themselves, then the walk (seconds per two
# steps, share on the ground, reach, heel, knee, hips' drop and bob), lean, arm swing, elbow bend, arms forward, head
# forward, knees bent when standing, feet apart
FILM_STYLES = {
    "cool": (r"james bond|bond|007|(?:a |an )?(?:secret agent|spy|agent|movie star|cool(?: guy)?|badass|gunslinger|cowboy)", r"swagger(?:s|ing)?|saunter(?:s|ing)?", "coolly|smoothly|casually",
             (1.12, 0.60, 0.84, 0.58, 0.055, 0.026, -0.010), -0.03, 0.75, 0.24, 0.0, -0.03, 0.0, 0.10),
    "sneaky": (r"(?:a |an )?(?:thief|burglar|ninja|sneak(?:y|ing)?|cat)", r"sneak(?:s|ing)?|creep(?:s|ing)?|tip-?toe(?:s|ing)?", "sneakily|quietly|stealthily",
               (1.55, 0.66, 0.58, 0.55, 0.15, 0.15, 0.0), 0.36, 0.35, 1.15, 0.45, 0.10, 0.42, 0.10),
    "tired": (r"(?:exhausted|tired|hurt|injured|wounded|old|(?:a )?zombie|sad|drunk)", r"trudge(?:s|ing)?|limp(?:s|ing)?|stagger(?:s|ing)?|shuffle(?:s|ing)?", "tiredly|wearily|sadly",
              (1.50, 0.68, 0.50, 0.50, 0.03, 0.060, -0.018), 0.27, 0.45, 0.10, 0.16, 0.50, 0.14, 0.05),
    "proud": (r"(?:proud|confident|important|a king|the king|a boss|the boss|a soldier|he owns the place|(?:a |the )?captain)", r"strut(?:s|ting)?|march(?:es|ing)?", "confidently|proudly",
              (0.98, 0.58, 0.92, 0.62, 0.10, 0.020, -0.018), -0.08, 1.5, 0.32, 0.0, -0.10, 0.0, 0.12),
    "happy": (r"(?:happy|excited|joyful|a kid|a child|in love)", r"skip(?:s|ping)?|bounce(?:s|ing)?", "happily|excitedly|cheerfully",
              (0.86, 0.56, 0.82, 0.60, 0.15, 0.030, -0.045), 0.0, 1.7, 0.70, 0.0, -0.08, 0.0, 0.06),
}
_FILM_GAITS = "|".join(v[1] for v in FILM_STYLES.values())
_GUN = r"(?:guns?|pistol|weapon|blaster|rifle|multi[- ]?tool|staff)\b"
FILM_FIRST = ("drop", "fire", "aim", "holster")      # looked for before the poses' names ("points his gun" isn't Pointing)
FILM_VERBS = (
    ("drop", "him", r"(?:super\s?hero|hero)(?:'?s)? landing|land(?:s|ing)? like a (?:super\s?)?hero|(?:drop|fall|crash|slam)(?:s|ping|ing|ming)? (?:down|from|out of the sky|in from)"),
    ("fire", "him", r"(?:fire|fires|firing|shoot|shoots|shooting)\b(?! (?:up|off|away|past|by|over|into|(?:the |his |her |its )?(?:engines?|thrusters?))\b)|pulls? the trigger"),
    ("holster", "him", r"holster(?:s|ing)?|(?:lower|lowers|lowering|puts? away|puts? down) (?:his |her |their |my |the )?" + _GUN),
    ("aim", "him", r"(?:aim|aims|aiming)\b|(?:draw|draws|drawing|pull|pulls|pulling|raise|raises|raising|whip|whips|point|points|pointing|take|takes)(?: out| up)? (?:his |her |their |my |the |a )?" + _GUN + r"(?: out| up)?"),
    ("board", "him", r"(?:get|got|gets|getting|climb|climbs|climbing|hop|hops|hopping|jump|jumps|jumping|step|steps|stepping) (?:back )?(?:in(?:to|side)?|aboard|on ?board|on(?:to)?)\b(?! (?:the )?(?:air|place|spot|ground|one))(?! (?:his|her|their|my|the|one) (?:knees?|feet|spot))|board(?:s|ing)?\b(?! the)|board(?:s|ing)? the|enter(?:s|ing)?\b"),
    ("exit", "him", r"(?:get|gets|getting|climb|climbs|climbing|hop|hops|hopping|jump|jumps|jumping|step|steps|stepping|walk|walks|run|runs|come|comes) (?:back )?(?:out|off|down from)\b|exit(?:s|ing)?\b|disembark(?:s|ing)?|leave(?:s)? (?:his|her|their|my|the) " + _SHIP_WORDS),
    ("takeoff", "ship", r"(?:take|takes|taking|took|lift|lifts|lifting|blast|blasts|blasting)[ -]?off|launch(?:es|ing)?"),
    ("flyby", "ship", r"(?:fly|flies|flying|zoom|zooms|swoop|swoops)[ -]?(?:by|past|over(?:head)?)"),
    ("circle", "ship", r"(?:(?:fly|flies|flying) (?:a )?)?circl(?:e|es|ing)|(?:fly|flies|flying) (?:a lap |all the way )?a?round"),
    ("fly", "any", r"(?:fly|flies|flying|zoom|zooms|soar|soars|shoot|shoots|head|heads)(?: straight)?(?: up)?(?: and)? ?(?:away|off|up|into (?:the )?(?:space|sky|air)|to (?:space|the stars))|(?:fly|flies|flying|soar|soars)\b"),
    ("land", "any", r"(?:come|comes|coming) in (?:to land|for a landing)|touch(?:es|ing)? down|land(?:s|ing)?\b"),
    ("hover", "any", r"hover(?:s|ing)?|float(?:s|ing)?"),
    ("run", "him", r"(?:run|runs|running|ran|sprint|sprints|sprinting|jog|jogs|jogging|dash|dashes|race|races|racing|rush|rushes)\b"),
    ("jetpack", "him", r"(?:uses? |fires? (?:up )?|turns? on )?(?:(?:his|her|their|my|the|a) )?jet ?pack(?:s|ing)?(?: (?:up|off|away|forwards?|over))*"),
    ("walk", "him", r"(?:walk|walks|walking|stroll|strolls|strolling|approach|approaches|approaching|stride|strides|(?:go|goes|going)(?! from)|head|heads|heading|move|moves|moving|wander|wanders|" + _FILM_GAITS + r")\b"),
    ("jump", "him", r"(?:jump|jumps|jumping|leap|leaps|leaping|hop|hops|hopping)\b"),
    ("spin", "any", r"(?:spin|spins|spinning|twirl|twirls|rotate|rotates|rotating)\b|turn(?:s|ing)? (?:all the way )?(?:a?round and round|in a circle)"),
    ("face", "him", r"(?:turn|turns|turning|look|looks|looking|face|faces|facing|glance|glances)\b"),
    ("wave", "him", r"wav(?:e|es|ing)\b"),
    ("wait", "any", r"(?:gets?|getting|stands?|standing) (?:back )?up\b|(?:wait|waits|waiting|pause|pauses|stop|stops|rest|rests|stand|stands|standing|idle|idles)\b"),
)
# other words for the ready-made poses (their own names are read too, and the names of saved poses)
FILM_POSES = (
    ("Salute", r"salut(?:e|es|ing)"), ("Sitting cross-legged", r"(?:sit(?:s|ting)? )?cross[- ]?legged|meditat(?:e|es|ing)"),
    ("Sitting on the ground", r"sit(?:s|ting)?(?: down)?(?: on the (?:ground|floor))?"), ("Kneeling", r"kneel(?:s|ing)?(?: down)?|takes? a knee|(?:get|gets|go|goes|drop|drops|fall|falls)(?: down)? (?:on|to|onto) (?:one|his|her|their|my|a) knees?"),
    ("Pointing", r"point(?:s|ing)?"), ("Thinking", r"think(?:s|ing)?|ponder(?:s|ing)?"), ("Thumbs up", r"(?:gives? )?(?:a |the )?thumbs?[- ]up"),
    ("Arms raised", r"cheer(?:s|ing)?|celebrat(?:e|es|ing)|(?:raises?|throws?) (?:his|her|their|my|both)? ?(?:arms|hands)(?: up)?|(?:arms|hands) (?:up|raised)"),
    ("Arms crossed", r"(?:(?:cross|crosses|fold|folds) (?:his|her|their|my) )?arms(?: crossed| folded)?"),
    ("Fists on hips", r"fists? on (?:his |her |their |my |the )?hips?"), ("Hands on hips", r"hands? on (?:his |her |their |my |the )?hips?"),
    ("Ground strike", r"(?:ground|floor)[- ]?(?:strike|pound|punch)|(?:strike|strikes|punch|punches|pound|pounds|hit|hits) the (?:ground|floor)"),
    ("Ready crouch", r"crouch(?:es|ing)?(?: down)?|duck(?:s|ing)?(?: down)?"), ("Hero", r"hero(?:ic)?(?: pose)?|fist (?:up|to the sky)"),
    ("Running", r"running pose"), ("Waving", r"waving pose"), ("Flying", r"flying pose"), ("Standing", r"standing pose"),
)
FILM_MOVING = ("Running", "Waving", "Flying", "Standing")    # their names alone mean doing it, not the still pose
FILM_PLACES = {   # words, low ground, high ground, horizon, top of the sky, sun, sun strength, hill height, rocks, planet
    "DESERT": ("Desert", r"desert|dune|sand", (0.50, 0.24, 0.10), (0.72, 0.42, 0.20), (0.95, 0.62, 0.38), (0.22, 0.36, 0.62), (1.0, 0.86, 0.68), 4.0, 1.0, (0.35, 0.16, 0.09), (0.62, 0.40, 0.34)),
    "FROZEN": ("Frozen", r"frozen|snow|ice|icy|arctic|winter", (0.62, 0.74, 0.86), (0.90, 0.95, 1.0), (0.78, 0.88, 0.97), (0.16, 0.34, 0.66), (0.92, 0.96, 1.0), 3.2, 1.3, (0.30, 0.40, 0.50), (0.55, 0.66, 0.80)),
    "LUSH": ("Lush", r"lush|grass|green|jungle|paradise|meadow", (0.07, 0.20, 0.06), (0.22, 0.36, 0.10), (0.66, 0.84, 0.88), (0.10, 0.32, 0.64), (1.0, 0.95, 0.85), 3.8, 0.9, (0.20, 0.19, 0.17), (0.50, 0.62, 0.74)),
    "TOXIC": ("Toxic", r"toxic|poison|acid|swamp", (0.10, 0.15, 0.05), (0.34, 0.40, 0.09), (0.56, 0.66, 0.24), (0.12, 0.24, 0.14), (0.92, 1.0, 0.62), 3.0, 1.0, (0.14, 0.12, 0.16), (0.48, 0.36, 0.50)),
    "MOON": ("Moon", r"moon|lunar|airless|dead planet|space|stars", (0.14, 0.14, 0.15), (0.34, 0.34, 0.36), (0.004, 0.005, 0.010), (0.001, 0.001, 0.003), (1.0, 0.98, 0.95), 4.5, 0.8, (0.20, 0.20, 0.21), (0.20, 0.42, 0.62)),
}
# The game's own moves (owner 2026-12-17: "can you not pull the games animations and use those?"): DryDock reads them from
# the player's own install (/api/live/anims). key: (said in the panel, the words, files under the traveller's anims:
# a way in or "", the move; how it goes on: "once", "loop", "low" loops on the ground, "down" stays down; the ready-made
# pose to use without DryDock or "")
FILM_MOVES = {
    "dance": ("dances", r"danc(?:e|es|ing)", "emotes/0h_emote_dance01_into", "emotes/0h_emote_dance01_loop", "loop", ""),
    "groove": ("grooves", r"(?:groov(?:e|es|ing)|boogies?|jigs?|shuffle dance)", "emotes/0h_emote_dance02_into", "emotes/0h_emote_dance02_loop", "loop", ""),
    "laugh": ("laughs", r"laugh(?:s|ing)?|chuckl(?:e|es|ing)|giggl(?:e|es|ing)", "", "emotes/0h_emote_laugh", "once", ""),
    "cheer": ("jumps for joy", r"jump(?:s|ing)? for joy|is overjoyed", "", "emotes/0h_emote_joy_thanks", "once", "ready:Arms raised"),
    "amazed": ("has his mind blown", r"(?:has |gets )?(?:his |her |their |my )?mind (?:is )?blown|(?:is |looks )?(?:amazed|astonished|stunned)", "", "emotes/0h_emote_mind_blown", "once", ""),
    "wonder": ("looks round in wonder", r"looks? (?:a?round|about)(?: in (?:wonder|awe))?|(?:is |stands )?in awe|marvels?", "", "emotes/0h_emote_wonder", "once", ""),
    "distance": ("looks into the distance", r"looks? (?:out |off )?(?:in ?to|at|to|over) the (?:distance|horizon)|(?:scans?|searches|watches) the (?:horizon|distance|sky)|shields? (?:his|her|their|my) eyes", "emotes/0h_emote_look_distance_into", "emotes/0h_emote_look_distance_loop", "loop", ""),
    "refuse": ("wags a finger", r"wag(?:s|ging)? (?:his |her |their |my |a )?finger|says? no|refus(?:e|es|ing)|shakes? (?:his|her|their|my) finger", "", "emotes/0h_emote_neg_fingerwag", "once", ""),
    "beckon": ("calls someone over", r"beckon(?:s|ing)?|calls? (?:\w+ )?over|waves? (?:\w+ )?over", "", "emotes/0h_emote_overhere", "once", ""),
    "help": ("asks for help", r"(?:asks?|begs?|calls?|pleads?) for help|pleads?", "", "emotes/0h_emote_help", "once", ""),
    "honk": ("honks a horn", r"honk(?:s|ing)?(?: (?:a|his|her|their|the) horn)?", "", "emotes/0h_emote_honk_horn", "once", ""),
    "despair": ("falls to their knees", r"(?:falls?|drops?|sinks?|collapses?) (?:down )?(?:to|on|onto) (?:his|her|their|my|both) knees|despairs?", "emotes/0h_emote_fall_knees_into", "emotes/0h_emote_fall_knees_loop", "low", "ready:Kneeling"),
    "faint": ("falls over backwards", r"faints?|collaps(?:e|es|ing)|pass(?:es)? out|fall(?:s|ing)? (?:over|backwards?)(?: backwards?)?|drops? dead|plays? dead|dies|die", "", "death/0h_death_fall_back", "down", ""),
    "talk": ("talks", r"talk(?:s|ing)?|speak(?:s|ing)?|chat(?:s|ting)?|explain(?:s|ing)?|says? something", "", "interaction/general/0h_inter_chatter_03", "loop", ""),
    "proud": ("strikes a heroic pose", r"(?:strikes?|takes?|does|holds?) an? heroic pose|(?:stands?|poses?) (?:heroically|tall)|puffs? (?:out )?(?:his|her|their|my) chest(?: out)?", "emotes/0h_emote_heroic_into", "emotes/0h_emote_heroic_loop", "loop", "ready:Fists on hips"),
    "thumbs": ("gives a thumbs up", "", "", "emotes/0h_emote_pos_thumbsup", "once", "ready:Thumbs up"),
    "point": ("points", "", "", "emotes/0h_emote_point", "once", "ready:Pointing"),
    "fold": ("folds their arms", "", "emotes/0h_emote_foldarms_into", "emotes/0h_emote_foldarms", "loop", "ready:Arms crossed"),
    "hips": ("puts their hands on their hips", "", "emotes/0h_emote_handships_into", "emotes/0h_emote_handships_loop", "loop", "ready:Hands on hips"),
    "sit": ("sits down", "", "emotes/0h_emote_sit_into", "emotes/0h_emote_sit", "low", "ready:Sitting on the ground"),
}
FILM_POSE_MOVES = {v[5]: k for k, v in FILM_MOVES.items() if not v[1]}      # words for these poses play the game's move
FILM_CLIPS = {   # what the rest of Animate uses
    "idle": "idles/0h_idle_breathe_01", "walk": "locomotion/0h_loco/0h_walk_fwd_02", "run": "locomotion/0h_loco/0h_run_fwd", "jog": "locomotion/0h_loco/0h_jog_fwd",
    "wave": "emotes/0h_emote_greet_wave", "turn a": "turn_on_spot/0h_turn_on_spot_left", "turn b": "turn_on_spot/0h_turn_on_spot_right",
    "turn a far": "turn_on_spot/0h_turn_on_spot_left_120", "turn b far": "turn_on_spot/0h_turn_on_spot_right_120",
    "air": "airbourne/transitions/0h_any_to_airbourne", "fall": "falling/0h_fall_control", "land": "airbourne/transitions/0h_land_to_idle_soft",
    "thrust": "jetpack/0h_jpack_ignition_fwd", "jet": "jetpack/0h_jpack_fwd",
}
FILM_REAL = (None, "cool", "proud")       # styles that use the game's own walk; a thief's creep or a limp is still made up
FILM_EXAMPLES = (
    "He walks in, stops, looks around, then dances for 6 seconds",
    "My character runs up to his ship, gets in and takes off",
    "The ship lands, he gets out, walks to the camera and waves",
    "He drops from the sky in a superhero landing, then stands with fists on hips",
    "On a frozen planet he walks to the ship, turns to the camera, salutes, gets in and the ship flies away",
    "The ship flies past while he waves",
    "He walks in from the left, stops, turns to the camera and fires, like James Bond",
    "Hovering to Ground strike in 1 second",
)


def _film_number(text, unit):
    import re
    m = re.search(r"(\d+(?:\.\d+)?|\b(?:" + "|".join(_NUM) + r")\b)(?: ?-)? ?(?:more )?(?:" + unit + r")\b", text)
    if not m:
        return None
    w = m.group(1)
    return float(_NUM[w]) if w in _NUM else float(w)


def film_read(text, saved=(), ships=()):
    """What the typed words ask for: {"steps": [...], "place": a FILM_PLACES key or None, "unread": [words not understood]}.
    A step is {"do", "who": "him" or "ship", "say": its words, and "to", "pose", "secs", "metres", "fast", "slow", "with"}
    ("with": at the same time as the step before)."""
    import re
    src = " " + re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip() + " "
    place = None
    for key, spec in FILM_PLACES.items():
        m = re.search(r"\b(?:on|in|across|over|through)\b(?: (?:a|an|the|some))? ?(?:[a-z]+ ){0,2}?(?:" + spec[1] + r")s?\b(?: (?:planet|world|moon|wasteland|plain|field)s?)?", src)
        # "into space" is where a ship flies, not where the film is
        if m and not re.search(r"(?:fl(?:y|ies|ying)|shoots?|heads?|off|up|away) (?:up |off |away )?(?:in|into|to|through)$", src[:m.start() + 2].rstrip()):
            place = key
            src = src[:m.start()] + " , " + " " * max(0, m.end() - m.start() - 3) + src[m.end():]
            break
    # "as if he is James Bond", "like a thief", "confidently": how, not what (looked for before "as" is taken for "while")
    styles, strange = [], []
    for key, v in FILM_STYLES.items():
        for m in re.finditer(r"(?:\b(?:just )?(?:as if|as though|like|in the style of|pretending to be|acting like)(?: (?:he|she|they|it)(?:'s|'re)?)?(?: (?:is|are|was|were))? )(?:" + v[0] + r")\b|\b(?:" + v[2] + r")\b", src):
            styles.append((m.start(), key, " like " in " " + m.group(0) + " " or " " in m.group(0).strip()))
            src = src[:m.start()] + " " * (m.end() - m.start()) + src[m.end():]
    for m in re.finditer(r"\b(?:as if|as though|(?<!would )like)\b (?!(?:a |an |the )?(?:super ?)?hero)[^,.;:!?]*?(?= (?:and|then|while|before)\b|[,.;:!?]|\s*$)", src):
        strange.append(m.group(0).strip())
        src = src[:m.start()] + " " * (m.end() - m.start()) + src[m.end():]
    styles.sort()
    sep = re.compile(r"[,.;:!?\n]|\b(?:and then|then|and|after that|afterwards|before|finally|next|while|whilst|meanwhile|at the same time|as)\b")
    found = []
    posed = [("ready:" + p, r) for p, r in FILM_POSES]
    names = [("ready:" + p[0], re.escape(p[0].lower())) for p in POSES if p[0] not in FILM_MOVING] + [("saved:" + n, re.escape(n.lower())) for n in saved]
    names.sort(key=lambda x: -len(x[1]))
    i = 1
    while i < len(src):
        best = None
        options = [("move", "him", v[1], k) for k, v in FILM_MOVES.items() if v[1]] + [(d, w, r, None) for d, w, r in FILM_VERBS if d in FILM_FIRST] + [("pose", "him", r, k) for k, r in names] \
            + [("pose", "him", r, k) for k, r in posed] + [(d, w, r, None) for d, w, r in FILM_VERBS if d not in FILM_FIRST]
        for rank, (do, who, rx, key) in enumerate(options):
            m = re.compile(r"\b(?:" + rx + r")(?![a-z])").search(src, i)
            if m and (best is None or (m.start(), rank) < best[0]):
                best = ((m.start(), rank), m, do, who, key)
        if best is None:
            break
        _, m, do, who, key = best
        found.append({"a": m.start(), "b": m.end(), "do": do, "who": who, "pose": key if do != "move" else None, "move": key if do == "move" else None})
        i = max(m.end(), i + 1)
    # "runs up to his ship and stops" etc.: each find owns the words from the last separator before it to the next one's
    cuts = [(s.start(), s.end(), s.group(0).strip()) for s in sep.finditer(src)]
    for k, f in enumerate(found):
        prev = found[k - 1]["b"] if k else 0
        before = [c for c in cuts if prev <= c[0] and c[1] <= f["a"]]
        f["s"] = before[-1][1] if before else f["a"] if k else 0      # run-on words belong to what came before them
        f["join"] = [c[2] for c in before]
    for k, f in enumerate(found):
        f["e"] = found[k + 1]["s"] if k + 1 < len(found) else len(src)
    steps, aboard, last = [], False, None
    merged = []
    for k, f in enumerate(found):
        if merged and not f["join"] and f["do"] == "drop" and merged[-1]["do"] == "drop":    # "drops from the sky in a superhero landing"
            merged[-1]["e"] = f["e"]
        elif merged and not f["join"] and f["pose"] and merged[-1]["do"] == "wait" and re.search(r"\b(?:with|in)\b|^\W*$", src[merged[-1]["b"]:f["a"]]):   # "stands with arms crossed"
            merged[-1].update(do="pose", pose=f["pose"], who="him", a=f["a"], b=f["b"], e=f["e"])
        else:
            merged.append(f)
    for k, f in enumerate(merged):
        seg = src[f["s"]:f["e"]]
        head, tail = src[f["s"]:f["a"]], src[f["b"]:f["e"]]
        # one clause only for what it goes to: "runs to the ship, the camera…"
        near = sep.split(tail)[0]
        st = {"do": f["do"], "say": re.sub(r"\s+", " ", sep.split(seg.strip(" ,.;"))[0] if f["do"] != "pose" else seg).strip(" ,.;:!?")}
        if f["pose"]:
            st["pose"] = f["pose"]
        if f["move"]:
            st["move"] = f["move"]
        ship_first = re.search(r"\b" + _SHIP_WORDS + r"\b", head)
        if f["pose"] == "ready:Hovering" and (ship_first or aboard):
            f["do"], f["who"], st["do"] = "hover", "ship", "hover"
            del st["pose"]
        him_first = re.search(r"\b(?:he|she|they|him|her|character|traveller|traveler|i|me|pastullio|guy|man|woman|hero)\b", head)
        who = f["who"]
        if who == "any":
            who = "ship" if ship_first or (aboard and not him_first) or aboard or (last == "ship" and not him_first) else "him"
            if f["do"] in ("land", "fly") and not him_first and not (last == "him" and steps and steps[-1]["do"] in ("fly", "hover", "jump", "drop")):
                who = "ship"
            if f["do"] == "wait" and not ship_first:
                who = "ship" if aboard else "him"
        if f["do"] == "land" and who == "him":
            st["do"] = "drop"
        if f["do"] == "board":
            aboard = True
        elif f["do"] == "exit":
            aboard = False
        elif f["do"] in ("run", "walk", "face", "jump") and re.search(r"\b(?:away|off)\b", near):
            st["to"] = "away"
        if f["do"] in ("run", "walk", "face", "jump", "fire", "aim") and "to" not in st:
            if re.search(r"\b(?:camera|viewer|audience|us|me|screen)\b", near):
                st["to"] = "camera"
            elif re.search(r"\b" + _SHIP_WORDS + r"\b", near) or (re.search(r"\bit\b", near) and re.search(r"\b" + _SHIP_WORDS + r"\b", src[:f["a"]])):
                st["to"] = "ship"
            elif f["do"] == "face" and re.search(r"\b(?:around|back)\b", near):
                st["to"] = "back"
            elif f["do"] == "face" and re.search(r"\b(left|right|up)\b", near):
                st["to"] = re.search(r"\b(left|right|up)\b", near).group(1)
        st["who"] = who
        if f["do"] == "run" and re.match(r"sprint|dash|rac|rush", src[f["a"]:f["b"]]):
            st["sprint"] = 1
        if f["do"] in ("run", "walk"):
            if re.search(r"\b(?:start|starts|starting|begin|begins)\b", seg):
                st["rest"] = 1         # from standing; else the film opens on them already moving
            m = re.search(r"from (?:the |his |her |my )?(left|right)\b|(left|right) to (?:the )?(?:left|right)\b", seg)
            if m:
                st["cross"] = m.group(1) or m.group(2)
        if f["do"] == "wait" and re.search(r"\b(?:stops?|pauses?)\b", src[f["a"]:f["b"]]):
            st["brief"] = 1
        if f["do"] == "wait" and re.search(r"\bup\b", src[f["a"]:f["b"]]):
            st["up"] = 1
        if f["do"] == "fire":
            n = _film_number(seg, r"times?|shots?|rounds?")
            st["shots"] = int(max(1, min(12, 2 if "twice" in seg else n or 1)))
        for k2, v in FILM_STYLES.items():
            if f["do"] == "walk" and re.fullmatch(v[1], src[f["a"]:f["b"]].strip()):
                st["style"] = k2
        # a style belongs to its own words and what follows; "as if he is…" alone is about the whole film
        for at_, k2, whole in reversed(styles):
            if "style" not in st and (at_ < f["e"] or (whole and len(styles) == 1)):
                st["style"] = k2
        secs = _film_number(seg, r"seconds?|secs?|s")
        if secs:
            st["secs"] = max(0.1, min(secs, 120.0))
        metres = _film_number(near, r"met(?:er|re)s?|m|steps?|paces?")
        if metres:
            st["metres"] = max(0.5, min(metres, 200.0))
        if re.search(r"\b(?:slow|slowly|gently|calmly|leisurely)\b", seg):
            st["slow"] = 1
        if re.search(r"\b(?:fast|quick|quickly|hurriedly|rapidly|in a (?:hurry|rush)|urgently|hurry|hurries)\b", seg):
            st["fast"] = 1
        if steps and any(j in ("while", "whilst", "meanwhile", "at the same time", "as") for j in f["join"]):
            st["with"] = 1
        # "Hovering to Ground strike in 1 second": the time is the change's, not the hold's
        if f["do"] == "pose" and steps and steps[-1]["do"] == "pose" and re.search(r"\b(?:to|into)(?: an?| the)?\s*$", src[:f["a"]]):
            st["change"] = st.pop("secs", None) or 0.6
        for n, s in enumerate(ships):
            if s and len(s) > 2 and re.search(r"\b" + re.escape(s.lower()) + r"\b", seg):
                st["ship"] = s
        steps.append(st)
        last = who
    # words nothing was found for
    unread = strange
    a = 0
    for s, e, _w in cuts + [(len(src), len(src), "")]:
        part = src[a:s]
        has = any(f["a"] < s and f["b"] > a for f in found)
        words = [w for w in re.findall(r"[a-z']+", part) if w not in _FILM_SMALL]
        if words and not has:
            unread.append(part.strip())
        a = e
    return {"steps": steps, "place": place, "unread": unread}


_FILM_SMALL = set("""a an the his her their my its it he she they him them i me to of in on at with by for from up down is are was be
 have has had make makes let lets please scene animation character traveller traveler ship starship spaceship corvette camera second seconds sec
 secs slowly quickly fast slow there here so just now very again his own into out around a little bit some this that who and then start starts
 begin begins want would like film video show shows also""".split())


def film_say(step):
    """A step in plain words, for the panel."""
    who = "Ship" if step["who"] == "ship" else "Traveller"
    to = {"ship": "the ship", "camera": "the camera", "away": "away", "left": "to the left", "right": "to the right", "back": "round", "up": "up"}.get(step.get("to"), "")
    do = step["do"]
    if do in ("run", "walk"):
        what = {"run": "runs", "walk": "walks"}[do] + ((" " + to if to == "away" else " to " + to) if to else " ahead")
    elif do == "face":
        what = "turns " + (to if step.get("to") in ("left", "right", "back", "away") else "to " + (to or "the camera"))
    elif do == "pose":
        what = step["pose"].partition(":")[2]
    elif do == "move":
        what = FILM_MOVES[step["move"]][0]
    else:
        what = {"board": "gets in the ship", "exit": "gets out", "takeoff": "takes off", "flyby": "flies past", "circle": "flies a circle", "fly": "flies away",
                "land": "lands", "hover": "hovers", "jump": "jumps", "spin": "spins round", "wave": "waves", "wait": "waits", "drop": "superhero landing",
                "aim": "raises their multi-tool", "holster": "lowers their multi-tool", "jetpack": "jetpacks ahead", "fire": "fires" + (" %d times" % step.get("shots", 1) if step.get("shots", 1) > 1 else "")}[do]
    if do in ("fire", "aim") and to:
        what += " at " + to
    if step.get("style") and do in ("walk", "wait", "face", "fire", "aim"):
        what += " (%s)" % step["style"]
    return "%s: %s" % (who, what)


def _ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def _film_blend(a, b, t):
    """Between two bodies ({bone: turn}, ROOT's place)."""
    import mathutils
    if t <= 0:
        return a
    if t >= 1:
        return b
    none, still = mathutils.Quaternion(), mathutils.Vector((0, 0, 0))
    q = {}
    for n in a[0].keys() | b[0].keys():
        if n[-1] == "@":           # a joint's own shift ("head_Top@"), in the game's moves
            q[n] = a[0].get(n, still).lerp(b[0].get(n, still), t)
        elif n == "~":             # how much of it is the game's own move
            q[n] = a[0].get(n, 0.0) * (1 - t) + b[0].get(n, 0.0) * t
        else:
            q[n] = a[0].get(n, none).slerp(b[0].get(n, none), t)
    return q, a[1].lerp(b[1], t)


_GAME_CLIPS = {}       # the game's moves fetched so far, as DryDock sends them


def game_clips(names):
    """The game's own moves by file name, from DryDock (which reads them in the player's install). Returns what there is
    and why something is missing ("" when nothing is)."""
    need = [n for n in dict.fromkeys(names) if n not in _GAME_CLIPS]
    why = ""
    if need:
        addr = editor_address()
        if addr is None:
            why = "DryDock isn't open, so these are made-up moves. Open it and press Animate again for the game's own"
        else:
            url, token = addr
            try:
                req = urllib.request.Request(url.replace("/api/live/build", "/api/live/anims") + "?" + urllib.parse.urlencode({"names": ",".join(need)}), headers={"X-Live-Token": token})
                with urllib.request.urlopen(req, timeout=90) as res:
                    got = json.loads(res.read().decode("utf-8"))
                _GAME_CLIPS.update(got.get("clips") or {})
                if any(n not in _GAME_CLIPS for n in need):
                    why = "Some of the game's moves couldn't be read: made-up ones take their place"
            except urllib.error.HTTPError as error:
                why = "This DryDock can't send the game's own moves yet: made-up ones take their place" if error.code in (403, 404) and "game" not in error.read().decode("utf-8", "replace").lower() \
                    else "DryDock couldn't find the game's files: made-up moves take their place"
            except (urllib.error.URLError, OSError, ValueError) as error:
                why = "Couldn't get the game's moves from DryDock (%s): made-up ones take their place" % error
    return {n: _GAME_CLIPS[n] for n in names if n in _GAME_CLIPS}, why


class GameClip:
    """One of the game's own moves on this traveller: the same skeleton, so each joint's place and turn against its
    parent is the model's own. body(t) is how he stands t seconds in, as the rest of Animate has bodies."""

    def __init__(self, arm, data, rest, grip=None):
        import mathutils
        Q, V, M = mathutils.Quaternion, mathutils.Vector, mathutils.Matrix
        self.n, self.fps = data["frames"], float(data["fps"])
        self.length = (self.n - 1) / self.fps
        self.frames = {}
        self.fixed, self.moving, self.heading = {}, {}, [0.0]
        js = data["joints"]
        turn = lambda v: Q((v[3], v[0], v[1], v[2]))
        base = js.get("Trajectory")
        if base is not None:
            self.heading = []
            for v in base["r"]:          # counted on, not back to the start after half a turn
                a, b = 2 * math.atan2(v[1], v[3]), self.heading[-1] if self.heading else 0.0
                self.heading.append(b + (a - b + math.pi) % (2 * math.pi) - math.pi)
        for name, j in js.items():
            if name not in rest or name in ("Trajectory",):
                continue
            back = rest[name].inverted()
            bq = back.to_quaternion()
            qs = [bq @ turn(v) for v in j["r"]]
            ts = [V(v) for v in j["t"]]
            if name == "ROOT":
                # the ground's track goes in with the body's: in the turning moves the body turns and the track turns
                # back as far, so together he faces ahead while his heading (turned) goes round
                g = [M.Translation(v) @ turn(r).to_matrix().to_4x4() for v, r in self._pairs(V, base)] if base is not None else [M.Identity(4)]
                own = [M.Translation(t) @ turn(r).to_matrix().to_4x4() for t, r in self._pairs(V, j)]
                whole = [back @ g[i % len(g)] @ own[i % len(own)] for i in range(max(len(g), len(own)))]
                self.root = [m.to_translation() for m in whole]
                qs = [m.to_quaternion() for m in whole]
            else:
                ls = [back @ t for t in ts]
                if max(l.length for l in ls) > 0.02:      # the head slides forward as he leans; the rest only turn
                    self._keep(name + "@", ls)
            if any(abs(q.w) < 0.99999 for q in qs):
                self._keep(name, qs)
                if "_hand_03_" in name:      # the second finger, which Import my traveller gave its own joints
                    other = name.replace("_hand_03_", "_hand_03b_")
                    if other in rest:
                        self._keep(other, qs)
        self.grip = grip or {}

    @staticmethod
    def _pairs(V, j):
        n = max(len(j["t"]), len(j["r"]))
        return [(V(j["t"][i % len(j["t"])]), j["r"][i % len(j["r"])]) for i in range(n)]

    def _keep(self, name, values):
        if len(values) == 1:
            self.fixed[name] = values[0]
        else:
            self.moving[name] = values

    def frame(self, i):
        i = max(0, min(self.n - 1, i))
        if i not in self.frames:
            q = dict(self.fixed)
            q.update({n: v[min(i, len(v) - 1)] for n, v in self.moving.items()})
            q.update(self.grip)
            q["~"] = 1.0
            self.frames[i] = (q, self.root[min(i, len(self.root) - 1)])
        return self.frames[i]

    def body(self, t, loop=False):
        x = t * self.fps
        x = x % (self.n - 1) if loop and self.n > 1 else max(0.0, min(self.n - 1.0, x))
        i = int(x)
        return self.frame(i) if x - i < 1e-4 else _film_blend(self.frame(i), self.frame(i + 1), x - i)

    def turned(self, t):
        """How far round he has turned by then, in radians."""
        x = max(0.0, min(self.n - 1.0, t * self.fps))
        i = int(x)
        a, b = self.heading[min(i, len(self.heading) - 1)], self.heading[min(i + 1, len(self.heading) - 1)]
        return -(a + (b - a) * (x - i))


class FilmTraveller:
    """The traveller's part: a body (turns and ROOT's place), a spot, a heading and whether they show, per frame."""

    def __init__(self, context, arm, fps, bodies=None, clips=None):
        self.context, self.arm, self.fps = context, arm, fps
        self.clips, self.playing = clips or {}, (None, None, 0.0)
        self.home = arm.matrix_world.copy()
        self.floor = self.home.translation.z
        self.fwd, self.left, self.up = body_frame(arm)
        self.pos = self.home.translation.copy()
        self.yaw = 0.0
        self.show = True
        self.frames = []
        self.cache = bodies if bodies is not None else {}
        b, W = arm.data.bones, self.home
        at = lambda n: W @ b[n].head_local
        self.thigh = (at("l_leg_Knee") - at("l_leg_Hip")).length
        self.shin = (at("l_leg_Ankle") - at("l_leg_Knee")).length
        self.hip = at("l_leg_Hip").z - self.floor
        foot = at("l_leg_Ball") - at("l_leg_Ankle")
        self.foot = (foot.dot(self.fwd), foot.z)
        self.ball = at("l_leg_Ball").z - self.floor
        self.size = (self.thigh + self.shin) / 0.86     # against a person's legs
        self.half = (at("l_leg_Hip") - at("r_leg_Hip")).length / 2
        # the hips' height with the legs nearly straight: some stand at rest with bent knees, and walked that way too
        self.reach = min(self.hip + 0.08 * self.size, at("l_leg_Ankle").z - self.floor + (self.thigh + self.shin) * 0.988)
        # which way round up and forward turns the l_ side forward and up (the skeleton's l_ is at its own right)
        self.ahead = 1.0 if self.up.cross(self.left).dot(self.fwd) > 0 else -1.0
        self.tip = 1.0 if self.fwd.cross(self.left).dot(self.up) > 0 else -1.0
        self.look, self.chest, self.bow = 0.0, 0.0, 0.0     # turned towards something, ahead of the rest; leaning into a move
        self.crisp, self.sway = set(), (None, 0)
        self.axes = {}
        self.tall = max(1.0, (at("head_Top").z - self.floor) if "head_Top" in b else 1.8)
        self.style, self.shots, self.sprint = None, [], False
        self.body = self.stand()

    # ---- the game's own moves
    def clip(self, role):
        """One of the game's moves (a FILM_CLIPS name or a file), or None when there's only the made-up way."""
        name = FILM_CLIPS.get(role, role)
        if name not in self.clips:
            return None
        key = "clip " + name
        if key not in self.cache:
            b = self.arm.data.bones
            if "rest" not in self.cache:
                self.cache["rest"] = {x.name: (x.parent.matrix_local.inverted() @ x.matrix_local if x.parent else x.matrix_local.copy()) for x in b}
                self.cache["grip"] = {n: q for n, q in self.ready("ready:Arms crossed")[0].items() if n.startswith("r_hand_")} if held_tools(self.arm) else {}
            self.cache[key] = GameClip(self.arm, self.clips[name], self.cache["rest"], self.cache["grip"])
        return self.cache[key]

    @property
    def real(self):
        return self.style in FILM_REAL and "idle" in FILM_CLIPS and FILM_CLIPS["idle"] in self.clips

    def feet(self, body):
        """Where the ball and the toes of each foot are in a body, from the spot he stands on."""
        import mathutils
        rest, M0, (q, root) = self.cache["rest"], self.home.to_3x3(), body
        joint = lambda n: rest[n] @ q[n].to_matrix().to_4x4() if n in q else rest[n]
        hips = (joint("Trajectory") if "Trajectory" in rest else mathutils.Matrix.Identity(4)) @ rest["ROOT"] @ mathutils.Matrix.Translation(root)
        if "ROOT" in q:
            hips = hips @ q["ROOT"].to_matrix().to_4x4()
        out = {}
        for side in "lr":
            M = hips
            for n in ("Hip", "Knee", "Ankle", "Ball"):
                M = M @ joint(side + "_leg_" + n)
            toe = M @ rest[side + "_leg_Toe"] if side + "_leg_Toe" in rest else M
            out[side] = (M0 @ M.to_translation(), M0 @ toe.to_translation())
        return out

    def ground_speed(self, clip):
        """How fast the ground goes by under a walk or a run made on the spot, from the feet while they are on it."""
        if not hasattr(clip, "speed"):
            feet = {side: [] for side in "lr"}
            for i in range(clip.n):
                for side, (ball, _toe) in self.feet(clip.frame(i)).items():
                    feet[side].append((ball.dot(self.fwd), ball.z))
            low = min(z for path in feet.values() for _x, z in path)
            v = sorted((a[0] - b[0]) * clip.fps for path in feet.values() for a, b in zip(path, path[1:]) if a[1] < low + 0.012 and b[1] < low + 0.012)
            clip.speed = max(0.5, v[len(v) // 2]) if v else 2.0
        return clip.speed

    def play(self, move, secs=None, into=None):
        """Does one of FILM_MOVES (or a wave) as the game does it. Ends in `into` or standing when it's over by itself."""
        way, name, kind = ("", FILM_CLIPS["wave"], "once") if move == "wave" else FILM_MOVES[move][2:5]
        main = self.clip(name)
        start, fade = self.body, self.n(0.28)
        i = 0

        def show(body):
            nonlocal i
            i += 1
            self.emit(_film_blend(start, body, _ease(i / fade)) if i < fade else body)
        lead = self.clip(way) if way else None
        if lead is not None:
            for f in range(self.n(lead.length)):
                show(lead.body((f + 1) / self.fps))
        if kind in ("loop", "low"):
            t = 0.0
            for f in range(self.n(secs or (main.length * 2 if move in ("dance", "groove") else 2.4))):
                t = (f + 1) / self.fps
                show(main.body(t, True))
            self.playing = (self.body, main, t)
            return
        times = max(1, int(round(secs / main.length))) if secs else 1
        count = self.n(main.length * times)
        end, out = into or self.stand(), self.n(0.35)
        for f in range(count):
            body = main.body((f + 1) / self.fps, f < count - 1 and times > 1)
            if kind == "once" and count - f <= out:        # the end of it grows into what comes next
                body = _film_blend(body, end, _ease((out - (count - f) + 1) / out))
            show(body)
        if kind == "once":
            self.body = end

    def up_again(self):
        """Off the ground, after sitting or falling."""
        self.through(self.crouched(0.9, 0.25), self.stand(), 1.15)

    def stand(self, other=False):
        """How they stand: the weight on one leg, the other knee loose, the arms hanging clear of the body and no two sides
        alike (owner 2026-12-15: "stiff", "his arms shouldn't be squeezed at his side"). other: the weight shifted over to
        the other leg, the feet where they were."""
        if self.real:
            return self.clip("idle").frame(0)
        style = self.style
        lean, elbow, arm, head, crouch, wide = (0.02, 0.34, 0.06, 0.0, 0.0, 0.05)
        if style:
            _w, _v, _a, _walk, lean, _swing, elbow, arm, head, crouch, wide = FILM_STYLES[style]
        k, w = self.size, (0.55 if other else -1.0)        # -1: all on the r_ leg
        hip = self.reach - 0.012 * k - 0.34 * k * crouch
        shift, roll = 0.034 * k * w, 0.055 * w * self.tip * (0.6 if crouch else 1.0)
        yaw = 0.07 * self.ahead
        aims = self.legs({"l": (self.foot[0] + 0.07 * k, self.ball, 0.12 * crouch, 0.11 * k + wide * 0.5 * k, 0.30),
                          "r": (self.foot[0] - 0.04 * k, self.ball, 0.12 * crouch, 0.09 * k + wide * 0.5 * k, 0.16)}, hip, shift, yaw, roll)
        self.arms(aims, {"l": (arm + 0.10, 0.46, elbow * 1.45, 0.08), "r": (arm - 0.08, 0.40, elbow * 0.80, 0.17)})
        aims.update(self.carried(lean, head))
        for bone, y in (("spine_01", -0.030), ("spine_02", 0.012), ("spine_Top", 0.050), ("neck_01_01", 0.0), ("neck_01_02", -0.03)):
            f, _o, u = aims[bone]
            aims[bone] = (f, y * w, u)       # the shoulders tip the other way from the hips
        return self.aimed("stand %s %d" % (style or "", other), aims, hip - self.hip, pelvis=(yaw, roll), shift=shift, twist=(-yaw * 0.8, yaw * 0.5))

    def legs(self, feet, hip, shift=0.0, yaw=0.0, roll=0.0):
        """Directions for both legs. feet: {side: (ball's place ahead of the hips' middle, its height, heel lift, how far
        out it stands, toes turned out)}; the hips at a height, moved towards the l_ side, turned and tipped."""
        import mathutils
        R = mathutils.Matrix.Rotation(roll, 3, self.fwd) @ mathutils.Matrix.Rotation(yaw, 3, self.up)
        aims = {}
        for side, (x, z, pitch, out, toes) in feet.items():
            way = self.left if side == "l" else -self.left
            o = R @ (way * self.half)
            high = hip + o.dot(self.up)
            th, sh, ft = self.leg(x - o.dot(self.fwd), z, pitch, high)
            slope = (out - o.dot(way) - (shift if side == "l" else -shift)) / max(0.2, high - z)
            aims[side + "_leg_Hip"] = (th[0], slope * -th[1] + 0.02, th[1])
            aims[side + "_leg_Knee"] = (sh[0], slope * -sh[1] - 0.02, sh[1])
            aims[side + "_leg_Ankle"] = (ft[0], toes * abs(ft[0]), ft[1])
        return aims

    @staticmethod
    def arms(aims, each):
        """Arms that hang: {side: (forward swing, how far the elbow is out, elbow bend, how far the forearm is out)}. The
        forearm rolls in a little, so the back of the hand shows, as a relaxed arm's does."""
        for side, (a, out, bend, fore) in each.items():
            e = a + bend
            aims[side + "_arm_Shoulder"] = (math.sin(a), out, -math.cos(a))
            aims[side + "_arm_Elbow"] = (math.sin(e), fore, -math.cos(e))
            aims[side + "_arm_Wrist"] = ((math.sin(e + 0.10), fore - 0.06, -math.cos(e + 0.10)), (-0.45, -1, 0))

    @staticmethod
    def carried(lean, head):
        return {"spine_01": (lean, 0, 1), "spine_02": (lean * 0.7, 0, 1), "spine_Top": (lean * 0.6, 0, 1), "neck_01_01": (max(lean * 0.4, head * 0.7), 0, 1), "neck_01_02": (head, 0, 1)}

    # ---- bodies
    def _read(self):
        import mathutils
        data = pose_data(self.arm)["bones"]
        root = mathutils.Vector(data.get("ROOT", {}).get("location", (0, 0, 0)))
        return {n: mathutils.Quaternion(e["rotation"]) for n, e in data.items()}, root

    def ready(self, key):
        """One of the poses in the Pose list, worked out on the spot they started from."""
        if key not in self.cache:
            why = pose_traveller(self.context, key)
            if why:
                raise RuntimeError(why)
            self.cache[key] = self._read()
        return self.cache[key]

    def rise(self, dz, out=0.0):
        """A lift in metres (and a shift towards the l_ side) as ROOT's own move."""
        import mathutils
        pb = self.arm.pose.bones.get("ROOT")
        M = self.home.to_3x3() @ (pb.bone.matrix_local.to_3x3() if pb is not None else mathutils.Matrix.Identity(3))
        return M.inverted() @ (mathutils.Vector((0, 0, dz)) + self.left * out)

    def aimed(self, name, aims, dz=0.0, hands="ready:Standing", cape=0.0, ground=False, then=None, pelvis=None, shift=0.0, twist=None):
        """A body from directions (as POSES has them), lifted by dz (or ground: stood on its feet), with the fingers of a
        ready-made pose. then: a last touch before it is read. pelvis: the hips' own (turn, tip), shift: their move towards
        the l_ side, twist: the (chest's, head's) turn round up, shared out along the spine and the neck."""
        if name in self.cache:
            return self.cache[name]
        arm = self.arm
        fingers = self.ready(hands)[0]
        skins = [m for o in traveller_meshes(arm) for m in o.modifiers if m.type == "ARMATURE" and m.show_viewport]
        for m in skins:      # the skin needn't follow while the joints are worked out
            m.show_viewport = False
        try:
            clear_free_joints(arm)
            for pb in arm.pose.bones:
                pb.rotation_mode = "QUATERNION"
            natural_mute(arm, True)
            apply_ready_pose(arm, name, (name, "", aims, None, {}, {"pelvis": pelvis or ()}))
            if twist:
                have = (pelvis or (0.0, 0.0))[0]
                for bones_, to in ((("spine_01", "spine_02", "spine_Top"), twist[0]), (("neck_01_01", "neck_01_02"), twist[1])):
                    for n in bones_:
                        pb = arm.pose.bones.get(n)
                        if pb is not None and abs(to - have) > 1e-4:
                            _turn(arm, pb, self.up, (to - have) / len(bones_))
                    have = to
            if cape:
                side = self.up.cross(self.fwd).normalized()
                for pb in arm.pose.bones:
                    if _is_cape(pb) and not (pb.parent and _is_cape(pb.parent)):
                        _turn(arm, pb, side, cape)     # out behind
            natural_mute(arm, not bool(getattr(arm, "harmonious_natural", True)))
            bpy.context.view_layer.update()
            if then is not None:
                then()
            if ground:
                touch_down(arm, "feet")
            q, root = self._read()
        finally:
            for m in skins:
                m.show_viewport = True
        for n in [n for n in q if "_hand_" in n]:
            del q[n]
        q.update({n: v for n, v in fingers.items() if "_hand_" in n})
        self.cache[name] = (q, root if ground else root + self.rise(dz, shift))
        return self.cache[name]

    def leg(self, ball_x, ball_z, pitch, hip):
        """Directions (forward, up) of thigh, shin and foot that put the ball of the foot at a place (metres, forward
        of the hip and above the floor), the heel lifted by pitch, with the hips at that height."""
        f, u = self.foot
        c, s = math.cos(pitch), math.sin(pitch)
        fx, fz = f * c + u * s, u * c - f * s
        x, down = ball_x - fx, hip - (ball_z - fz)
        a, b = self.thigh, self.shin
        d = max(abs(a - b) + 0.02, min(math.hypot(x, down), (a + b) * 0.998))
        to = math.atan2(x, down)
        bend = math.acos(max(-1, min(1, (a * a + d * d - b * b) / (2 * a * d))))
        th = to + bend
        kx, kz = a * math.sin(th), a * math.cos(th)
        ax, az = d * math.sin(to), d * math.cos(to)
        return (math.sin(th), -math.cos(th)), ((ax - kx) / b, -(az - kz) / b), (fx, fz)

    GAITS = {   # seconds per two steps, share of it a foot is on the ground, how far it travels there, heel lift, knee lift, hips' drop and bob
        "run": (0.68, 0.36, 0.98, 0.95, 0.34, 0.055, 0.035),
        "walk": (1.08, 0.60, 0.86, 0.62, 0.07, 0.034, -0.020),
    }
    SAMPLES = 16

    def gait(self, gait):
        return FILM_STYLES[self.style][3] if gait == "walk" and self.style else self.GAITS[gait]

    def pace(self, gait):
        """(metres per second, metres per two steps) of a gait for these legs: a foot on the ground doesn't slide."""
        c = self.strides(gait)
        if c is not None:
            v = self.ground_speed(c)
            return v, v * c.length
        T, on, far = self.gait(gait)[:3]
        v = far * self.size / (T * on)
        return v, v * T

    def strides(self, gait):
        """The game's clip for a gait, or None."""
        return self.clip("jog" if gait == "run" and not self.sprint else gait) if self.real else None

    def stride(self, gait, phase):
        c = self.strides(gait)
        if c is not None:
            return c.body((phase % 1.0) * c.length)
        n = self.SAMPLES
        x = (phase % 1.0) * n
        i = int(x) % n
        return _film_blend(self._stride(gait, i), self._stride(gait, (i + 1) % n), x - int(x))

    def _stride(self, gait, i):
        style = self.style if gait == "walk" else None
        name = "%s %s %d" % (gait, style or "", i)
        if name in self.cache:
            return self.cache[name]
        T, on, far, off, lift, drop, bob = self.gait(gait)
        lean, swing, elbow, arm, head = FILM_STYLES[style][4:9] if style else (0.17 if gait == "run" else 0.04, 1.0, 0.30, 0.0, -0.04)
        k, run = self.size, gait == "run"
        ph = i / self.SAMPLES
        c = lambda x: math.cos(2 * math.pi * x)
        hip = self.reach - drop * k - bob * k * c(2 * (ph - on / 2))
        ahead = far * k * (0.54 if run else 0.55)
        # The hips turn with the leading leg, drop on the side that swings and move over the foot that carries; the chest
        # turns against them with the arms, and the head stays with the way ahead
        loose = {"tired": 0.8, "sneaky": 0.6, "proud": 1.25, "happy": 1.35, "cool": 1.2}.get(style, 1.0)
        yaw = self.ahead * (0.13 if run else 0.12) * loose * c(ph - 0.02)
        roll = self.tip * (0.045 if run else 0.060) * loose * c(ph - on / 2)
        shift = (0.012 if run else 0.026) * k * loose * c(ph - on / 2)
        chest = -self.ahead * (0.26 if run else 0.15) * loose * max(0.6, min(1.3, swing)) * c(ph - 0.05)
        feet, arms_ = {}, {}
        for side, p in (("l", ph), ("r", (ph + 0.5) % 1.0)):
            if p < on:
                t = p / on
                x, z, pitch = ahead - far * k * t, 0.0, off * _ease((t - 0.5) * 2)
                if not run:
                    pitch -= 0.28 * max(0.0, 1 - t * 5)      # the heel comes down first
            else:
                t = (p - on) / (1 - on)
                x = ahead - far * k * (1 - _ease(t))
                z = lift * k * math.sin(math.pi * t ** 0.8)
                pitch = off * (1 - _ease(t * 1.15)) + (0.35 * math.sin(math.pi * t) if run else 0) - (0 if run else 0.28 * _ease(t * 2 - 1))
            feet[side] = (x, self.ball + z, pitch, self.half * (0.45 if run else 0.62), 0.05 if run else 0.12)
            sw = -c(p - 0.06)          # the arm goes the other way
            uneven = 1.0 if side == "r" else 0.86        # nobody's arms swing alike
            a = (0.72 * sw - 0.12) * uneven if run else 0.50 * swing * uneven * sw + arm - 0.07
            # the elbow folds as the arm comes forward and opens as it falls back
            bend = (1.45 + 0.25 * sw) if run else elbow + 0.14 + (0.18 * min(1.2, swing) * sw)
            if run:
                e = a + bend
                arms_[side] = None
                A = {side + "_arm_Shoulder": (math.sin(a), 0.30, -math.cos(a)), side + "_arm_Elbow": (math.sin(e), -0.16, -math.cos(e)),
                     side + "_arm_Wrist": ((math.sin(e), -0.18, -math.cos(e)), (-0.15, -1, 0))}
                arms_[side] = A
            else:
                arms_[side] = (a, 0.45 + 0.03 * sw, max(0.12, bend), 0.20 - 0.14 * max(0.0, sw))
        aims = self.legs(feet, hip, shift, yaw, roll)
        if run:
            for A in arms_.values():
                aims.update(A)
        else:
            self.arms(aims, arms_)
        aims.update(self.carried(lean, head))
        for bone, y in (("spine_01", -0.02), ("spine_02", 0.0), ("spine_Top", 0.025)):
            f, _o, u = aims[bone]
            aims[bone] = (f, y * loose * c(ph - on / 2), u)
        return self.aimed(name, aims, hip - self.hip, "ready:Running" if run else "ready:Standing",
                          (0.75 + 0.1 * math.sin(4 * math.pi * ph)) if run else 0.22, pelvis=(yaw, roll), shift=shift, twist=(chest, chest * 0.18))

    def crouched(self, k, arms=-0.7):
        """Knees bent, the hips k (0-1) of a deep bend down, arms swung back (or up, arms > 0)."""
        hip = self.hip - 0.34 * self.size * k
        th, sh, ft = self.leg(self.foot[0] * 1.0, self.ball, 0.25 * k, hip)
        lean = 0.6 * k
        aims = {"X_leg_Hip": (th[0], 0.08, th[1]), "X_leg_Knee": (sh[0], 0.02, sh[1]), "X_leg_Ankle": (ft[0], 0.0, ft[1]),
                "spine_01": (lean * 0.6, 0, 1), "spine_02": (lean, 0, 1), "spine_Top": (lean, 0, 1), "neck_01_02": (lean * 0.3, 0, 1),
                "X_arm_Shoulder": (math.sin(arms), 0.25, -math.cos(arms)), "X_arm_Elbow": (math.sin(arms + 0.5), 0.1, -math.cos(arms + 0.5)),
                "X_arm_Wrist": ((math.sin(arms + 0.5), 0.1, -math.cos(arms + 0.5)), (0, -1, 0))}
        return self.aimed("crouch %.2f %.2f" % (k, arms), aims, hip - self.hip)

    def leaping(self):
        """In the air: one knee up, arms out for balance."""
        a, b = self.leg(0.28 * self.size, self.ball + 0.34 * self.size, 0.5, self.hip), self.leg(-0.18 * self.size, self.ball + 0.12 * self.size, 0.9, self.hip)
        aims = {"spine_01": (0.12, 0, 1), "spine_02": (0.1, 0, 1), "neck_01_02": (0, 0, 1),
                "X_arm_Shoulder": (0.5, 0.7, -0.35), "X_arm_Elbow": (0.8, 0.3, 0.1), "X_arm_Wrist": ((0.8, 0.2, 0.1), (0, 0, -1))}
        for side, (th, sh, ft) in (("r", a), ("l", b)):
            aims.update({side + "_leg_Hip": (th[0], 0.05, th[1]), side + "_leg_Knee": (sh[0], 0, sh[1]), side + "_leg_Ankle": (ft[0], 0, ft[1])})
        return self.aimed("leap", aims)

    # ---- the multi-tool
    def barrel(self):
        """Where the muzzle is and which way it points, as the skeleton stands now. The tool rides on the hand's socket,
        its barrel along the arm (hold_tool); without a tool, the pointing finger."""
        import mathutils
        arm, W = self.arm, self.arm.matrix_world
        at = lambda n: W @ arm.pose.bones[n].head
        along = (at("r_arm_Wrist") - at("r_arm_Elbow")).normalized()
        tools = held_tools(arm)
        pb = arm.pose.bones.get(tools[0].parent_bone) if tools else None
        if pb is None:
            return at("r_arm_Wrist") + along * 0.2 * self.size, along
        M = W @ pb.matrix
        # the socket's axis that runs along the forearm at rest (-X on the game's skeleton) is the barrel's
        rest = pb.bone.matrix_local.to_3x3()
        b = arm.data.bones
        fore = (b["r_arm_Wrist"].head_local - b["r_arm_Elbow"].head_local).normalized()
        i = max(range(3), key=lambda i: abs(rest.col[i].normalized().dot(fore)))
        way = M.to_3x3().col[i].normalized() * (1 if rest.col[i].dot(fore) > 0 else -1)
        base = M.to_translation()
        import numpy as np
        pts = []
        for o in tools:          # the real points: a box round the whole tool would put the muzzle down by its handle
            co = np.empty(len(o.data.vertices) * 3, dtype=np.float32)
            o.data.vertices.foreach_get("co", co)
            R = np.array(o.matrix_world)
            pts.append(co.reshape(-1, 3) @ R[:3, :3].T + R[:3, 3])
        pts = np.concatenate(pts) - np.array(base)
        along_ = pts @ np.array(way)
        tip = pts[along_ > along_.max() - 0.03]
        mid = mathutils.Vector((tip.min(axis=0) + tip.max(axis=0)) / 2)
        return base + way * float(along_.max()) + (mid - way * mid.dot(way)), way

    def aiming(self, kick=0.0):
        """One arm out straight, the barrel level and ahead, feet apart and knees soft; kick: thrown up by a shot."""
        u, e = 0.02 + 0.22 * kick, 0.03 + 0.34 * kick
        aims = {"r_arm_Shoulder": (1, -0.10, u), "r_arm_Elbow": (1, -0.12, e), "r_arm_Wrist": ((1, -0.08, e), (0, -1, 0)),
                "l_arm_Shoulder": (-0.05, 0.42, -1), "l_arm_Elbow": (0.55, 0.12, -0.85), "l_arm_Wrist": ((0.6, 0.0, -0.8), (0, -1, 0)),
                "spine_01": (0.06 - 0.10 * kick, 0, 1), "spine_02": (0.04 - 0.14 * kick, 0, 1), "spine_Top": (0.02 - 0.14 * kick, 0, 1), "neck_01_02": (0.02, 0, 1),
                "X_leg_Hip": (0.16, 0.24, -1), "X_leg_Knee": (-0.16, 0.16, -1), "X_leg_Ankle": (1, 0.14, -0.6)}

        def upright():
            """The thumb's side of the tool up (the socket's +Z), by turning the forearm."""
            pb = self.arm.pose.bones.get("r_hand_socket_Aux")
            if pb is None or not held_tools(self.arm):
                return
            _p, way = self.barrel()
            a = _signed_angle((self.arm.matrix_world @ pb.matrix).to_3x3().col[2].normalized(), self.up, way)
            if abs(a) > 0.1:
                _turn(self.arm, self.arm.pose.bones["r_arm_Elbow"], way, a)

        def level():
            upright()
            # the hand turns until the barrel does what the arm does; what the wrist can't reach, the shoulder takes
            for joint in ("r_arm_Wrist", "r_arm_Wrist", "r_arm_Shoulder", "r_arm_Wrist", "r_arm_Shoulder"):
                _p, way = self.barrel()
                want = (self.fwd + self.up * math.tan(0.30 * kick)).normalized()
                q = way.rotation_difference(want)
                if q.angle < 0.01:
                    return
                _turn(self.arm, self.arm.pose.bones[joint], q.axis, q.angle)
        return self.aimed("aim %.2f %d" % (kick, bool(held_tools(self.arm))), aims, 0.0, "ready:Arms crossed" if held_tools(self.arm) else "ready:Pointing", ground=True, then=level)

    def fire(self, shots, last):
        aim, kicked = self.aiming(), self.aiming(1.0)
        if self.body is not aim:
            self.change(aim, 0.30 if self.style == "cool" else 0.40)
        self.hold(0.30)
        for i in range(shots):
            self.shots.append(self.now)
            self.sharp(7)
            self.change(kicked, 0.07)
            self.change(aim, 0.24)
            if i < shots - 1:
                self.hold(0.10)
        self.hold(1.2 if last else 0.4)

    # ---- frames
    @property
    def now(self):
        return len(self.frames)

    def n(self, secs):
        return max(1, int(round(secs * self.fps)))

    def emit(self, body=None):
        if body is not None:
            self.body = body
        at = self.pos.copy()
        if self.real and "rest" in self.cache and self.show and at.z - self.floor < 0.6:
            # between two moves the toes can point into the ground: stand him on them
            low = min(p.z for pair in self.feet(self.body).values() for p in pair)
            at.z += max(0.0, self.floor - 0.06 - (at.z + low))
        self.frames.append((self.alive(self.body, self.now), at, self.yaw, self.show))

    def sharp(self, count):
        """The next frames aren't softened: a shot's kick, a landing."""
        self.crisp.update(range(self.now, self.now + count))

    def nudge(self, q, turns):
        """Small turns laid over a body: (bone, "up", "side" or "fwd", radians); side bows forward."""
        import mathutils
        for bone, axis, angle in turns:
            if abs(angle) < 1e-5:
                continue
            if (bone, axis) not in self.axes:
                pb = self.arm.pose.bones.get(bone)
                way = {"up": self.up, "side": self.up.cross(self.fwd).normalized(), "fwd": self.fwd}[axis]
                self.axes[bone, axis] = None if pb is None else ((self.home.to_3x3() @ pb.bone.matrix_local.to_3x3()).inverted() @ way).normalized()
            ax = self.axes[bone, axis]
            if ax is not None:
                q[bone] = mathutils.Quaternion(ax, angle) @ q.get(bone, mathutils.Quaternion())

    def alive(self, body, f):
        """Nobody is ever quite still: breath lifts the chest and shoulders, the head drifts, the arms hang a little
        differently from moment to moment. Slow waves that never line up, the same every time it's made. Then whatever
        the head and chest are already turning to, and the lean into a start or a stop."""
        q, t = dict(body[0]), f / self.fps
        w = lambda secs, at=0.0: math.sin(2 * math.pi * (t / secs + at))
        ours = 1.0 - q.get("~", 0.0)        # the game's own moves already breathe
        calm = (0.3 if self.shots and f - self.shots[-1] < self.fps else 1.0) * ours
        breath, bow = w(3.7) * ours, self.bow * ours
        self.nudge(q, (
            ("spine_02", "side", -0.013 * breath), ("spine_Top", "side", -0.012 * breath), ("neck_01_01", "side", 0.018 * breath),
            ("spine_02", "fwd", 0.008 * calm * w(6.1, 0.2)),
            ("neck_01_02", "up", 0.045 * calm * (0.6 * w(5.3, 0.1) + 0.4 * w(2.9, 0.6))), ("neck_01_02", "side", 0.020 * calm * w(4.3, 0.35)),
            ("neck_01_02", "fwd", 0.020 * calm * w(7.1, 0.7)),
            ("l_arm_Shoulder", "side", 0.022 * calm * w(4.9, 0.4)), ("r_arm_Shoulder", "side", 0.022 * calm * w(5.7, 0.9)),
            ("l_arm_Elbow", "side", 0.030 * calm * w(3.9, 0.15)), ("r_arm_Elbow", "side", 0.030 * calm * w(4.6, 0.55)),
            ("spine_02", "up", self.chest * 0.5), ("spine_Top", "up", self.chest * 0.5),
            ("neck_01_01", "up", (self.look - self.chest) * 0.5), ("neck_01_02", "up", (self.look - self.chest) * 0.5),
            ("spine_01", "side", bow * 0.5), ("spine_02", "side", bow * 0.5), ("neck_01_01", "side", -bow * 0.6)))
        return q, body[1]

    def hold(self, secs=None, until=None):
        body, count = self.body, self.n(secs) if until is None else max(0, until - self.now)
        now, clip, t = self.playing
        if self.real and body is self.stand():
            now, clip, t = body, self.clip("idle"), 0.0
        if clip is not None and body is now:       # standing (or dancing, or sitting) goes on
            for i in range(count):
                t += 1 / self.fps
                self.emit(clip.body(t, True))
            self.playing = (self.body, clip, t)
            return
        a, b = self.stand(), None
        kept, gone = self.sway
        if body is a:
            gone = 0
        if count and (body is a or body is kept):
            b = self.stand(True)
        for i in range(count):
            if b is not None:         # standing: the weight goes over to the other leg and back
                gone += 1
                body = _film_blend(a, b, 0.5 - 0.5 * math.cos(2 * math.pi * gone / (self.fps * 6.4)))
            self.emit(body)
        self.body = body
        if b is not None:
            self.sway = (body, gone)

    # how quickly a joint answers (turns a second) and how much it swings on past (1: not at all): the further from the
    # body, the later and looser, so nothing starts or stops all at once
    SPRINGS = (("arm_Shoulder", 4.0, 0.66), ("arm_Elbow", 3.5, 0.58), ("arm_Wrist", 3.0, 0.52), ("_hand_", 3.6, 0.65), ("arm_Clavicle", 4.5, 0.8),
               ("spine_Top", 5.0, 0.80), ("neck_01_01", 4.0, 0.78), ("neck_01_02", 3.6, 0.72), ("cape_", 1.9, 0.40))

    def follow(self):
        """Every loose joint follows the body through a spring: it starts late, swings past and settles, as real arms and
        heads do. The legs, hips and lower back are left exact, or the feet would slide."""
        import mathutils
        V, Q = mathutils.Vector, mathutils.Quaternion
        if not self.frames:
            return
        names = set().union(*(f[0][0].keys() for f in self.frames))
        sub, bodies = 4, [dict(f[0][0]) for f in self.frames]
        dt = 1.0 / self.fps / sub
        real = [b.get("~", 0.0) for b in bodies]
        for n in names:
            if n == "~" or n[-1] == "@":
                continue
            kind = next((s for s in self.SPRINGS if s[0] in n.lower() or s[0] in n), None)
            if kind is None or "leg_" in n:
                continue
            at, speed, was = bodies[0].get(n, Q()).copy(), V((0, 0, 0)), bodies[0].get(n, Q())
            for i, body in enumerate(bodies):
                goal = body.get(n, Q())
                if not self.frames[i][3]:             # out of sight: no swinging in from before
                    at, speed, was = goal.copy(), V((0, 0, 0)), goal
                    continue
                w = 2 * math.pi * kind[1] * (3.0 if i in self.crisp else 1.0)
                z = 0.9 if i in self.crisp else kind[2]
                for k in range(sub):
                    aim = was.slerp(goal, (k + 1) / sub)
                    d = aim @ at.inverted()
                    if d.w < 0:
                        d.negate()
                    off = d.axis * d.angle if d.angle > 1e-6 else V((0, 0, 0))
                    speed += (off * (w * w) - speed * (2 * z * w)) * dt
                    step = speed * dt
                    if step.length > 1e-9:
                        at = Q(step.normalized(), step.length) @ at
                        at.normalize()
                was = goal
                body[n] = at.slerp(goal, real[i]) if real[i] else at.copy()     # the game's moves are already loose
        self.frames = [((b, f[0][1]), *f[1:]) for b, f in zip(bodies, self.frames)]

    def change(self, body, secs):
        if self.body is body:
            return
        a, count = self.body, self.n(secs)
        for i in range(count):
            self.emit(_film_blend(a, body, _ease((i + 1) / count)))

    def through(self, mid, body, secs):
        """From here to a body by way of another, in one sweep."""
        a, count = self.body, self.n(secs)
        for i in range(count):
            t = _ease((i + 1) / count)
            self.emit(_film_blend(_film_blend(a, mid, t), _film_blend(mid, body, t), t))
        self.body = body

    def facing(self):
        import mathutils
        return mathutils.Matrix.Rotation(self.yaw, 3, "Z") @ self.fwd

    def yaw_to(self, way):
        """The heading that faces a direction, the short way round from the present one."""
        a = math.atan2(way.y, way.x) - math.atan2(self.fwd.y, self.fwd.x)
        return self.yaw + (a - self.yaw + math.pi) % (2 * math.pi) - math.pi

    def turn(self, yaw, secs=None, into=None, rolling=False):
        """Turns on the spot with small steps, ending in a body (standing, or what comes next). rolling: the turn was
        begun while they still walked, so it doesn't start from nothing."""
        a, b = self.yaw, yaw
        end = into or self.stand()
        if abs(b - a) < 0.08:
            if into is not None:
                self.change(into, 0.35)
            return
        start, stand = self.body, self.stand()
        if self.real and secs is None and self.clip("turn a") is not None and self.clip("turn b") is not None:
            # the game's own steps round: whichever of the two goes this way, the longer one for a long way
            x = abs(b - a) / (math.pi / 3)          # they turn a third or a sixth of the way round
            parts = [(" far", 2.0), ("", 1.0)] if x > 2.5 else [(" far", 2.0)] if x > 1.55 else [("", 1.0)]
            whole, look0, done = sum(p[1] for p in parts), self.look, 0.0
            for k, (far, part) in enumerate(parts):
                for role in ("turn a", "turn b"):      # whichever of the two goes this way
                    c = self.clip(role + far) or self.clip(role)
                    if c.turned(c.length) * (b - a) > 0:
                        break
                count, last, y = self.n(c.length / (1.1 if len(parts) == 1 else 1.25)), k == len(parts) - 1, self.yaw
                to = a + (b - a) * (done + part) / whole
                begin = self.body
                for i in range(count):
                    t = (i + 1) / count
                    self.yaw = y + (to - y) * min(1.0, c.turned(t * c.length) / c.turned(c.length))
                    self.look, self.chest = look0 * (1 - _ease(t * 3)), self.chest * 0.8
                    body = _film_blend(begin, c.body(t * c.length), _ease(t * (6 if rolling or k else 4)))
                    self.emit(_film_blend(body, end, _ease((t - 0.62) / 0.38)) if last else body)
                done, look0 = done + part, 0.0
            self.yaw = b
            self.body, self.look, self.chest = end, 0.0, 0.0
            return
        quick = {"cool": 0.62, "tired": 1.5, "sneaky": 1.3}.get(self.style, 1.0)
        count = self.n(secs or (0.36 + 0.38 * abs(b - a)) * quick)
        big, look0, chest0 = math.copysign(min(1.0, abs(b - a) * 0.55), b - a), self.look, self.chest
        for i in range(count):
            t = (i + 1) / count
            # the eyes get there first, the shoulders follow, the hips and feet come last
            late = 0.04 if rolling else 0.14
            self.yaw = a + (b - a) * _ease(max(0.0, (t - late) / (1 - late)))
            self.look = look0 * (1 - _ease(t * 3)) + big * _ease(t / 0.22) * (1 - _ease((t - 0.42) / 0.58))
            self.chest = chest0 * (1 - _ease(t * 3)) + big * 0.45 * _ease((t - 0.04) / 0.28) * (1 - _ease((t - 0.45) / 0.55))
            base = _film_blend(stand, end, _ease((t - 0.25) / 0.75))
            step = _film_blend(base, self.stride("walk", 0.55 + t * max(1, round(abs(b - a) / 1.6))), 0.45 * math.sin(math.pi * t))
            self.emit(_film_blend(start, step, _ease(t * 2.5)))
        self.body, self.look, self.chest = end, 0.0, 0.0

    def goto(self, points, gait, k=1.0, into=None, lead=None, moving=False):
        """Runs or walks through points, rounding the corners, and stops at the last one. into: the body they come to
        rest in, so the next move grows out of the last step; lead: a heading the last step already turns towards;
        moving: already at full pace in the first picture."""
        pts = [self.pos.copy()] + [p.copy() for p in points]
        for p in pts:
            p.z = self.floor
        for _ in range(3):
            if len(pts) > 2:
                out = [pts[0]]
                for a, b in zip(pts, pts[1:]):
                    out += [a.lerp(b, 0.25), a.lerp(b, 0.75)]
                pts = out + [pts[-1]]
        legs = [(b - a).length for a, b in zip(pts, pts[1:])]
        total = sum(legs)
        if total < 0.15:
            return
        first = next(b - a for a, b in zip(pts, pts[1:]) if (b - a).length > 1e-4)
        want = self.yaw_to(first)
        if not self.frames:          # the film opens with them already facing the way they go
            self.yaw = want
        if abs(want - self.yaw) > 1.2:
            self.turn(want)
        top, per = self.pace(gait)
        top *= k
        speed, gone, phase = 0.0, 0.0, 0.0
        start, stand, dt = self.body, into or self.stand(), 1.0 / self.fps
        if moving and not self.frames:
            speed, start = top, self.stride(gait, 0.0)
        up, down = (6.5, 7.0) if gait == "run" else (3.0, 2.6)
        i = 0
        while total - gone > 0.02 and i < self.fps * 240:
            i += 1
            before = speed
            speed = min(top, speed + up * dt, math.sqrt(2 * down * max(0.0, total - gone)) + 0.12)
            push = max(-0.09, min(0.13, (speed - before) / dt * (0.020 if gait == "run" else 0.028)))
            self.bow += (push - self.bow) * min(1.0, dt * 9)
            gone = min(total, gone + speed * dt)
            phase += speed * dt / per if speed > top * 0.35 else top * 0.35 * dt / per
            left, here, way = gone, pts[-1], None
            for a, b, l in zip(pts, pts[1:], legs):
                if left <= l and l > 1e-6:
                    here, way = a.lerp(b, left / l), b - a
                    break
                left -= l
            if way is not None:
                w = self.yaw_to(way) - self.yaw
                self.yaw += max(-5.0 * dt, min(5.0 * dt, w))
                if lead is not None and total - gone < 0.45:
                    to = self.yaw_to(way)
                    near = _ease(1 - (total - gone) / 0.45)
                    self.yaw = to + (lead - to) * 0.22 * near
                    self.look = max(-0.8, min(0.8, (lead - to) * 0.55)) * near
                    self.chest = self.look * 0.35
            self.pos = here.copy()
            body = _film_blend(stand, self.stride(gait, phase), _ease(speed / top * 1.25))
            self.emit(_film_blend(start, body, _ease(i / max(1, self.n(0.18)))))
        if lead is None:             # the turn that follows carries on from here
            a, bow = self.body, self.bow
            for i in range(self.n(0.34)):
                t = (i + 1) / self.n(0.34)
                self.bow = bow * (1 - _ease(t))
                self.emit(_film_blend(a, stand, _ease(t)))
            self.body = stand
        self.bow = 0.0

    def wave(self, secs, into=None, keep=False):
        if self.real and self.clip("wave") is not None:
            return self.play("wave", secs, into)
        secs = secs or 2.0
        # the arm comes up past the chest, the weight goes to the other leg, the head tips towards the hand
        mine = self.stand(True)
        hip, k = self.reach - 0.012 * self.size, self.size
        shift, roll, yaw = 0.030 * k, 0.05 * self.tip, 0.05 * self.ahead
        ends = []
        for s in (-0.22, 0.60):
            aims = self.legs({"l": (self.foot[0] + 0.07 * k, self.ball, 0.0, 0.135 * k, 0.30), "r": (self.foot[0] - 0.04 * k, self.ball, 0.0, 0.115 * k, 0.16)}, hip, shift, yaw, roll)
            self.arms(aims, {"l": (0.02, 0.45, 0.42, 0.12)})
            aims.update({"r_arm_Shoulder": (0.30, 0.95, 0.06 + s * 0.16), "r_arm_Elbow": (0.28, s, 1), "r_arm_Wrist": ((0.10, s * 1.5, 1), (1, 0, 0)),
                         "spine_01": (0.0, -0.02, 1), "spine_02": (0.0, 0.03 + s * 0.02, 1), "spine_Top": (0.0, 0.07 + s * 0.04, 1), "neck_01_01": (0.02, -0.02, 1), "neck_01_02": (0.04, -0.10 - s * 0.05, 1)})
            ends.append(self.aimed("wave %.2f" % s, aims, hip - self.hip, "ready:Waving", pelvis=(yaw, roll), shift=shift, twist=(-yaw, 0.0)))
        lift = {n: v for n, v in mine[0].items()}
        up_ = self.aimed("wave up", {"r_arm_Shoulder": (0.55, 0.55, -0.75), "r_arm_Elbow": (0.75, 0.25, 0.65), "r_arm_Wrist": ((0.6, 0.2, 0.5), (0.3, -0.6, -0.6))}, 0.0, "ready:Waving")
        lift.update({n: up_[0][n] for n in up_[0] if n.startswith(("r_arm_", "r_hand_"))})
        self.through((lift, mine[1]), _film_blend(ends[0], ends[1], 0.5), 0.62)
        count = self.n(secs)
        for i in range(count):
            t = i / self.fps
            # each swing a little different, dying down at the end
            size = min(1.0, t * 4) * (0.82 + 0.18 * math.sin(t * 2.3)) * (1 - 0.45 * _ease((t - secs + 0.5) / 0.5))
            self.emit(_film_blend(ends[0], ends[1], 0.5 + 0.5 * math.sin(2 * math.pi * 1.55 * t) * size))
        if keep:                     # the arm is on its way down when the next step starts
            a, low = self.body, into or self.stand()
            for i in range(self.n(0.30)):
                self.emit(_film_blend(a, low, 0.75 * _ease((i + 1) / self.n(0.30))))
        else:
            self.through((lift, mine[1]), into or self.stand(), 0.75)

    def jetpack(self, far):
        """Up on the jetpack, forward and down again, as the game does it."""
        thrust, jet, fall = self.clip("thrust"), self.clip("jet"), self.clip("fall")
        self.spring()
        a, way, start = self.pos.copy(), self.facing(), self.body
        secs = max(2.2, far / 6.0)
        count, high = self.n(secs), min(4.5, 2.0 + far * 0.12)
        for i in range(count):
            t, s = (i + 1) / count, (i + 1) / self.fps
            self.pos = a + way * (far * (t * t * (3 - 2 * t) * 0.6 + t * 0.4))
            rise = _ease(t / 0.42) if t < 0.42 else 1 - ((t - 0.60) / 0.40) ** 2 if t > 0.60 else 1.0
            self.pos.z = a.z + high * max(0.0, rise)
            if thrust is not None and jet is not None and fall is not None and self.real:
                body = _film_blend(thrust.body(s), jet.body(s, True), _ease((s - thrust.length * 0.7) / 0.25))
                body = _film_blend(body, fall.body(s, True), _ease((t - 0.62) / 0.2))
            else:
                body = self.ready("ready:Hovering")
            self.emit(_film_blend(start, body, _ease(s / 0.25)))
        self.pos.z = a.z
        self.settle()

    def arc(self, to, high, body=None, vanish=False, appear=False, secs=None):
        """Through the air to a place, over a top `high` metres above the higher end."""
        a, g = self.pos.copy(), 9.81
        peak = max(a.z, to.z) + high
        t1, t2 = math.sqrt(2 * max(0.01, peak - a.z) / g), math.sqrt(2 * max(0.01, peak - to.z) / g)
        T = t1 + t2
        count = max(2, self.n(T))
        start, air = self.body, body or self.leaping()
        up, down = (self.clip("air"), self.clip("fall")) if self.real and body is None else (None, None)
        for i in range(count):
            t = (i + 1) / count
            s = t * T
            if up is not None and down is not None:
                air = _film_blend(up.frame(0), down.body(s, True), _ease((t - 0.35) / 0.3))
            self.pos = a.lerp(to, t)
            self.pos.z = peak - 0.5 * g * (s - t1) ** 2
            if vanish and t > 0.86:
                self.show = False
            if appear and t > 0.10:
                self.show = True
            self.emit(_film_blend(start, air, _ease(t * 3.5)))
        self.pos = to.copy()

    def spring(self):
        self.change(self.crouched(1.0), 0.26)

    def settle(self):
        land = self.clip("land") if self.real else None
        if land is not None:
            start, stand, count = self.body, self.stand(), self.n(land.length)
            self.sharp(6)
            for i in range(count):
                body = _film_blend(start, land.body((i + 1) / self.fps), _ease((i + 1) / self.n(0.20)))
                self.emit(_film_blend(body, stand, _ease((i + 1 - count * 0.7) / (count * 0.3))))
            self.body = stand
            return
        self.change(self.crouched(0.75, 0.3), 0.10)
        self.change(self.stand(), 0.42)


class FilmShip:
    """A backdrop's part: where its "(move me)" empty is and how it is turned, per frame."""

    def __init__(self, context, holder, fps, flip=False):
        import mathutils
        V = mathutils.Vector
        self.holder, self.fps = holder, fps
        self.empty = backdrop_empty(holder)
        if self.empty is None:
            raise RuntimeError("%s has no (move me) handle to fly it by" % holder.name)
        self.home = self.empty.matrix_world.copy()
        parts = [o for o in holder.all_objects if o.type == "MESH"] if holder.get(EDITABLE_TAG) else [self.empty]
        lo, hi = _bounds(parts) or (self.home.translation - V((3, 6, 0)), self.home.translation + V((3, 6, 3)))
        self.lo, self.hi, self.centre = lo, hi, (lo + hi) / 2
        self.floor = lo.z
        named = self._named()
        front, back = self._box(named, r"cock|canopy|nose|B_COK|bridge"), self._box(named, r"engine|thrust|exhaust|B_TRU")
        size = hi - lo
        # the nose: from the engines to the cockpit, along whichever way that runs; else along the ship's longer side,
        # to -Y (the way corvettes are built in Blender)
        way = None
        for a, b in ((back, front), (None, front), (back, None)):
            p = (a[0] + a[1]) / 2 if a else self.centre
            q = (b[0] + b[1]) / 2 if b else self.centre
            d = V((q.x - p.x, q.y - p.y, 0))
            if (a or b) and d.length > 0.04 * max(size.x, size.y):
                axes = [self.home.to_3x3() @ V(v) for v in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0))]
                way = max(axes, key=lambda v: v.normalized().dot(d))
                break
        self.sure = way is not None
        if way is None:
            way = self.home.to_3x3() @ V((0, -1, 0))
        way.z = 0
        self.nose = way.normalized() if not flip else -way.normalized()
        self.side = V((0, 0, 1)).cross(self.nose)            # its left
        self.long = max(1.0, self._reach(lo, hi, self.nose) * 2)
        self.wide = max(1.0, self._reach(lo, hi, self.side) * 2)
        self.high = max(0.5, size.z)
        if front is not None and (front[1] - front[0]).length < size.length * 0.75:
            self.seat = (front[0] + front[1]) / 2
            self.seat.z = front[0].z + (front[1].z - front[0].z) * 0.55
            self.seat_half = self._reach(front[0], front[1], self.side)
        else:
            self.seat = self.centre + self.nose * self.long * 0.28
            self.seat.z = lo.z + size.z * 0.5
            self.seat_half = min(self.wide / 2, self.long * 0.12)
        self.gear = [o for o in holder.all_objects if o.type == "MESH" and "gear" in o.name.lower() and holder.get(EDITABLE_TAG)]
        self.gear_home = {o.name: o.location.copy() for o in self.gear}
        self.off, self.yaw, self.pitch, self.bank, self.legs = V((0, 0, 0)), 0.0, 0.0, 0.0, 1.0
        self.frames = []

    @staticmethod
    def _reach(lo, hi, way):
        return abs(way.x) * (hi.x - lo.x) / 2 + abs(way.y) * (hi.y - lo.y) / 2

    def _named(self):
        """(name, low corner, high corner) of the ship's parts in the world, through a corvette's instances."""
        out = []
        if self.holder.get(EDITABLE_TAG):
            for o in self.holder.all_objects:
                if o.type == "MESH":
                    b = _bounds([o])
                    if b:
                        out.append((o.name, *b))
            return out
        import mathutils
        coll = self.empty.instance_collection
        M = self.home @ mathutils.Matrix.Translation(-coll.instance_offset)
        for o in coll.all_objects:
            name = "%s %s" % (o.name, o.get("ObjectID", ""))
            if o.type != "MESH" and o.instance_type != "COLLECTION":
                continue
            b = _bounds([o])
            if b:
                pts = [M @ mathutils.Vector((x, y, z)) for x in (b[0].x, b[1].x) for y in (b[0].y, b[1].y) for z in (b[0].z, b[1].z)]
                out.append((name, mathutils.Vector([min(p[i] for p in pts) for i in range(3)]), mathutils.Vector([max(p[i] for p in pts) for i in range(3)])))
        return out

    @staticmethod
    def _box(named, rx):
        import re
        import mathutils
        hit = [x for x in named if re.search(rx, x[0], re.I)]
        if not hit:
            return None
        return (mathutils.Vector([min(h[1][i] for h in hit) for i in range(3)]), mathutils.Vector([max(h[2][i] for h in hit) for i in range(3)]))

    @property
    def now(self):
        return len(self.frames)

    def n(self, secs):
        return max(1, int(round(secs * self.fps)))

    def place(self, off, yaw, pitch, bank):
        """The empty's matrix: turned round the ship's middle, then moved."""
        import mathutils
        R = mathutils.Matrix.Rotation
        turn = R(yaw, 4, "Z") @ R(-pitch, 4, self.side) @ R(bank, 4, self.nose)
        T = mathutils.Matrix.Translation
        return T(off) @ T(self.centre) @ turn @ T(-self.centre) @ self.home

    def point(self, p, frame=None):
        """Where a point of the ship at rest is (now, or in a frame)."""
        f = self.frames[frame] if frame is not None else (self.off, self.yaw, self.pitch, self.bank, self.legs)
        return (self.place(*f[:4]) @ self.home.inverted()) @ p

    def emit(self):
        self.frames.append((self.off.copy(), self.yaw, self.pitch, self.bank, self.legs))

    def hold(self, secs=None, until=None):
        for _ in range(self.n(secs) if until is None else max(0, until - self.now)):
            self.emit()

    @property
    def up_there(self):
        return self.off.z > 0.5

    @property
    def lift_height(self):
        return max(3.5, self.high * 0.8, self.long * 0.22)

    def far(self, secs=3.4):
        """The way out: (how far along, how high, pitch, bank) at 0-1, from the hover."""
        L = max(self.long, 12.0)

        def at(t):
            s = L * 12 * (0.10 * t + 0.90 * t ** 3)
            p = 0.26 * _ease(t * 1.5)
            return s, s * 0.34 * _ease(t * 1.2), p, 0.10 * math.sin(math.pi * min(1, t * 1.4))
        return at, self.n(secs * (1 + min(1.0, L / 120)))

    def lift(self, secs=2.2):
        z0, h, count = self.off.z, self.lift_height, self.n(secs)
        for i in range(count):
            t = (i + 1) / count
            self.off.z = z0 + (h - z0) * _ease(t)
            k = math.sin(math.pi * t)
            self.pitch, self.bank = 0.035 * k, 0.02 * math.sin(2 * math.pi * t * 1.5) * k
            self.legs = 1 - _ease((t - 0.35) * 2.2)
            self.emit()

    def leave(self):
        import mathutils
        at, count = self.far()
        a, way = self.off.copy(), mathutils.Matrix.Rotation(self.yaw, 3, "Z") @ self.nose
        for i in range(count):
            s, z, self.pitch, self.bank = at((i + 1) / count)
            self.off = a + way * s + mathutils.Vector((0, 0, z))
            self.legs = 0.0
            self.emit()

    def arrive(self):
        """The way out, backwards: from the far sky to a hover over its place, nose first, then down."""
        import mathutils
        at, count = self.far()
        self.yaw = 0.0
        for i in range(count):
            s, z, p, b = at(1 - i / count)
            self.off = -self.nose * s + mathutils.Vector((0, 0, self.lift_height + z))
            self.pitch, self.bank, self.legs = -p * 0.55 + 0.16 * math.sin(math.pi * _ease(i / count * 2 - 1)), b, 0.0
            self.emit()
        self.down()

    def down(self, secs=2.6):
        a, count = self.off.copy(), self.n(secs)
        y, p, b = self.yaw, self.pitch, self.bank
        rest = round(y / (2 * math.pi)) * 2 * math.pi
        for i in range(count):
            t = (i + 1) / count
            e = _ease(t)
            self.off = a * (1 - e)
            self.yaw, self.pitch, self.bank = y + (rest - y) * e, p * (1 - e), b * (1 - e) + 0.015 * math.sin(6 * t) * (1 - t)
            self.legs = _ease(t * 2.2)
            self.emit()

    def hover(self, secs):
        a = self.off.copy()
        for i in range(self.n(secs)):
            t = (i + 1) / self.fps
            k = min(1.0, t)
            self.off.z = a.z + 0.12 * k * math.sin(t * 1.9)
            self.pitch, self.bank = 0.012 * k * math.sin(t * 1.3), 0.018 * k * math.sin(t * 1.7)
            self.emit()

    def spin(self, secs):
        y = self.yaw
        for i in range(self.n(secs)):
            self.yaw = y + 2 * math.pi * (i + 1) / self.n(secs)
            self.emit()

    def circle(self, secs):
        import mathutils
        a, y, r = self.off.copy(), self.yaw, max(self.long * 1.8, 18.0)
        rot = lambda v: mathutils.Matrix.Rotation(v, 3, "Z")
        mid = a + rot(y) @ self.side * r
        count = self.n(secs)
        for i in range(count):
            t = (i + 1) / count
            ang = 2 * math.pi * (_ease(t) * 0.35 + t * 0.65)
            self.off = mid - rot(y + ang) @ self.side * r
            self.off.z = a.z + r * 0.12 * math.sin(math.pi * t)
            self.yaw = y + ang
            self.bank, self.pitch = -0.42 * math.sin(math.pi * t) ** 0.5, 0.05 * math.sin(math.pi * t)
            self.emit()
        self.bank = self.pitch = 0.0

    def past(self, secs=3.6):
        """Over the scene from the far side to the far side."""
        import mathutils
        L, count = max(self.long, 12.0), self.n(secs)
        self.yaw = 0.0
        for i in range(count):
            t = (i + 1) / count * 2 - 1
            self.off = self.nose * (L * 9 * (0.55 * t + 0.45 * t ** 3)) + mathutils.Vector((0, 0, self.high * 1.2 + 5 + L * 0.9 * t * t))
            self.pitch, self.bank, self.legs = 0.10 * t, 0.22 * math.cos(t * 1.5), 0.0
            self.emit()


def film_path(him, ship):
    """Where to stand to get in (beside the cockpit, on the side they come from) and the points on the way there."""
    out = him.pos - ship.point(ship.seat)
    import mathutils
    R = mathutils.Matrix.Rotation(ship.yaw, 3, "Z")
    nose, side = R @ ship.nose, R @ ship.side
    b = out.dot(side)
    s = 1.0 if b >= 0 else -1.0
    tall = ship.seat.z - ship.floor > 3.2       # a corvette: stand clear of the whole hull and be lifted aboard
    half = (ship.wide / 2 if tall else ship.seat_half) + 0.75
    seat = ship.point(ship.seat)
    spot = seat + side * s * half
    spot.z = him.floor
    pts = [spot]
    # round the nose or tail when the straight way goes through the hull
    c = ship.point(ship.centre)
    a0, b0 = (him.pos - c).dot(nose), (him.pos - c).dot(side)
    a1, b1 = (spot - c).dot(nose), (spot - c).dot(side)
    w = max(ship.seat_half, 0.4) if not tall else ship.wide / 2
    hit = any(abs(a0 + (a1 - a0) * t) < ship.long / 2 + 0.2 and abs(b0 + (b1 - b0) * t) < w + 0.1 for t in [i / 40 for i in range(39)])
    if hit:
        end = 1.0 if a0 >= 0 else -1.0
        way = c + nose * end * (ship.long / 2 + 1.2) + side * s * (w + 0.9)
        way.z = him.floor
        if (way - him.pos).length > 0.6:
            pts.insert(0, way)
    return pts, side * s, tall


def film_act(context, steps, him, ship, cam_at, cams=None):
    """Acts the steps out. Returns the steps with their first and last frames (from 0), and what had to be left out."""
    import mathutils
    V = mathutils.Vector
    done, notes = [], []
    aboard = False
    first_ship = next((s["do"] for s in steps if s["who"] == "ship"), None)
    first_him = next((s["do"] for s in steps if s["do"] in ("board", "exit", "run", "walk", "wave", "pose", "jump", "drop", "face", "move", "jetpack")), None)
    if him is not None and first_him == "exit":
        aboard, him.show = True, False
    if ship is not None and first_ship in ("land", "flyby"):      # it isn't there yet
        at, _n = ship.far()
        s, z, _p, _b = at(1.0)
        ship.off = -ship.nose * s + V((0, 0, z + ship.lift_height))
    # room for a run or a walk: the ship stands just behind the traveller when it's added
    go = next((s for s in steps if s["do"] in ("run", "walk")), None)
    if him is not None and ship is not None and go is not None and go.get("to") == "ship" and not aboard \
            and all(s["do"] not in ("run", "walk", "exit", "board") for s in steps[:steps.index(go)]):
        pts, _o, _t = film_path(him, ship)
        want = go.get("metres") or (11.0 if go["do"] == "run" else 5.5)
        gap = (pts[-1] - him.pos).length
        if gap < want:
            away = him.pos - ship.point(ship.centre)
            away.z = 0
            away = away.normalized() if away.length > 0.3 else ship.nose.copy()
            him.pos += away * (want - gap)
            him.pos.z = him.floor
            notes.append("Your traveller starts further back, to have room to %s" % go["do"])
    t = begun = 0
    low = None         # sitting or lying down: which move
    begun_to = (None, 0.0)
    cams, guess = cams or {}, cam_at      # where the camera really is at a step, once the shots are known
    for k, st in enumerate(steps):
        do, who = st["do"], st["who"]
        actor = ship if who == "ship" else him
        cam_at = cams.get(k, guess)
        if actor is None:
            notes.append("“%s” was left out: %s" % (st["say"], "add a ship first (Import, Backdrops)" if who == "ship" else "import your traveller first"))
            continue
        if do in ("board", "exit") and ship is None or st.get("to") == "ship" and ship is None:
            notes.append("“%s” was left out: add a ship first (Import, Backdrops)" % st["say"])
            continue
        if who == "him" and aboard and do != "exit":
            if do == "wait":
                pass
            elif do != "board":
                notes.append("“%s” was left out: your traveller is inside the ship then (add “gets out”)" % st["say"])
                continue
        start = max(begun if st.get("with") and done else t, actor.now)
        actor.hold(until=start)
        secs, quick = st.get("secs"), 1.35 if st.get("fast") else 0.7 if st.get("slow") else 1.0
        later = next((s["do"] for s in steps[k + 1:] if s["who"] == "ship"), None)
        if who == "him":
            him.style, him.sprint = st.get("style"), do == "run" and bool(st.get("sprint") or st.get("fast"))
            if him.real and him.sprint and st.get("fast"):
                quick = 1.0          # the game's sprint is the fast one
            stand = him.stand()
            move = st.get("move") or (FILM_POSE_MOVES.get(st.get("pose")) if not st.get("change") else None)
            if do in ("pose", "move") and move and (not him.real or him.clip(FILM_MOVES[move][3]) is None):
                pose = FILM_MOVES[move][5]
                if do == "move" and not pose:
                    notes.append("“%s” was left out: it's one of the game's own moves, and they come from DryDock" % st["say"])
                    continue
                do, move, st = "pose", None, {**st, "pose": pose}
            elif do == "pose" and move:
                st = {**st, "do": "move", "move": move}
            if low and not (do == "wait" and not st.get("up") or do == "pose" and move == low or do == "move" and move == low):
                him.up_again()        # they were on the ground
                low = None
            elif do != "wait":
                low = None
            # what they do right after this, so one move grows into the next instead of stopping in between
            after = steps[k + 1] if k + 1 < len(steps) and steps[k + 1]["who"] == "him" and not steps[k + 1].get("with") else None
            then = after["do"] if after else None
            into = him.ready(after["pose"]) if then == "pose" and not (him.real and after["pose"] in FILM_POSE_MOVES) else him.aiming() if then in ("fire", "aim") and not after.get("to") else None

            def heading(x):
                """The heading a Turn (or a shot at something) takes from here."""
                to = x.get("to")
                y = {"left": him.yaw + math.pi / 2, "right": him.yaw - math.pi / 2, "back": him.yaw + math.pi}.get(to)
                if y is None:
                    c = ship.point(ship.seat) if to == "ship" and ship is not None else cams.get(steps.index(x), guess)
                    y = him.yaw_to(c - him.pos if to != "away" else him.pos - c)
                return y
            turning = then == "face" or (then in ("fire", "aim") and after.get("to"))
            if do in ("run", "walk"):
                to = st.get("to")
                if to == "ship":
                    if ship.up_there:
                        notes.append("“%s”: the ship is in the air then, so your traveller goes to its place on the ground" % st["say"])
                    pts, outward, _tall = film_path(him, ship)
                    him.goto(pts, do, quick, lead=him.yaw_to(-outward), moving=not st.get("rest"))
                    him.turn(him.yaw_to(-outward), into=into, rolling=True)
                else:
                    if to == "camera":
                        way = cam_at - him.pos
                    elif to == "away":
                        way = him.pos - cam_at
                    else:
                        way = him.facing()
                    way.z = 0
                    way = way.normalized() if way.length > 0.1 else him.facing()
                    far = st.get("metres") or (him.pace(do)[0] * quick * secs if secs else 8.0 if do == "run" else 4.0)
                    end = him.pos + way * far
                    if ship is not None and not ship.up_there:       # not into the hull
                        rel = end - ship.point(ship.centre)
                        a, b = rel.dot(ship.nose), rel.dot(ship.side)
                        if abs(a) < ship.long / 2 + 0.5 and abs(b) < ship.wide / 2 + 0.5:
                            end += ship.side * ((ship.wide / 2 + 1.5) * (1 if b >= 0 else -1) - b)
                    here, him.pos = him.pos, end
                    was, him.yaw = him.yaw, him.yaw_to(end - here) if (end - here).length > 0.1 else him.yaw
                    lead = heading(after) if turning else None
                    him.pos, him.yaw = here, was
                    him.goto([end], do, quick, into, lead, moving=not st.get("rest"))
                    begun_to = (k + 1, lead) if lead is not None and after.get("to") in ("left", "right", "back") else (None, 0.0)
            elif do == "face":
                # a turn begun in the last step of a walk goes where it was going, not as far again from there
                him.turn(begun_to[1] if begun_to[0] == k else heading(st), into=into, rolling=bool(done) and done[-1]["do"] in ("run", "walk"))
                him.hold(secs or (0.12 if then and then != "wait" else 0.5))
            elif do in ("fire", "aim"):
                if st.get("to"):
                    him.turn(heading(st), into=him.aiming(), rolling=bool(done) and done[-1]["do"] in ("run", "walk"))
                if do == "fire":
                    him.fire(st.get("shots", 1), after is None)
                else:
                    him.change(him.aiming(), 0.4)
                    him.hold(secs or (0.5 if then == "fire" else 1.0))
            elif do == "holster":
                him.change(into or stand, 0.6)
                him.hold(0.2)
            elif do == "board":
                if not aboard:
                    if ship.up_there:
                        notes.append("“%s” was left out: the ship is in the air then" % st["say"])
                        continue
                    pts, outward, tall = film_path(him, ship)
                    if (pts[-1] - him.pos).length > 0.35:
                        him.goto(pts, "walk")
                        him.turn(him.yaw_to(-outward))
                    seat = ship.point(ship.seat)
                    if tall:          # lifted aboard, as a corvette's beam does
                        him.change(him.ready("ready:Hovering"), 0.5)
                        a, count = him.pos.copy(), him.n(max(1.6, (seat.z - him.floor) / 4.5))
                        top = V((seat.x, seat.y, seat.z)) - V((0, 0, him.tall * 0.5))
                        for i in range(count):
                            e = _ease((i + 1) / count)
                            him.pos = a.lerp(top, max(0.0, e * 1.25 - 0.25))
                            him.pos.z = a.z + (top.z - a.z) * min(1.0, e * 1.15)
                            him.show = i < count - 1
                            him.emit()
                        him.show = False
                    else:
                        him.spring()
                        him.arc(V((seat.x, seat.y, max(him.floor, seat.z - him.tall * 0.45))), 0.45, vanish=True)
                    him.show, aboard = False, True
                    him.body = stand
                    him.hold(0.5)
            elif do == "exit":
                if aboard:
                    if ship.up_there:
                        notes.append("“%s”: the ship is in the air then, so it's a long way down" % st["say"])
                    him.pos = ship.point(ship.seat)
                    pts, outward, tall = film_path(him, ship)
                    him.yaw = him.yaw_to(outward)
                    spot = pts[-1]
                    him.pos.z = max(him.floor, him.pos.z - him.tall * 0.45)
                    him.hold(0.4)
                    if tall:
                        a, count = him.pos.copy(), him.n(max(1.6, (a.z - him.floor) / 4.5))
                        him.body = him.ready("ready:Hovering")
                        for i in range(count):
                            e = _ease((i + 1) / count)
                            him.show = True
                            him.pos = a.lerp(spot, min(1.0, e * 1.25))
                            him.pos.z = a.z + (spot.z - a.z) * e
                            him.emit()
                        him.change(stand, 0.4)
                    else:
                        him.body = him.crouched(1.0)
                        him.arc(spot, 0.45, appear=True)
                        him.settle()
                    aboard, him.show = False, True
                    him.pos.z = him.floor
            elif do == "jump":
                n = 3 if "three" in st["say"] else 2 if "twice" in st["say"] else 1
                for _ in range(n):
                    him.spring()
                    to = him.pos + (him.facing() * 1.6 if st.get("to") or st.get("metres") else V((0, 0, 0)))
                    him.arc(to, 0.55 * him.size)
                    him.settle()
            elif do == "spin":
                y = him.yaw
                him.turn(y + 2 * math.pi, secs or 1.4)
            elif do == "wave":
                him.wave(secs, into, then in ("run", "walk", "face"))
            elif move and do in ("move", "pose"):
                him.play(move, secs, into)
                low = move if FILM_MOVES[move][4] in ("low", "down") else None
            elif do == "jetpack":
                him.jetpack(st.get("metres") or 9.0)
            elif do == "hover":
                a = him.ready("ready:Hovering")
                him.change(a, 0.8)
                him.hold(secs or 2.0)
            elif do == "fly":
                him.pos.z = max(him.pos.z, him.floor)
                him.change(him.crouched(1.0), 0.3)
                air, a, way = him.ready("ready:Flying"), him.pos.copy(), him.facing()
                start_body, count = him.body, him.n(secs or 3.0)
                for i in range(count):
                    e = (i + 1) / count
                    him.pos = a + way * (38 * e ** 2.4) + V((0, 0, 16 * e ** 1.5))
                    him.emit(_film_blend(start_body, air, _ease(e * 4)))
            elif do == "drop":
                high = him.pos.z - him.floor
                if high < 2:
                    if any(f[3] for f in him.frames):     # already seen on the ground: up first
                        him.spring()
                        a, count = him.pos.copy(), him.n(0.8)
                        air, body = him.ready("ready:Flying"), him.body
                        for i in range(count):
                            e = (i + 1) / count
                            him.pos.z = a.z + 9 * e * (2 - e)
                            him.emit(_film_blend(body, air, _ease(e * 2)))
                    else:
                        him.pos.z = him.floor + 11
                        him.body = him.ready("ready:Hovering")
                a, count = him.pos.copy(), him.n(math.sqrt(2 * (him.pos.z - him.floor) / 14.0))
                body, strike = him.body, him.ready("ready:Ground strike")
                if a.z - him.floor > 12:    # from a flight: back over the scene
                    a = him.home.translation.copy() + V((0, 0, 11))
                    count = him.n(math.sqrt(2 * 11 / 14.0))
                tumble, start_body = him.clip("fall") if him.real else None, body
                for i in range(count):
                    e = (i + 1) / count
                    if tumble is not None:
                        body = _film_blend(start_body, tumble.body(i / him.fps, True), _ease(i / max(1, him.n(0.3)))) if him.now > count else tumble.body(i / him.fps, True)
                    him.pos = V((a.x, a.y, a.z + (him.floor - a.z) * e * e))
                    him.emit(_film_blend(body, strike, _ease((e - 0.72) / 0.28)))
                sink = (strike[0], strike[1] + him.rise(-0.04))
                him.sharp(8)
                him.change(sink, 0.07)
                him.change(strike, 0.22)
                him.hold(secs or 1.1)
            elif do == "pose":
                body = him.ready(st["pose"])
                if not him.frames and not st.get("with"):
                    him.body = body           # it opens in this pose
                else:
                    him.change(body, st.get("change") or (0.55 / quick))
                him.hold(secs or 1.3)
            elif do == "wait":
                if him.show and him.body is not stand and not low and him.body is not him.playing[0]:
                    him.change(stand, 0.3)
                him.hold(secs or (0.35 if st.get("brief") else 1.2))
        else:
            if do == "takeoff":
                if not ship.up_there:
                    ship.hold(0.35)
                    ship.lift(2.2 / quick)
                if later not in ("hover", "circle", "spin", "fly", "land"):
                    ship.hover(0.25)
                    ship.leave()
            elif do == "fly":
                if not ship.up_there:
                    ship.hold(0.2)
                    ship.lift(2.0 / quick)
                ship.leave()
            elif do == "land":
                if not ship.frames or ship.off.xy.length > ship.long * 3 or ship.off.z > ship.long * 3:
                    ship.arrive()
                elif ship.up_there:
                    ship.down()
                ship.hold(0.4)
            elif do == "flyby":
                if not ship.frames or ship.off.xy.length > ship.long * 3 or not any(f[0].length < ship.long for f in ship.frames):
                    ship.past(secs or 3.6 / quick)
                else:
                    if not ship.up_there:
                        ship.lift(2.0 / quick)
                    ship.leave()
            elif do == "hover":
                if not ship.up_there:
                    ship.lift(2.0 / quick)
                ship.hover(secs or 2.5)
            elif do == "circle":
                if not ship.up_there:
                    ship.lift(2.0 / quick)
                ship.circle(secs or 7.0 / quick)
            elif do == "spin":
                ship.spin(secs or 6.0 / quick)
            elif do == "wait":
                ship.hold(secs or 1.2)
        if actor.now <= start:
            continue
        begun, t = start, max(t, actor.now)
        done.append({**st, "a": start, "b": actor.now - 1, "k": k})
    return done, notes


# ---- the camera
def film_camera(scene, steps, him, ship, how, total, fps):
    """Where the camera is, what it looks at and its lens, for every frame. FILM: a shot for each part of the story;
    WIDE: one place, turning to follow."""
    import mathutils
    V = mathutils.Vector
    up = V((0, 0, 1))

    def man(f):
        _b, p, y, show = him.frames[f]
        return p, mathutils.Matrix.Rotation(y, 3, "Z") @ him.fwd, show

    def craft(f):
        return ship.point(ship.centre, f)

    ground = him.floor if him is not None else ship.floor
    chest = up * (him.tall * 0.62 if him is not None else 1.0)

    def clear(p, target):
        """Not inside the ship, where it stands."""
        if ship is None:
            return p
        rel = p - ship.centre
        a, b = rel.dot(ship.nose), rel.dot(ship.side)
        if abs(a) < ship.long / 2 + 0.8 and abs(b) < ship.wide / 2 + 0.8 and p.z < ship.hi.z + 0.5:
            away = (target - ship.centre)
            away.z = 0
            s = 1 if away.dot(ship.side) >= 0 else -1
            return p + ship.side * (s * (ship.wide / 2 + 2.0) - b)
        return p

    out = []
    if how == "WIDE":
        pts = []
        if him is not None:
            pts += [man(f)[0] for f in range(0, total, max(1, fps // 2)) if man(f)[2] and man(f)[0].z < ground + 4]
        if ship is not None:
            pts += [ship.centre + ship.nose * ship.long / 2, ship.centre - ship.nose * ship.long / 2]
        mid = sum(pts, V((0, 0, 0))) / max(1, len(pts))
        reach = max([(p - mid).length for p in pts] + [2.0])
        line = (pts[0] - mid) if him is not None and ship is not None else (ship.nose if ship is not None else him.fwd)
        line.z = 0
        across = (line.normalized().cross(up) * 0.9 + line.normalized() * 0.45) if line.length > 0.1 else V((0.5, -1, 0))
        if him is not None and ship is not None:      # on the side of the ship they get in at, or the hull hides them
            by = min((man(f)[0] for f in range(total) if man(f)[2]), key=lambda p: (p - ship.seat).xy.length, default=None)
            if by is not None and abs((by - ship.seat).dot(ship.side)) > 0.3:
                out_way = ship.side * (1 if (by - ship.seat).dot(ship.side) > 0 else -1)
                across = out_way * 0.9 + ship.nose * 0.45
        base = mid + across.normalized() * (reach * 1.7 + 3)
        base.z = ground + max(1.7, reach * 0.22)
        shots = [(0, total, "wide", [])]
    else:
        # a new shot only when the story moves on: the ship takes over, they get in or out, or set off another way. What
        # they do where they came to rest (stop, turn, wave, fire) stays in the shot that followed them there
        shots = []
        for s in sorted(steps, key=lambda s: s["a"]):
            do, who = s["do"], s["who"]
            kind = {"run": "track", "walk": "track", "board": "board", "exit": "board", "drop": "low", "fly": "low"}.get(do, "front") if who == "him" else \
                {"land": "arrive", "flyby": "arrive"}.get(do, "ship")
            if do == "walk" and s.get("to") == "camera":
                kind = "front"
            last = shots[-1] if shots else None
            stays = who == "him" and do not in ("run", "walk", "board", "exit", "drop", "fly")
            onward = False
            if last and kind == last[2] == "track":          # the same way on: the same shot
                d0, d1 = (man(last[3][-1]["b"])[0] - man(last[3][-1]["a"])[0]), man(s["b"])[0] - man(s["a"])[0]
                onward = d0.length > 0.3 and d1.length > 0.3 and d0.normalized().dot(d1.normalized()) > 0.6
            if last and s["a"] < last[1] - 2:        # two at once: both in one picture
                shots[-1] = (last[0], max(last[1], s["b"] + 1), "both", last[3] + [s])
            elif last and (do == "wait" or onward or (stays and last[2] in ("track", "front", "low") and last[3][-1]["who"] == "him") or (last[2] == kind and kind != "track")):
                shots[-1] = (last[0], s["b"] + 1, last[2], last[3] + [s])
            else:
                shots.append((s["a"], s["b"] + 1, kind, [s]))
        shots = [(a if i else 0, shots[i + 1][0] if i + 1 < len(shots) else total, k, s) for i, (a, b, k, s) in enumerate(shots)] or [(0, total, "front", [])]
    for a, b, kind, group in shots:
        st = group[0] if group else None
        b = max(b, a + 1)
        mid = min(total - 1, (a + b) // 2)
        lens, place, look = 35.0, None, None
        # what takes the whole body is shown from head to toe
        big = any(x["do"] in ("jump", "jetpack") or x.get("move") in ("dance", "groove", "cheer", "sit", "despair", "faint", "help", "laugh") for x in group)
        if kind in ("ship", "arrive", "both") and ship is None:
            kind = "front"
        if kind in ("track", "front", "low", "board") and him is None:
            kind = "ship"
        if kind == "wide":
            lens = 30.0
            place = lambda f: base

            def look(f):
                h = man(f) if him is not None else None
                acting = [s for s in steps if s["a"] <= f <= s["b"]]
                if ship is not None and (h is None or not h[2] or any(s["who"] == "ship" for s in acting)):
                    return craft(f)
                return h[0] + chest
        elif kind == "track":
            going = [x for x in group if x["do"] in ("run", "walk", "jetpack")]
            rest = [x for x in group if x["a"] > going[-1]["b"]]
            stop = min(b - 1, going[-1]["b"])         # they walk until here; what follows happens on the spot
            p0, p1 = man(a)[0], man(stop)[0]
            way = (p1 - p0)
            way.z = 0
            way = way.normalized() if way.length > 0.2 else man(mid)[1]
            side = way.cross(up)
            if going[0].get("cross") == "right":
                side = -side
            elif not going[0].get("cross") and ship is not None and (ship.centre - p0).dot(side) > 0:
                side = -side
            # alongside and a little ahead at first; on the way to the ship they run past, towards it
            past = 5.0 if going[-1].get("to") == "ship" and not rest else 1.4
            at_ = lambda f: _ease((f - a) / max(1, stop - a))
            beside = lambda f: clear(man(f)[0] + side * 4.0 + way * (2.2 - past * at_(f)) + up * 1.25, man(f)[0])
            end = beside(stop)
            turned = any(x.get("to") == "camera" for x in rest)
            show = next((x for x in rest if x["do"] in ("pose", "wave", "move")), None) if not turned else None

            def place(f):
                if f <= stop:
                    return beside(f)
                if show is not None:        # round to where the pose can be seen
                    fw = man(show["b"])[1]
                    c, q = p1 + up * 1.25, (fw + fw.cross(up) * 0.45 * (1 if fw.cross(up).dot(side) >= 0 else -1)).normalized()
                    d, e = (end - c).to_2d(), _ease((f - stop) / (fps * 1.5))
                    a0 = math.atan2(d.y, d.x)
                    turn = (math.atan2(q.y, q.x) - a0 + math.pi) % (2 * math.pi) - math.pi
                    r = d.length + ((5.2 if big else 4.0) - d.length) * e
                    return clear(c + V((math.cos(a0 + turn * e), math.sin(a0 + turn * e), 0)) * r, p1)
                if big:
                    c = p1 + up * 1.15
                    return end.lerp(clear(c + (end - c).normalized() * 5.2, p1), _ease((f - stop) / (fps * 1.6)))
                return end.lerp(p1 + chest, 0.16 * _ease((f - stop) / max(1, b - stop)))
            look = lambda f: man(f)[0] + chest * (1 - (0.14 * _ease((f - stop) / (fps * 1.6)) if big else 0.0)) + way * 0.8 * (at_(f) if past > 2 else 0.0)
        elif kind == "board":
            seat = ship.point(ship.seat, mid)
            spot = man(a)[0] if st and st["do"] == "board" else man(b - 1)[0]
            spot = V((spot.x, spot.y, ground))
            out_way = spot - V((seat.x, seat.y, ground))
            out_way = out_way.normalized() if out_way.length > 0.2 else ship.side
            size = max(4.2, (seat.z - ground) * 1.5 + 2.6, min(ship.long * 0.42, 14.0))
            c = spot + (out_way * 0.75 + ship.nose * 0.75).normalized() * size
            c.z = ground + 1.5
            aim_at = (spot + chest).lerp(seat, 0.5)
            place = lambda f: c
            look = lambda f: aim_at
        elif kind == "low":
            p = man(b - 1 if st and st["do"] == "drop" else a)[0]
            fw = man(a)[1]
            c = clear(V((p.x, p.y, ground)) + fw * 4.6 + fw.cross(up) * 1.8 + up * 0.55, p)
            place = lambda f: c
            look = lambda f: man(f)[0] + chest * 0.9
        elif kind == "front":
            p, fw, _s = man(b - 1)
            c = clear(p + fw * (3.6 + him.tall * 0.5) + fw.cross(up) * 1.5 + up * 1.45, p)
            lens = 32.0 if big else 45.0
            place = lambda f: c.lerp(p + chest, 0.07 * (f - a) / max(1, b - a))
            look = lambda f: man(f)[0] + chest * (0.86 if big else 1.0)
        elif kind == "both":
            p = man(a)[0] if him is not None and man(a)[2] else V((ship.centre.x, ship.centre.y, ground)) + ship.nose * ship.long
            away = p - ship.centre
            away.z = 0
            away = away.normalized() if away.length > 0.3 else ship.nose
            c = clear(p + away * 5.2 + away.cross(up) * 2.4 + up * 1.15, p)
            lens = 26.0

            def look(f):
                # the traveller stays low in the picture, the ship above them while it's near
                q = craft(f)
                near = max(0.0, 1 - (q - c).length / (ship.long * 7))
                # once it goes over the camera it is let go: the traveller is never lost for an empty sky
                ahead = (q - c).normalized().dot((p + chest - c).normalized())
                him_at = man(f)[0] + chest * 1.2
                to, ship_way = (him_at - c).normalized(), (q - c).normalized()
                turn = min(to.angle(ship_way), math.radians(15)) if to.angle(ship_way) > 1e-3 else 0.0
                return c + to.slerp(ship_way, turn / max(1e-3, to.angle(ship_way)) * _ease(near * 2) * _ease((ahead - 0.45) / 0.35)) * 10
            place = lambda f: c
        else:
            s = 1.0
            if him is not None:
                s = 1.0 if (him.frames[a][1] - ship.centre).dot(ship.side) >= 0 else -1.0
            r = max(ship.long, ship.wide * 0.8)
            c = ship.centre + ship.nose * r * (0.95 if kind == "ship" else 0.55) + ship.side * s * r * 1.0
            c.z = ground + max(1.1, ship.high * 0.28)
            lens = 30.0
            place = lambda f: c
            look = craft
        prev = None
        for f in range(a, min(b, total)):
            p, q = place(f), look(f)
            if prev is not None:          # a hand on the tripod: it follows a little late
                k = 1 - math.exp(-(9.0 if kind != "track" else 12.0) / fps)
                p, q = (prev[0].lerp(p, k) if kind == "track" else p), prev[1].lerp(q, k)
            prev = (p.copy(), q.copy())
            p = p.copy()
            p.z = max(p.z, ground + 0.4)
            out.append((p, q, lens, f == a))
    while len(out) < total:
        out.append(out[-1])
    return out[:total], [s[0] for s in shots]


# ---- the place
def film_world(scene, key, centre, floor, flat, far, seed=7):
    """A ground with hills in the distance, rocks, a sky, a sun and a planet in it. All tagged, so Clear takes it away."""
    import numpy as np
    label, _rx, low, high, horizon, top, sun_c, sun_e, hill, rock_c, planet_c = FILM_PLACES[key]
    rng = np.random.default_rng(seed)
    coll = bpy.data.collections.new("Harmonious film set")
    coll[FILM_TAG] = 1
    scene.collection.children.link(coll)

    def keep(o):
        o[FILM_TAG] = 1
        coll.objects.link(o)
        return o

    def material(name, build):
        m = bpy.data.materials.new(name)
        m[FILM_TAG] = 1
        m.use_nodes = True
        build(m.node_tree, m.node_tree.nodes.get("Principled BSDF"), m.node_tree.nodes.get("Material Output"))
        return m

    def haze(nt, shader, outp):
        """Far ground fades into the sky's edge (a world fog would be slow)."""
        cam, rng_, emi, mix = nt.nodes.new("ShaderNodeCameraData"), nt.nodes.new("ShaderNodeMapRange"), nt.nodes.new("ShaderNodeEmission"), nt.nodes.new("ShaderNodeMixShader")
        rng_.inputs["From Min"].default_value, rng_.inputs["From Max"].default_value = far * 0.06, far * 0.85
        rng_.inputs["To Max"].default_value = 0.0 if key == "MOON" else 0.96
        emi.inputs[0].default_value = (*horizon, 1)
        nt.links.new(cam.outputs["View Distance"], rng_.inputs["Value"])
        nt.links.new(rng_.outputs[0], mix.inputs[0])
        nt.links.new(shader.outputs[0], mix.inputs[1])
        nt.links.new(emi.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], outp.inputs["Surface"])

    def ground(nt, bsdf, outp):
        tc, noise, ramp, fine, bump = (nt.nodes.new(t) for t in ("ShaderNodeTexCoord", "ShaderNodeTexNoise", "ShaderNodeValToRGB", "ShaderNodeTexNoise", "ShaderNodeBump"))
        noise.inputs["Scale"].default_value, noise.inputs["Detail"].default_value = 0.11, 8
        fine.inputs["Scale"].default_value, fine.inputs["Detail"].default_value = 2.2, 6
        ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = 0.35, 0.66
        ramp.color_ramp.elements[0].color, ramp.color_ramp.elements[1].color = (*low, 1), (*high, 1)
        bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = 0.45, 0.12
        for n in (noise, fine):
            nt.links.new(tc.outputs["Object"], n.inputs["Vector"])
        nt.links.new(noise.outputs[0], ramp.inputs[0])
        nt.links.new(ramp.outputs[0], bsdf.inputs["Base Color"])
        nt.links.new(fine.outputs[0], bump.inputs["Height"])
        nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])
        bsdf.inputs["Roughness"].default_value = 0.45 if key == "FROZEN" else 0.95
        haze(nt, bsdf, outp)

    # rings of points, close together near the scene
    rings, spokes = 110, 160
    r = np.concatenate([[0.0], np.geomspace(1.5, far, rings)])
    a = np.linspace(0, 2 * np.pi, spokes, endpoint=False)
    R, A = np.meshgrid(r[1:], a, indexing="ij")
    X, Y = R * np.cos(A), R * np.sin(A)
    Z = np.zeros_like(X)
    for octave in range(5):
        for _ in range(3):
            th, ph, wl = rng.uniform(0, 2 * np.pi), rng.uniform(0, 2 * np.pi), far / (2.2 * 1.9 ** octave) * rng.uniform(0.8, 1.2)
            Z += np.abs(np.sin((X * np.cos(th) + Y * np.sin(th)) / wl * 2 * np.pi / 2 + ph)) * 0.5 ** octave
    Z = (Z - Z.min()) / (Z.max() - Z.min())
    if key == "MOON":
        for _ in range(26):
            q, d, w = rng.uniform(0, 2 * np.pi), rng.uniform(flat * 1.3, far * 0.7), rng.uniform(8, far * 0.05)
            D = np.hypot(X - d * np.cos(q), Y - d * np.sin(q)) / w
            Z += (np.exp(-((D - 1) ** 2) * 10) * 0.10 - np.exp(-(D ** 2) * 2.5) * 0.12)
    away = np.clip((R - flat) / (far * 0.35), 0, 1)
    Z = Z * away ** 1.5 * far * 0.11 * hill - 0.002
    co = np.vstack([[0, 0, -0.002], np.column_stack([X.ravel(), Y.ravel(), Z.ravel()])])
    faces = [(0, 1 + j, 1 + (j + 1) % spokes) for j in range(spokes)]
    faces += [(1 + i * spokes + j, 1 + (i + 1) * spokes + j, 1 + (i + 1) * spokes + (j + 1) % spokes, 1 + i * spokes + (j + 1) % spokes) for i in range(rings - 1) for j in range(spokes)]
    me = bpy.data.meshes.new("Film ground")
    me.from_pydata(co.tolist(), [], faces)
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    me.materials.append(material("Film ground", ground))
    o = keep(bpy.data.objects.new("Film ground", me))
    o.location = (centre.x, centre.y, floor)

    # rocks: pebbles near (they show the speed), boulders further out; three shapes shared by all
    def stone(nt, bsdf, outp):
        bsdf.inputs["Base Color"].default_value, bsdf.inputs["Roughness"].default_value = (*rock_c, 1), 0.9
        haze(nt, bsdf, outp)
    mat, shapes = material("Film rock", stone), []
    import bmesh
    for i in range(3):
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1.0)
        d = rng.normal(size=(7, 3))
        d /= np.linalg.norm(d, axis=1)[:, None]
        for v in bm.verts:
            n = np.array(v.co)
            v.co *= float(1 - sum(max(0.0, float(n @ k) - 0.62) * 0.9 for k in d))
            v.co.z *= 0.72
        rm = bpy.data.meshes.new("Film rock %d" % (i + 1))
        bm.to_mesh(rm)
        bm.free()
        rm.materials.append(mat)
        shapes.append(rm)
    for i in range(190):
        small = i < 120
        d, q = (rng.uniform(1.5, flat * 1.2) if small else flat * 1.15 + (far * 0.35) * rng.uniform(0, 1) ** 2), rng.uniform(0, 2 * np.pi)
        s = float(rng.uniform(0.02, 0.085) if small else rng.uniform(0.4, 3.2) * (1 + d / far * 4))
        x, y = d * math.cos(q), d * math.sin(q)
        ri = min(rings - 1, int(np.searchsorted(r[1:], d)))
        z = 0.0 if small else float(Z[ri, int(q / (2 * np.pi) * spokes) % spokes])
        k = keep(bpy.data.objects.new("Film rock", shapes[i % 3]))
        k.location = (centre.x + x, centre.y + y, floor + z + s * 0.2)
        k.scale = (s * float(rng.uniform(0.8, 1.3)), s, s * float(rng.uniform(0.7, 1.2)))
        k.rotation_euler = (0, 0, float(rng.uniform(0, 6.28)))

    # the sun, the sky and a planet in it
    sun = bpy.data.lights.new("Film sun", "SUN")
    sun.color, sun.energy, sun.angle = sun_c, sun_e, math.radians(1.2)
    so = keep(bpy.data.objects.new("Film sun", sun))
    so.rotation_euler = (math.radians(52), 0, math.radians(38))
    w = bpy.data.worlds.new("Harmonious film sky")
    w[FILM_TAG] = 1
    w.use_nodes = True
    nt = w.node_tree
    bg = nt.nodes.get("Background")
    tc, sep, ramp = nt.nodes.new("ShaderNodeTexCoord"), nt.nodes.new("ShaderNodeSeparateXYZ"), nt.nodes.new("ShaderNodeValToRGB")
    nt.links.new(tc.outputs["Generated"], sep.inputs[0])
    nt.links.new(sep.outputs["Z"], ramp.inputs[0])
    ramp.color_ramp.elements[0].color, ramp.color_ramp.elements[1].color = (*horizon, 1), (*top, 1)
    ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = 0.0, 0.55
    sky = ramp.outputs[0]
    if key == "MOON":
        star, cut, add = nt.nodes.new("ShaderNodeTexVoronoi"), nt.nodes.new("ShaderNodeMapRange"), nt.nodes.new("ShaderNodeVectorMath")
        star.inputs["Scale"].default_value = 150
        cut.inputs["From Min"].default_value, cut.inputs["From Max"].default_value = 0.10, 0.0
        cut.inputs["To Min"].default_value, cut.inputs["To Max"].default_value = 0.0, 2.2
        add.operation = "ADD"
        nt.links.new(tc.outputs["Generated"], star.inputs["Vector"])
        nt.links.new(star.outputs["Distance"], cut.inputs["Value"])
        nt.links.new(sky, add.inputs[0])
        nt.links.new(cut.outputs[0], add.inputs[1])
        sky = add.outputs[0]
    nt.links.new(sky, bg.inputs[0])
    bg.inputs[1].default_value = 1.0 if key != "MOON" else 1.0
    scene.world = w

    def globe(nt, bsdf, outp):
        # lit by its own shader, so the haze and the scene's sun don't matter: bright on the sun's side, sky on the other
        geo, dot, mr, mix, emi = (nt.nodes.new(t) for t in ("ShaderNodeNewGeometry", "ShaderNodeVectorMath", "ShaderNodeMapRange", "ShaderNodeMixShader", "ShaderNodeEmission"))
        clear_ = nt.nodes.new("ShaderNodeBsdfTransparent")
        dot.operation = "DOT_PRODUCT"
        import mathutils
        dot.inputs[1].default_value = mathutils.Euler(so.rotation_euler).to_matrix() @ mathutils.Vector((0, 0, 1))
        mr.inputs["From Min"].default_value, mr.inputs["From Max"].default_value = -0.15, 0.9
        mr.inputs["To Max"].default_value = 0.62 if key != "MOON" else 1.0
        emi.inputs[0].default_value = (*planet_c, 1)
        nt.links.new(geo.outputs["Normal"], dot.inputs[0])
        nt.links.new(dot.outputs["Value"], mr.inputs["Value"])
        nt.links.new(mr.outputs[0], mix.inputs[0])
        nt.links.new(clear_.outputs[0], mix.inputs[1])
        nt.links.new(emi.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], outp.inputs["Surface"])
    pm = bpy.data.meshes.new("Film planet")
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=64, v_segments=32, radius=1.0)
    bm.to_mesh(pm)
    bm.free()
    pm.polygons.foreach_set("use_smooth", [True] * len(pm.polygons))
    g = material("Film planet", globe)
    if hasattr(g, "surface_render_method"):
        g.surface_render_method = "BLENDED"
    if hasattr(g, "use_backface_culling"):
        g.use_backface_culling = True
    pm.materials.append(g)
    p = keep(bpy.data.objects.new("Film planet", pm))
    p.scale = (far * 0.17,) * 3
    p.visible_shadow = False
    return coll, p


def film_set(scene):
    """The collection everything made for the film sits in."""
    coll = next((c for c in bpy.data.collections if c.get(FILM_TAG)), None)
    if coll is None:
        coll = bpy.data.collections.new("Harmonious film set")
        coll[FILM_TAG] = 1
        scene.collection.children.link(coll)
    return coll


# ---- firing the multi-tool
def film_arm(context, arm, steps):
    """Someone who is to fire needs something to fire: the multi-tool picked in the Multi-tool panel goes in their hand.
    Returns what to tell them."""
    if arm is None or held_tools(arm) or not any(s["do"] in ("fire", "aim") for s in steps):
        return []
    if LINK.get("tools"):
        try:
            if bpy.ops.harmonious.hold_tool() == {"FINISHED"}:
                return ["The multi-tool picked in the Multi-tool panel was put in your traveller's hand"]
        except RuntimeError:
            pass
    return ["Your traveller has no multi-tool in hand, so they fire with a finger: open your save in DryDock, pick one in the Multi-tool panel and press Hold it, then make this again"]


def film_shots(scene, him, start, total, fps):
    """A flash, a light and a bolt for every shot, at the muzzle as it really is in that frame."""
    import bmesh
    import mathutils
    V = mathutils.Vector
    coll, frames = film_set(scene), [start + i for i in range(total)]

    def glow(name, colour, power):
        m = bpy.data.materials.new(name)
        m[FILM_TAG] = 1
        m.use_nodes = True
        nt = m.node_tree
        emi = nt.nodes.new("ShaderNodeEmission")
        emi.inputs[0].default_value, emi.inputs[1].default_value = (*colour, 1), power
        nt.links.new(emi.outputs[0], nt.nodes.get("Material Output").inputs["Surface"])
        return m

    def thing(name, build, m):
        me, bm = bpy.data.meshes.new(name), bmesh.new()
        build(bm)
        bm.to_mesh(me)
        bm.free()
        me.materials.append(m)
        o = bpy.data.objects.new(name, me)
        o[FILM_TAG] = 1
        o.rotation_mode = "QUATERNION"
        o.visible_shadow = False
        coll.objects.link(o)
        return o

    def star(bm):
        """Spikes to the sides and a long one ahead (+Z), round a core."""
        bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.32)
        for i in range(8):
            a = i * math.pi / 4
            way = V((math.cos(a), math.sin(a), 0.45)).normalized() if i % 2 else V((math.cos(a), math.sin(a), 0.1)).normalized()
            M = mathutils.Matrix.Translation(way * 0.45) @ way.to_track_quat("Z", "Y").to_matrix().to_4x4()
            bmesh.ops.create_cone(bm, segments=6, radius1=0.13, radius2=0, depth=0.9 if i % 2 == 0 else 0.6, matrix=M)
        bmesh.ops.create_cone(bm, segments=8, radius1=0.2, radius2=0, depth=1.7, matrix=mathutils.Matrix.Translation((0, 0, 0.85)))

    def streak(bm):
        bmesh.ops.create_uvsphere(bm, u_segments=10, v_segments=8, radius=1)
        for v in bm.verts:
            v.co = (v.co.x * 0.022, v.co.y * 0.022, v.co.z * 0.42)
    flash = thing("Film flash", star, glow("Film flash", (0.35, 0.90, 1.0), 5))
    bolt = thing("Film bolt", streak, glow("Film bolt", (0.20, 0.80, 1.0), 8))
    data = bpy.data.lights.new("Film flash light", "POINT")
    data.color, data.shadow_soft_size = (0.45, 0.9, 1.0), 0.06
    lamp = bpy.data.objects.new("Film flash light", data)
    lamp[FILM_TAG] = 1
    coll.objects.link(lamp)
    k = him.size
    size, spot, turn = [0.0] * total, [V((0, 0, 0))] * total, [mathutils.Quaternion()] * total
    fly, away, power = [0.0] * total, [V((0, 0, 0))] * total, [0.0] * total
    for n, f in enumerate(him.shots):
        scene.frame_set(start + f - 1 if f else start)       # level, before the kick
        bpy.context.view_layer.update()
        tip, way = him.barrel()
        cam = scene.camera.matrix_world.translation if scene.camera is not None else tip - way
        at_camera = way.angle((cam - tip).normalized()) < 0.35 if (cam - tip).length > 0.1 else False
        long, q = max(2, int(round(fps * 0.11))), way.to_track_quat("Z", "Y")
        q = q @ mathutils.Quaternion((0, 0, 1), n * 2.1)
        for i in range(long):
            if f + i < total:
                size[f + i], spot[f + i], turn[f + i] = (0.24, 0.19, 0.11, 0.06)[min(i, 3)] * k, tip + way * 0.04, q
                power[f + i] = (110, 60, 22, 6)[min(i, 3)]
        nxt = him.shots[n + 1] if n + 1 < len(him.shots) else total
        for i in range(0 if at_camera else int(fps * 0.5)):     # straight at the camera it would only fill the picture
            if f + i < min(nxt, total):
                fly[f + i], away[f + i] = 1.0, tip + way * (0.6 + 55.0 * i / fps)
                if not size[f + i]:
                    turn[f + i] = q
    for o, big, where in ((flash, size, spot), (bolt, fly, away)):
        for i in range(3):
            _film_curve(o, "location", i, frames, [v[i] for v in where], 0)
            _film_curve(o, "scale", i, frames, [max(v, 0.001) for v in big], 0)
        for i in range(4):
            _film_curve(o, "rotation_quaternion", i, frames, [v[i] for v in turn], 0)
        for path in ("hide_render", "hide_viewport"):
            _film_curve(o, path, -1, frames, [0.0 if v else 1.0 for v in big], 0)
    for i in range(3):
        _film_curve(lamp, "location", i, frames, [v[i] for v in spot], 0)
    _film_curve(data, "energy", -1, frames, power, 0)


# ---- keyframes
def _film_curve(owner, path, index, frames, values, kind=1):
    """One channel written at once (kind: 0 steps, 1 straight lines). Blender 4.4+ keeps channels per owner."""
    ad = owner.animation_data or owner.animation_data_create()
    if ad.action is None:
        ad.action = bpy.data.actions.new("Harmonious film: " + owner.name)
        ad.action[FILM_TAG] = 1
    act = ad.action
    if hasattr(act, "fcurve_ensure_for_datablock"):
        fc = act.fcurve_ensure_for_datablock(owner, path, index=index)
    else:
        fc = act.fcurves.find(path, index=index) or act.fcurves.new(path, index=index)
    pts = fc.keyframe_points
    pts.clear()
    # a value that stays the same needs its ends only
    keep = [i for i in range(len(values)) if i in (0, len(values) - 1) or values[i] != values[i - 1] or values[i] != values[i + 1]]
    pts.add(len(keep))
    flat = [0.0] * (2 * len(keep))
    for j, i in enumerate(keep):
        flat[2 * j], flat[2 * j + 1] = frames[i], values[i]
    pts.foreach_set("co", flat)
    pts.foreach_set("interpolation", [kind] * len(keep))
    fc.update()


def _film_place(o, frames, mats):
    """An object's way through the world as its own location and turn."""
    back = o.matrix_parent_inverse.inverted() @ o.parent.matrix_world.inverted() if o.parent is not None else None
    locs, rots, prev = [], [], None
    for m in mats:
        m = back @ m if back is not None else m
        locs.append(m.to_translation())
        if o.rotation_mode in ("QUATERNION", "AXIS_ANGLE"):
            q = m.to_quaternion()
            if prev is not None and q.dot(prev) < 0:
                q.negate()
        else:
            q = m.to_euler(o.rotation_mode, prev) if prev is not None else m.to_euler(o.rotation_mode)
        prev = q
        rots.append(q)
    if o.rotation_mode == "AXIS_ANGLE":
        o.rotation_mode = "QUATERNION"
    for i in range(3):
        _film_curve(o, "location", i, frames, [v[i] for v in locs])
    path = "rotation_quaternion" if o.rotation_mode == "QUATERNION" else "rotation_euler"
    for i in range(4 if path == "rotation_quaternion" else 3):
        _film_curve(o, path, i, frames, [v[i] for v in rots])


def film_write(him, ship, start):
    import mathutils
    if him is not None:
        arm, frames = him.arm, [start + i for i in range(him.now)]
        T, R = mathutils.Matrix.Translation, mathutils.Matrix.Rotation
        base = T(-him.home.translation) @ him.home
        _film_place(arm, frames, [T(p) @ R(y, 4, "Z") @ base for _b, p, y, _s in him.frames])
        none = mathutils.Quaternion()
        moved = set().union(*(f[0][0].keys() for f in him.frames))
        for pb in arm.pose.bones:
            if is_handle(pb.name):
                continue
            head = 'pose.bones["%s"].' % bpy.utils.escape_identifier(pb.name)
            if pb.name + "@" in moved:
                at = [f[0][0].get(pb.name + "@", mathutils.Vector((0, 0, 0))) for f in him.frames]
                for i in range(3):
                    _film_curve(arm, head + "location", i, frames, [v[i] for v in at])
            if pb.name not in moved:
                continue
            qs = [f[0][0].get(pb.name, none) for f in him.frames]
            if pb.rotation_mode == "QUATERNION":
                out = [qs[0].copy()]
                for q in qs[1:]:
                    q = q.copy()
                    if q.dot(out[-1]) < 0:
                        q.negate()
                    out.append(q)
                path = "rotation_quaternion"
            else:
                out = [qs[0].to_euler(pb.rotation_mode)]
                for q in qs[1:]:
                    out.append(q.to_euler(pb.rotation_mode, out[-1]))
                path = "rotation_euler"
            for i in range(len(out[0])):
                _film_curve(arm, head + path, i, frames, [v[i] for v in out])
        if arm.pose.bones.get("ROOT") is not None:
            for i in range(3):
                _film_curve(arm, 'pose.bones["ROOT"].location', i, frames, [f[0][1][i] for f in him.frames])
        if not all(f[3] for f in him.frames):
            for o in film_body(arm):
                if o.hide_render:          # a piece they hid themselves stays hidden
                    continue
                for path in ("hide_render", "hide_viewport"):
                    _film_curve(o, path, -1, frames, [0.0 if f[3] else 1.0 for f in him.frames], 0)
    if ship is not None:
        frames = [start + i for i in range(ship.now)]
        _film_place(ship.empty, frames, [ship.place(*f[:4]) for f in ship.frames])
        if ship.gear and any(f[4] < 1 for f in ship.frames):
            for o in ship.gear:             # the landing gear folds up into the hull
                h = max(0.3, (o.matrix_world.to_3x3() @ mathutils.Vector(o.dimensions)).length * 0.5)
                up = (o.parent.matrix_world @ o.matrix_parent_inverse).to_3x3().inverted() @ mathutils.Vector((0, 0, min(h, ship.high * 0.5)))
                for i in range(3):
                    _film_curve(o, "location", i, frames, [ship.gear_home[o.name][i] + up[i] * (1 - f[4]) for f in ship.frames])
                for path in ("hide_render", "hide_viewport"):
                    _film_curve(o, path, -1, frames, [0.0 if f[4] > 0.04 else 1.0 for f in ship.frames], 0)


def film_body(arm):
    """Everything that is the traveller in a picture: the body's pieces and what is in their hands."""
    out = list(traveller_meshes(arm))
    for t in held_tools(arm):
        out += [o for o in [t] + list(t.children_recursive) if o.type == "MESH" and o not in out]
    return out


def film_info(scene):
    try:
        return json.loads(scene.get(FILM) or "{}")
    except ValueError:
        return {}


def film_sky(info):
    """The place's own sky in the 3D views: the material preview shows Blender's grey studio instead of it unless told to."""
    info["views"] = []
    for screen in bpy.data.screens:
        for i, area in enumerate(screen.areas):
            for space in area.spaces:
                if space.type != "VIEW_3D" or space.shading.type not in ("MATERIAL", "RENDERED"):
                    continue
                for k in (("use_scene_world", "use_scene_lights") if space.shading.type == "MATERIAL" else ("use_scene_world_render", "use_scene_lights_render")):
                    if not getattr(space.shading, k):
                        info["views"].append([screen.name, i, k])
                        setattr(space.shading, k, True)


def film_clear(scene):
    """Takes the animation, its camera and its place away and puts everything back where it was."""
    import mathutils
    info = film_info(scene)
    if not info:
        return False
    mat = lambda v: mathutils.Matrix([v[i * 4:i * 4 + 4] for i in range(4)])
    for o in list(bpy.data.objects):
        act = o.animation_data.action if o.animation_data else None
        if act is not None and act.get(FILM_TAG):
            o.animation_data_clear()
            hid = info.get("shown", {}).get(o.name)
            if hid is not None:
                o.hide_render, o.hide_viewport = False, False
    for a in [a for a in bpy.data.actions if a.get(FILM_TAG)]:
        bpy.data.actions.remove(a)
    for name, v in info.get("homes", {}).items():
        o = bpy.data.objects.get(name)
        if o is not None:
            o.matrix_world = mat(v)
    for name, v in info.get("gear", {}).items():
        o = bpy.data.objects.get(name)
        if o is not None:
            o.location = v
    for c in [c for c in bpy.data.collections if c.get(FILM_TAG)]:
        for o in list(c.objects):
            data = o.data
            bpy.data.objects.remove(o, do_unlink=True)
            if data is not None and data.users == 0:
                (bpy.data.meshes if isinstance(data, bpy.types.Mesh) else bpy.data.lights if isinstance(data, bpy.types.Light) else bpy.data.cameras).remove(data)
        bpy.data.collections.remove(c)
    for m in [m for m in bpy.data.materials if m.get(FILM_TAG)]:
        bpy.data.materials.remove(m)
    if "world" in info and (scene.world is None or scene.world.get(FILM_TAG)):
        scene.world = bpy.data.worlds.get(info["world"] or "")
    for w in [w for w in bpy.data.worlds if w.get(FILM_TAG)]:
        bpy.data.worlds.remove(w)
    if scene.camera is None or info.get("own_camera"):
        cam = bpy.data.objects.get(info.get("camera") or "")
        scene.camera = cam if cam is not None and cam.type == "CAMERA" else None
    lights = bpy.data.collections.get("Harmonious lights")
    if lights is not None and info.get("lights"):
        lights.hide_render = lights.hide_viewport = False
    for name, i, k in info.get("views", []):
        screen = bpy.data.screens.get(name)
        if screen is not None and i < len(screen.areas) and k in ("use_scene_world", "use_scene_lights", "use_scene_world_render", "use_scene_lights_render"):
            for space in screen.areas[i].spaces:
                if space.type == "VIEW_3D":
                    setattr(space.shading, k, False)
    for m in [m for m in scene.timeline_markers if m.name.startswith("Film ")]:
        scene.timeline_markers.remove(m)
    if info.get("range"):
        scene.frame_start, scene.frame_end = info["range"]
    arm = bpy.data.objects.get(info.get("traveller") or "")
    del scene[FILM]
    if arm is not None and arm.type == "ARMATURE":
        clear_pose(arm)
        if info.get("pose"):
            apply_pose_data(arm, info["pose"])
        apply_natural(arm)
    bpy.context.view_layer.update()
    return True


def film_needs(steps):
    """Which of the game's moves these steps use."""
    out = list(FILM_CLIPS.values())
    for s in steps:
        key = s.get("move") or FILM_POSE_MOVES.get(s.get("pose"))
        if key:
            out += [n for n in FILM_MOVES[key][2:4] if n]
    return out


def film_ship(steps):
    """The backdrop to fly: the one the words name, else the selected one, else the first."""
    have = [c for c in backdrops() if backdrop_empty(c) is not None]
    for s in steps:
        for c in have:
            if s.get("ship") == c.name:
                return c
    act = bpy.context.view_layer.objects.active
    for c in have:
        if act is not None and act.name in c.all_objects:
            return c
    return have[0] if have else None


def film_make(context, text):
    """Reads the words and makes the animation. Returns the info kept on the scene, or raises with a reason."""
    import mathutils
    scene = context.scene
    said = film_read(text, saved_poses(), [c.name for c in backdrops()])
    if not said["steps"]:
        raise RuntimeError("I couldn't find anything to act out in that. Try: " + FILM_EXAMPLES[0])
    if context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    film_clear(scene)
    arm = find_traveller()
    if arm is not None and (not arm.get("harmonious_traveller") or any(arm.pose.bones.get(n) is None for n in ("ROOT", "spine_01", "l_leg_Hip", "r_leg_Hip", "l_leg_Toe"))):
        arm = None
    holder = film_ship(said["steps"])
    if arm is None and holder is None:
        raise RuntimeError("Import your traveller or add a ship first (the Import panel)")
    armed = film_arm(context, arm, said["steps"])
    fps = max(1, int(round(scene.render.fps / (scene.render.fps_base or 1.0))))
    flat16 = lambda m: [x for row in m for x in row]
    info = {"homes": {}, "gear": {}, "shown": {}, "camera": scene.camera.name if scene.camera else "", "world": scene.world.name if scene.world else "",
            "range": [scene.frame_start, scene.frame_end]}
    if arm is not None:
        if reach_on(arm):
            arm.harmonious_reach = False
        info["homes"][arm.name], info["traveller"], info["pose"] = flat16(arm.matrix_world), arm.name, pose_data(arm)
        info["shown"].update({o.name: 1 for o in film_body(arm) if not o.hide_render})
    scene[FILM] = json.dumps(info)      # from here on Clear can put things back
    ship = FilmShip(context, holder, fps, scene.harmonious_film_flip) if holder is not None else None
    if ship is not None:
        info["homes"][ship.empty.name] = flat16(ship.empty.matrix_world)
        info["gear"] = {n: list(v) for n, v in ship.gear_home.items()}
        info["shown"].update({o.name: 1 for o in ship.gear if not o.hide_render})
    scene[FILM] = json.dumps(info)
    clips, why = game_clips(film_needs(said["steps"])) if arm is not None else ({}, "")
    him = FilmTraveller(context, arm, fps, clips=clips) if arm is not None else None
    if why:
        armed = armed + [why]
    if him is not None:
        cam_at = him.pos + him.fwd * 7 + him.fwd.cross(mathutils.Vector((0, 0, 1))) * 1.5
        if scene.harmonious_film_camera == "KEEP" and scene.camera is not None:
            cam_at = scene.camera.matrix_world.translation.copy()
    else:
        cam_at = ship.centre + ship.nose * ship.long
    steps, notes = film_act(context, said["steps"], him, ship, cam_at)
    how = scene.harmonious_film_camera if scene.harmonious_film_camera != "KEEP" or scene.camera is None else "KEEP"
    how_ = "FILM" if how == "KEEP" and scene.camera is None else how
    if steps and how_ != "KEEP" and him is not None and any(s.get("to") == "camera" for s in steps):
        # where the camera is depends on where they go: once it's known, act it again turning to that camera
        n = max([a.now for a in (him, ship) if a is not None])
        for a in (him, ship):
            if a is not None:
                a.hold(until=n)
        seen = film_camera(scene, steps, him, ship, how_, n, fps)[0]
        cams = {s["k"]: seen[min(s["b"], n - 1)][0] for s in steps if how_ == "WIDE" or s["do"] not in ("run", "walk")}
        him = FilmTraveller(context, arm, fps, him.cache, clips)
        ship = FilmShip(context, holder, fps, scene.harmonious_film_flip) if holder is not None else None
        steps, notes = film_act(context, said["steps"], him, ship, cam_at, cams)
    notes = armed + notes
    if not steps:
        film_clear(scene)
        raise RuntimeError(" ".join(notes) or "There was nothing to act out")
    total = max([a.now for a in (him, ship) if a is not None]) + int(fps * 0.6)
    for a in (him, ship):
        if a is not None:
            a.hold(until=total)
    start = 1
    if him is not None:
        him.follow()
    film_write(him, ship, start)
    if him is not None and clips:        # the game's moves go further than a person's joints do; Clear puts the ranges back
        natural_mute(arm, True)
        info["game"] = 1
    notes += ["I didn't understand “%s”" % u for u in said["unread"]]
    if ship is not None and not ship.sure:
        notes.append("I couldn't tell which end of %s is the nose: tick “The ship flies backwards” if it does" % holder.name)
    key = said["place"] or (scene.harmonious_film_place if scene.harmonious_film_place != "NONE" else None)
    spots = ([f[1] for f in him.frames if f[1].z < him.floor + 3] if him is not None else []) + ([ship.centre] if ship is not None else [])
    mid = sum(spots, mathutils.Vector((0, 0, 0))) / len(spots)
    floor = him.floor if him is not None else ship.floor
    flat = max([(s - mid).length for s in spots] + [6.0]) + (ship.long if ship is not None else 4) * 1.6 + 8
    far = max(700.0, flat * 9, ship.long * 22 if ship is not None else 0)
    planet = None
    if key:
        _c, planet = film_world(scene, key, mid, floor, flat, far)
        info["place"] = key
        film_sky(info)
        scene[FILM] = json.dumps(info)
        lights = bpy.data.collections.get("Harmonious lights")
        if lights is not None and not lights.hide_render:     # the picture's lights stand round one spot
            lights.hide_render = lights.hide_viewport = True
            info["lights"] = 1
    if how_ != "KEEP":
        shots, cuts = film_camera(scene, steps, him, ship, how_, total, fps)
        info["cuts"] = [start + c for c in cuts]
        coll = film_set(scene)
        cam = bpy.data.objects.new("Film camera", bpy.data.cameras.new("Film camera"))
        cam[FILM_TAG] = 1
        coll.objects.link(cam)
        cam.rotation_mode = "QUATERNION"
        cam.data.clip_end = max(1000.0, far * 2.5)
        frames = [start + i for i in range(total)]
        _film_place(cam, frames, [mathutils.Matrix.Translation(p) @ (q - p).to_track_quat("-Z", "Y").to_matrix().to_4x4() for p, q, _l, _c in shots])
        _film_curve(cam.data, "lens", -1, frames, [s[2] for s in shots], 0)
        scene.camera = cam
        info["own_camera"] = 1
        if planet is not None:      # in the sky over the first shot
            look = shots[0][1] - shots[0][0]
            look.z = 0
            look = mathutils.Matrix.Rotation(math.radians(-17), 3, "Z") @ look.normalized() if look.length > 0.1 else mathutils.Vector((0, 1, 0))
            planet.location = mid + look * far * 1.5 + mathutils.Vector((0, 0, far * 0.27))
    elif planet is not None:
        planet.location = mid + mathutils.Vector((0, 1, 0)) * far * 1.5 + mathutils.Vector((0, 0, far * 0.27))
    if him is not None and him.shots:
        film_shots(scene, him, start, total, fps)
    scene.frame_start, scene.frame_end = start, start + total - 1
    info.update(text=text, fps=fps, total=total, notes=notes, steps=[{"say": film_say(s), "a": start + s["a"], "b": start + s["b"]} for s in steps])
    scene[FILM] = json.dumps(info)
    scene.frame_set(start)
    return info


class HARMONIOUS_OT_film_make(bpy.types.Operator):
    bl_idname = "harmonious.film_make"
    bl_label = "Make the animation"
    bl_description = ("Reads what you typed and acts it out with your traveller and ship: an earlier animation made here is replaced. "
                      "Only your traveller and backdrops move; the build this file sends to your save is never touched")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        text = context.scene.harmonious_film_text.strip()
        if not text:
            self.report({"ERROR"}, "Type what should happen first")
            return {"CANCELLED"}
        wm = context.window_manager
        wm.progress_begin(0, 1)
        try:
            info = film_make(context, text)
        except Exception as error:  # noqa: BLE001 - said in plain words, and the scene put back as it was
            if not film_info(context.scene).get("steps"):
                film_clear(context.scene)
            if not isinstance(error, RuntimeError):
                import traceback
                traceback.print_exc()
            self.report({"ERROR"}, str(error) if isinstance(error, RuntimeError) else "The animation couldn't be made (%s: %s)" % (type(error).__name__, error))
            return {"CANCELLED"}
        finally:
            wm.progress_end()
        sp = view3d(context)
        if sp is not None and sp.region_3d is not None and not bpy.app.background:
            sp.region_3d.view_perspective = "CAMERA"
        self.report({"INFO"}, "%d steps, %.1f seconds. Press Play to watch" % (len(info["steps"]), info["total"] / info["fps"]))
        return {"FINISHED"}


class HARMONIOUS_OT_film_write(bpy.types.Operator):
    bl_idname = "harmonious.film_write"
    bl_label = "What happens?"
    bl_description = "Type it in a wide box, then press OK to make the animation"
    bl_options = {"REGISTER", "UNDO"}
    text: bpy.props.StringProperty(name="", description="For example: " + FILM_EXAMPLES[0])

    def invoke(self, context, event):
        self.text = context.scene.harmonious_film_text
        return context.window_manager.invoke_props_dialog(self, width=720)

    def draw(self, context):
        col = self.layout.column()
        col.prop(self, "text", text="")
        box = col.box().column(align=True)
        box.scale_y = 0.8
        box.label(text="Runs, sprints, walks, waves, jumps, turns, dances, laughs, sits down, points, talks, faints, gets up, jetpacks,")
        box.label(text="aims, fires, waits, superhero landing, any pose in the Pose list, gets in, gets out. The ship takes off, lands, hovers, flies past, circles. Say “while” for two at once,")
        box.label(text="“for 3 seconds” for a time, and “on a desert planet” (frozen, lush, toxic, moon) for a place.")
        box.label(text="How: “like James Bond”, “like a thief”, “as if he is tired”, “confidently”, “happily”.")

    def execute(self, context):
        context.scene.harmonious_film_text = self.text
        return bpy.ops.harmonious.film_make()


class HARMONIOUS_OT_film_example(bpy.types.Operator):
    bl_idname = "harmonious.film_example"
    bl_label = "Use this"
    bl_description = "Put these words in the box"
    bl_options = {"REGISTER", "UNDO"}
    text: bpy.props.StringProperty()

    def execute(self, context):
        context.scene.harmonious_film_text = self.text
        return {"FINISHED"}


class HARMONIOUS_MT_film_examples(bpy.types.Menu):
    bl_idname = "HARMONIOUS_MT_film_examples"
    bl_label = "Examples"

    def draw(self, context):
        for t in FILM_EXAMPLES:
            self.layout.operator(HARMONIOUS_OT_film_example.bl_idname, text=t).text = t


class HARMONIOUS_OT_film_add(bpy.types.Operator):
    bl_idname = "harmonious.film_add"
    bl_label = "Add this move"
    bl_description = "Add this to the end of what happens. It's the game's own move, read from your install by DryDock"
    bl_options = {"REGISTER", "UNDO"}
    text: bpy.props.StringProperty()

    def execute(self, context):
        now = context.scene.harmonious_film_text.strip().rstrip(" ,.;")
        context.scene.harmonious_film_text = "%s, then %s" % (now, self.text) if now else "He " + self.text
        return {"FINISHED"}


class HARMONIOUS_MT_film_moves(bpy.types.Menu):
    bl_idname = "HARMONIOUS_MT_film_moves"
    bl_label = "Add one of the game's moves"

    def draw(self, context):
        for t in sorted([v[0] for v in FILM_MOVES.values()] + ["waves", "uses a jetpack"]):
            self.layout.operator(HARMONIOUS_OT_film_add.bl_idname, text=t[0].upper() + t[1:]).text = t


class HARMONIOUS_OT_film_clear(bpy.types.Operator):
    bl_idname = "harmonious.film_clear"
    bl_label = "Clear the animation"
    bl_description = "Take the animation, its camera and its place away; your traveller and ship go back where they were"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        return {"FINISHED"} if film_clear(context.scene) else {"CANCELLED"}


class HARMONIOUS_OT_film_go(bpy.types.Operator):
    bl_idname = "harmonious.film_go"
    bl_label = "Go to this step"
    bl_description = "Show the moment this step starts"
    frame: bpy.props.IntProperty()

    def execute(self, context):
        context.scene.frame_set(self.frame)
        return {"FINISHED"}


_FILM_RENDER = {}


def _film_render_done(*_):
    """Puts the picture settings back after a video, finished or stopped."""
    for h in (bpy.app.handlers.render_complete, bpy.app.handlers.render_cancel):
        if _film_render_done in h:
            h.remove(_film_render_done)
    kept, scene = _FILM_RENDER.pop("kept", None), bpy.data.scenes.get(_FILM_RENDER.pop("scene", ""))
    if kept is None or scene is None:
        return
    r = scene.render
    for name in ("media_type", "file_format", "color_mode"):
        if name in kept:
            try:
                setattr(r.image_settings, name, kept[name])
            except TypeError:
                pass
    for name in ("filepath", "film_transparent", "resolution_x", "resolution_y", "resolution_percentage"):
        setattr(r, name, kept[name])
    out = _FILM_RENDER.pop("out", "")
    if os.path.exists(out):
        set_status("Saved " + out)


class HARMONIOUS_OT_film_render(bpy.types.Operator):
    bl_idname = "harmonious.film_render"
    bl_label = "Render the video"
    bl_description = "Render the animation to an MP4 in DryDock's Exports folder, 1920 x 1080, in the quality picked in Export. Esc stops it"

    @classmethod
    def poll(cls, context):
        return bool(film_info(context.scene))

    def execute(self, context):
        import datetime
        scene = context.scene
        if scene.camera is None:
            self.report({"ERROR"}, "Add a camera first")
            return {"CANCELLED"}
        set_quality(scene, scene.harmonious_quality == "BEST")
        r, s = scene.render, scene.render.image_settings
        kept = {"file_format": s.file_format, "color_mode": s.color_mode, "filepath": r.filepath, "film_transparent": r.film_transparent,
                "resolution_x": r.resolution_x, "resolution_y": r.resolution_y, "resolution_percentage": r.resolution_percentage}
        if hasattr(s, "media_type"):         # Blender 5: pictures and videos are chosen apart
            kept["media_type"] = s.media_type
            s.media_type = "VIDEO"
        s.file_format = "FFMPEG"
        r.ffmpeg.format, r.ffmpeg.codec, r.ffmpeg.constant_rate_factor = "MPEG4", "H264", "HIGH"
        r.film_transparent = False
        r.resolution_x, r.resolution_y, r.resolution_percentage = 1920, 1080, 100
        folder = LINK.get("exports") or (os.path.dirname(bpy.data.filepath) if bpy.data.filepath else os.path.expanduser("~"))
        os.makedirs(folder, exist_ok=True)
        out = os.path.join(folder, "Animation %s.mp4" % datetime.datetime.now().strftime("%Y-%m-%d %H%M%S"))
        r.filepath = out
        _FILM_RENDER.update(kept=kept, scene=scene.name, out=out)
        if bpy.app.background:
            try:
                bpy.ops.render.render(animation=True)
            finally:
                _film_render_done()
        else:
            bpy.app.handlers.render_complete.append(_film_render_done)
            bpy.app.handlers.render_cancel.append(_film_render_done)
            bpy.ops.render.render("INVOKE_DEFAULT", animation=True)
            set_status("Rendering the video…")
        self.report({"INFO"}, "The video goes to " + out)
        return {"FINISHED"}


class HARMONIOUS_PT_film(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Animate (test)"
    bl_idname = "HARMONIOUS_PT_ll_film"
    bl_order = 12     # last, so the owner's order stays as it is
    header_icon = "RENDER_ANIMATION"

    @classmethod
    def poll(cls, context):
        return has_traveller() or bool(backdrops())

    def draw(self, context):
        layout, scene = self.layout, context.scene
        col = layout.column(align=True)
        col.label(text="What happens?")
        row = col.row(align=True)
        row.prop(scene, "harmonious_film_text", text="")
        row.operator(HARMONIOUS_OT_film_write.bl_idname, text="", icon="GREASEPENCIL")
        row.menu(HARMONIOUS_MT_film_examples.bl_idname, text="", icon="DOWNARROW_HLT")
        layout.menu(HARMONIOUS_MT_film_moves.bl_idname, icon="ADD")
        col = layout.column(align=True)
        col.prop(scene, "harmonious_film_place")
        col.prop(scene, "harmonious_film_camera")
        if backdrops():
            layout.prop(scene, "harmonious_film_flip")
        row = layout.row()
        row.scale_y = 1.5
        row.operator(HARMONIOUS_OT_film_make.bl_idname, icon="PLAY")
        info = film_info(scene)
        if not info.get("steps"):
            return
        screen = context.screen
        playing = screen is not None and screen.is_animation_playing
        row = layout.row(align=True)
        row.operator("screen.animation_play", text="Pause" if playing else "Play", icon="PAUSE" if playing else "PLAY")
        row.operator(HARMONIOUS_OT_film_clear.bl_idname, text="Clear", icon="X")
        box = layout.box()
        n, opened = len(info["steps"]), scene.harmonious_film_moves
        box.prop(scene, "harmonious_film_moves", icon="TRIA_DOWN" if opened else "TRIA_RIGHT", emboss=False,
                 text="%.1f seconds, %d move%s" % (info["total"] / info["fps"], n, "" if n == 1 else "s"))
        c = box.column(align=True)
        for s in info["steps"] if opened else ():
            c.operator(HARMONIOUS_OT_film_go.bl_idname, text="%.1fs  %s" % ((s["a"] - 1) / info["fps"], s["say"]),
                       depress=s["a"] <= scene.frame_current <= s["b"]).frame = s["a"]
        if info.get("notes"):
            c = layout.column(align=True)
            c.scale_y = 0.8
            for n in info["notes"]:
                for i, line in enumerate(wrap(n)):
                    c.label(text=line, icon="INFO" if i == 0 else "BLANK1")
        layout.operator(HARMONIOUS_OT_film_render.bl_idname, icon="RENDER_ANIMATION")


FILM_CLASSES = (HARMONIOUS_OT_film_add, HARMONIOUS_MT_film_moves, HARMONIOUS_OT_film_make, HARMONIOUS_OT_film_write, HARMONIOUS_OT_film_example, HARMONIOUS_MT_film_examples, HARMONIOUS_OT_film_clear,
                HARMONIOUS_OT_film_go, HARMONIOUS_OT_film_render, HARMONIOUS_PT_film)


def panel_chars():
    """About how many characters fit on a line of the sidebar as wide as it is now (owner 2026-12-08: text wrapped at
    the narrow default however wide the sidebar was dragged)."""
    try:
        r = bpy.context.region
        if r is not None and r.type == "UI" and r.width > 0:
            s = bpy.context.preferences.system.ui_scale or 1.0
            return max(26, int((r.width - 44 * s) / (6.4 * s)))
    except (AttributeError, ReferenceError):
        pass
    return 40


def wrap(text, width=40):
    """Lines of at most width characters; width is for the narrowest sidebar and grows with a wider one."""
    width = max(20, panel_chars() - (40 - width))
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    return lines + ([cur] if cur else [])


_KEYMAPS = []

CLASSES = (HarmoniousShipColour, HARMONIOUS_OT_ship_colours, HARMONIOUS_OT_ship_swatch, HARMONIOUS_OT_send, HARMONIOUS_OT_target, HARMONIOUS_OT_traveller, HARMONIOUS_MT_shared, HARMONIOUS_OT_choose_traveller, HARMONIOUS_OT_pick_part, HARMONIOUS_OT_show_bones, HARMONIOUS_OT_piece, HARMONIOUS_OT_pose, HARMONIOUS_OT_pose_pick, HARMONIOUS_OT_pose_reset,
           HARMONIOUS_OT_pose_save, HARMONIOUS_OT_poses_folder, HARMONIOUS_OT_hold_tool, HARMONIOUS_OT_drop_tool, HARMONIOUS_OT_send_pose, HARMONIOUS_OT_picture,
           HARMONIOUS_OT_body_part, HARMONIOUS_OT_body_parts_clear, HARMONIOUS_OT_pose_mode, HARMONIOUS_OT_tab, HARMONIOUS_OT_light, HARMONIOUS_OT_select_light, HARMONIOUS_OT_send_ship,
           HARMONIOUS_OT_tip, HARMONIOUS_OT_camera, HARMONIOUS_OT_add_blend, HARMONIOUS_OT_add_starship, HARMONIOUS_OT_backdrop, HARMONIOUS_OT_print, HARMONIOUS_OT_print_preview, HARMONIOUS_OT_camera_view, HARMONIOUS_OT_clean_view,
           HARMONIOUS_PT_live, HARMONIOUS_PT_export, HARMONIOUS_PT_support, HARMONIOUS_PT_import, HARMONIOUS_PT_scene, HARMONIOUS_PT_mode, HARMONIOUS_PT_poses,
           HARMONIOUS_PT_parts, HARMONIOUS_PT_tool, HARMONIOUS_PT_light, HARMONIOUS_PT_camera, HARMONIOUS_PT_print, HARMONIOUS_OT_print_pick) + FILM_CLASSES


# Panels of earlier versions (ids before 1.43.0). Installing over an add-on that is running leaves its old panels in
# Blender until it restarts (owner 2026-12-08: the old Builds, Your traveller and Lighting & Rendering showed beside the
# new ones), so register takes them out first.
OLD_PANELS = ("HARMONIOUS_PT_live", "HARMONIOUS_PT_build", "HARMONIOUS_PT_traveller", "HARMONIOUS_PT_poses", "HARMONIOUS_PT_parts",
              "HARMONIOUS_PT_tool", "HARMONIOUS_PT_share", "HARMONIOUS_PT_export", "HARMONIOUS_PT_print", "HARMONIOUS_PT_support",
              "HARMONIOUS_PT_mode", "HARMONIOUS_PT_import", "HARMONIOUS_PT_light", "HARMONIOUS_PT_camera",
              # the first test copy of 1.43.0 had Export above Support; a file keeps a panel's place by its id, so they
              # have new ids (owner 2026-12-08)
              "HARMONIOUS_PT_ll_export", "HARMONIOUS_PT_ll_support",
              # Lighting moved above Your scene (owner 2026-12-08), so the panels whose places changed have new ids too
              "HARMONIOUS_PT_ll_light", "HARMONIOUS_PT_ll_scene", "HARMONIOUS_PT_ll_mode", "HARMONIOUS_PT_ll_poses",
              "HARMONIOUS_PT_ll_parts", "HARMONIOUS_PT_ll_tool")


def drop_old_panels():
    for name in OLD_PANELS:
        cls = getattr(bpy.types, name, None)
        if cls is not None and cls not in CLASSES:
            try:
                bpy.utils.unregister_class(cls)
            except RuntimeError:
                pass


def register():
    drop_old_panels()
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.harmonious_live_on = bpy.props.BoolProperty(
        name="Send on save", default=True,
        description="Send the build to Harmonious DryDock every time this file is saved")
    bpy.types.Scene.harmonious_target_slot = bpy.props.IntProperty(name="Corvette slot", default=-1)
    bpy.types.Scene.harmonious_tool = bpy.props.EnumProperty(name="Multi-tool", items=tool_items,
        description="One of the multi-tools in the save open in the editor")
    bpy.types.Scene.harmonious_ship = bpy.props.EnumProperty(name="Starship", items=ship_items,
        description="One of the starships in the save open in DryDock")
    bpy.types.Scene.harmonious_ship_colours = bpy.props.CollectionProperty(type=HarmoniousShipColour)
    bpy.types.Scene.harmonious_colour_ship = bpy.props.StringProperty(name="Colours of", default="")
    bpy.types.Scene.harmonious_dock_ship = bpy.props.EnumProperty(name="Dock Yard starship", items=dock_items,
        description="A starship kept in DryDock's Dock Yard (its newest version). For an older version, open the ship in the Dock Yard and press Send to Blender")
    bpy.types.Scene.harmonious_quality = bpy.props.EnumProperty(name="Quality", default="QUICK", items=(
        ("QUICK", "Quick", "EEVEE: a picture in seconds"),
        ("BEST", "Best (Cycles)", "Cycles: real bouncing light, soft shadows and reflections; slower")),
        description="How the picture is rendered")
    bpy.types.Scene.harmonious_lighting = bpy.props.EnumProperty(name="Lighting", items=LIGHTINGS, default="STUDIO", update=lighting_changed,
        description="Lights put round your traveller as soon as you pick them")
    bpy.types.Scene.harmonious_ground = bpy.props.BoolProperty(name="Shadow on the ground", default=False, update=ground_changed,
        description="A floor under your traveller that shows only the shadows falling on it; the picture stays see-through round them. "
                    "Rendered with Cycles (a short render in Quick), as EEVEE can't catch shadows on a see-through floor")
    bpy.types.Scene.harmonious_show_hide_parts = bpy.props.BoolProperty(name="Hide parts", default=False)
    bpy.types.Scene.harmonious_glow = bpy.props.BoolProperty(name="Lenses and screens glow", default=True, update=glow_changed,
        description="The game's lenses, screens and visor give off light (in Cycles they light what's near them)")
    bpy.types.Scene.harmonious_print_target = bpy.props.StringProperty(name="Print", default="",
        description="Your traveller, this file's corvette or base, or a corvette you added as a backdrop")
    bpy.types.Scene.harmonious_print_ship_size = bpy.props.EnumProperty(name="Ship size", items=[x[:3] for x in PRINT_SHIP_SIZES], default="MEDIUM",
        description="How long the printed ship is, along its longest side")
    bpy.types.Scene.harmonious_print_ship_mm = bpy.props.FloatProperty(name="Length (mm)", default=150.0, min=20.0, max=1000.0,
        description="The printed ship's longest side, in millimetres")
    bpy.types.Scene.harmonious_print_stand = bpy.props.EnumProperty(name="Stand", default="STAND", items=(
        ("STAND", "On a stand", "A round base with a peg up into the hull, so the ship flies"),
        ("FLAT", "No stand", "Just the ship, to print resting on its underside")),
        description="How the ship stands")
    bpy.types.Scene.harmonious_print_size = bpy.props.EnumProperty(name="Size", items=[x[:3] for x in PRINT_SIZES], default="TABLETOP",
        description="How tall the printed figure is, from the soles to the top of the head")
    bpy.types.Scene.harmonious_print_height = bpy.props.FloatProperty(name="Figure height (mm)", default=100.0, min=10.0, max=1000.0,
        description="Height of the figure from the soles to the top of the head, in millimetres (28-32 is tabletop scale)")
    bpy.types.Scene.harmonious_print_base = bpy.props.BoolProperty(name="Round base", default=True,
        description="Stand the figure on a round base, so it stays up")
    bpy.types.Scene.harmonious_print_base_mm = bpy.props.FloatProperty(name="Base (mm)", default=0.0, min=0.0, max=500.0,
        description="The base's diameter in millimetres; 0 makes it fit the figure (25 mm for tabletop size)")
    bpy.types.Scene.harmonious_print_detail = bpy.props.EnumProperty(name="Detail", items=PRINT_DETAIL, default="AUTO",
        description="How finely the solid is made; Auto gives bigger prints more detail")
    bpy.types.Scene.harmonious_print_keep = bpy.props.BoolProperty(name="Show the print model", default=False,
        description="Also stand the exported print model beside your traveller")
    bpy.types.Scene.harmonious_blend = bpy.props.EnumProperty(name="Corvette file", items=blend_items,
        description="Your corvettes' .blend files that the editor knows (sent from Blender or linked in Shipwright)")
    bpy.types.Scene.harmonious_pose = bpy.props.EnumProperty(name="Pose", items=pose_items, update=pose_changed,
        description="Pick a pose and the traveller takes it at once: ready-made ones, then yours from the Poses folder")
    bpy.types.Object.harmonious_keep_shape = bpy.props.BoolProperty(
        name="Keep the body's proportions", default=True, update=keep_shape_changed,
        description="Bones only turn, so arms and legs never stretch. Turn off to move and scale bones freely")
    bpy.types.Scene.harmonious_show_steps = bpy.props.BoolProperty(name="Make a picture, step by step", default=False)
    bpy.types.Object.harmonious_reach = bpy.props.BoolProperty(
        name="Move hands and feet", default=False, update=reach_changed,
        description="On: a hand or foot moves with G and the arm or leg bends to follow; elbows and knees get a guide "
                    "that steers the bend. Off: every joint turns with R")
    bpy.types.Object.harmonious_natural = bpy.props.BoolProperty(
        name="Natural joints", default=True, update=natural_changed,
        description="Every joint turns as far as a person's can: elbows and knees bend one way and twist a little, fingers bend like hinges, the neck, back, wrists and ankles stay in reach. Turn off to turn them any way")
    bpy.types.Scene.harmonious_curl_r = bpy.props.FloatProperty(name="Right hand", min=0.0, max=1.0, default=0.0, subtype="FACTOR",
        update=curl_changed("r"), description="Open hand to fist")
    bpy.types.Scene.harmonious_curl_l = bpy.props.FloatProperty(name="Left hand", min=0.0, max=1.0, default=0.0, subtype="FACTOR",
        update=curl_changed("l"), description="Open hand to fist")
    bpy.types.Object.harmonious_curl_r = bpy.props.FloatProperty(name="Right hand", min=0.0, max=1.0, default=0.0, subtype="FACTOR",
        update=curl_changed("r"), description="Open hand to fist")
    bpy.types.Object.harmonious_curl_l = bpy.props.FloatProperty(name="Left hand", min=0.0, max=1.0, default=0.0, subtype="FACTOR",
        update=curl_changed("l"), description="Open hand to fist")
    bpy.types.Scene.harmonious_target_name = bpy.props.StringProperty(name="Corvette")
    bpy.types.Scene.harmonious_film_text = bpy.props.StringProperty(name="What happens", default="",
        description="What your traveller and ship do, in your own words. For example: " + FILM_EXAMPLES[0])
    bpy.types.Scene.harmonious_film_place = bpy.props.EnumProperty(name="Place", default="DESERT",
        items=[("NONE", "None (keep my scene)", "Nothing is added")] + [(k, v[0], "Ground, hills, rocks and a sky") for k, v in FILM_PLACES.items()],
        description="Where it happens. Words win: \"on a frozen planet\"")
    bpy.types.Scene.harmonious_film_camera = bpy.props.EnumProperty(name="Camera", default="FILM", items=(
        ("FILM", "Film it", "A shot for each part of the story"),
        ("WIDE", "One wide shot", "The camera stays in one place and turns to follow"),
        ("KEEP", "Keep my camera", "Your own camera, where you put it")), description="How it is filmed")
    bpy.types.Scene.harmonious_film_moves = bpy.props.BoolProperty(name="Moves", default=False,
        description="What was understood, move by move. It is one animation; a click goes to that moment")
    bpy.types.Scene.harmonious_film_flip = bpy.props.BoolProperty(name="The ship flies backwards", default=False,
        description="Tick this when the ship takes off tail first, then make the animation again")
    if on_save not in bpy.app.handlers.save_post:
        bpy.app.handlers.save_post.append(on_save)
    if not bpy.app.timers.is_registered(link_timer):
        bpy.app.timers.register(link_timer, first_interval=1.0, persistent=True)
    if not bpy.app.timers.is_registered(adopt_timer):
        bpy.app.timers.register(adopt_timer, first_interval=2.0, persistent=True)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc is not None:   # a click on the traveller in Pose mode picks the part under it
        km = kc.keymaps.new(name="Pose", space_type="EMPTY")
        for shift in (False, True):
            kmi = km.keymap_items.new(HARMONIOUS_OT_pick_part.bl_idname, "LEFTMOUSE", "CLICK", shift=shift)
            kmi.properties.extend = shift
            _KEYMAPS.append((km, kmi))
        # Tab on a traveller: Pose Mode and Object Mode, not the skeleton's Edit Mode (which shows the rest position)
        kmi = km.keymap_items.new(HARMONIOUS_OT_tab.bl_idname, "TAB", "PRESS")
        _KEYMAPS.append((km, kmi))
        km = kc.keymaps.new(name="Object Mode", space_type="EMPTY")
        kmi = km.keymap_items.new(HARMONIOUS_OT_tab.bl_idname, "TAB", "PRESS")
        _KEYMAPS.append((km, kmi))


def unregister():
    global _PREVIEWS
    for km, kmi in _KEYMAPS:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    _KEYMAPS.clear()
    if _PREVIEWS is not None:
        from bpy.utils import previews
        previews.remove(_PREVIEWS)
        _PREVIEWS = None
    if bpy.app.timers.is_registered(link_timer):
        bpy.app.timers.unregister(link_timer)
    if bpy.app.timers.is_registered(adopt_timer):
        bpy.app.timers.unregister(adopt_timer)
    if bpy.app.timers.is_registered(paint_timer):
        bpy.app.timers.unregister(paint_timer)
    if on_save in bpy.app.handlers.save_post:
        bpy.app.handlers.save_post.remove(on_save)
    del bpy.types.Scene.harmonious_live_on
    del bpy.types.Scene.harmonious_target_slot
    del bpy.types.Scene.harmonious_target_name
    for k in ("text", "place", "camera", "flip", "moves"):
        delattr(bpy.types.Scene, "harmonious_film_" + k)
    del bpy.types.Object.harmonious_keep_shape
    del bpy.types.Object.harmonious_natural
    del bpy.types.Object.harmonious_reach
    del bpy.types.Scene.harmonious_show_steps
    del bpy.types.Scene.harmonious_curl_r
    del bpy.types.Object.harmonious_curl_r
    del bpy.types.Object.harmonious_curl_l
    del bpy.types.Scene.harmonious_curl_l
    del bpy.types.Scene.harmonious_pose
    del bpy.types.Scene.harmonious_blend
    for k in ("target", "ship_size", "ship_mm", "stand", "size", "height", "base", "base_mm", "detail", "keep"):
        delattr(bpy.types.Scene, "harmonious_print_" + k)
    del bpy.types.Scene.harmonious_quality
    del bpy.types.Scene.harmonious_lighting
    del bpy.types.Scene.harmonious_glow
    del bpy.types.Scene.harmonious_ground
    del bpy.types.Scene.harmonious_show_hide_parts
    del bpy.types.Scene.harmonious_tool
    del bpy.types.Scene.harmonious_ship
    del bpy.types.Scene.harmonious_dock_ship
    del bpy.types.Scene.harmonious_ship_colours
    del bpy.types.Scene.harmonious_colour_ship
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)


# ---- LOGO (generated by tools/addon-logo.py from src/assets/livelink) ----
LOGO_IMAGE = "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"
ICONS = {
    "link": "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",
    "build": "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",
    "corvette": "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",
    "send": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFI0lEQVR42u2bTWhcVRTHf+fe92YmzVdb2uJWUBddCaGVCmnSgqCCy0kXRdqEmmIFRRA/QH0dt3WhrppGE5XYxcxC3CnSJJN24yIuChbUQnGrKCZtmmTmvXtcvEmb1CTNV99Mm3fgbWaGe+//d88995w790FqqaWWWmqpJW4aBEbzRauBGs0X7fYST2D+/5nK9hDfFXgA2jl4UI+MfKvdI5e0+6tj8XdjXtLjkWTFj3lSPhLq4fOHsG2jGD+HRmB8qEy/IRO9n2nHgC+Tp6uPHIC74gcOYFu+R3U3Wq2iasAqXtYjmu2Xcu/gwm8fGQD3iP8B2EVUcYjUYoEqGMXmDNHtRCGY+oifXyQeQAScEM1F2B0XtGv4FSkfCZOICaY+4s0y/YqAM0lDMI0hvn4QTOOIR+MnWQimDuLd8pNvJA7KmqgnmMTFm4y5B4IiBpybikFYjXeFZCCYBMVXybQborlPgEvYJlCNUHXYHIhOoO44NidgXFIQTCLiVUP8Vp/K9Bcy0fcmilmSgqgC0iYTfRepzLyKzdmkIJhExGfaPMKbg1I+cSouetSL1/qSlpwGauRy73mi2/1rgtAx4NcVgOaLds3ix0/2a8eAL4giywdCKYjT5z/NSrl3cE0QJk9XN1tKm43X82qk1BPp4cHnsG33F58vWlqe0vs2/MzrVe0Y8O8DwWGbLmjn0FtS6ok0UJMoAEWFAqpdw49hMhdr4qNVxZfyju5ut6YCZfJ0NV5aK0IQovmITPM57fz6qBTEbdQTNkYuXzKCKPA0NreHcDZErF1NfO33a6/SaoHuHgiLt0iHeBE2egGAP/dKcgBKv8RiTHQDVwkx1oKrxltd66bFrwwha2qeUEVRRCzKVQD2/aWJARAKTvNFK2OnfsVV38NrErwWH7/NpzpTlPGT/Rqo2Yz4JRDuxIRbb+M1WbwWn0x7hspUkX3NFzUIjJR6oo20v+G9NA4+gZFC38faOfQzmfbDVGeuS/nEiBIYCuhmxS+JCfmilVLPOe0cmoz7mr4u5d6RWhGx4XONTSUTUig4JTByuW8UGF3sIVDY2pObUk+0XF/cLSCSB7B4OcRBaBwpFx7YKc6D6MvbqtlJ7BBzi/sybHNLAaQAUgApgBRACiAFkAJIAaQA6m2qbhsBWHROIBhcFUSe1Gc/b5WCuCTvC9UJgHogLn5Q1EUgezAV79H2gGul2sy68xhrMNYHMWR3WmCYK2f+1XzRbtVJUsNdklq4IicUnHYOv4aXeRfVHYiO4MJ3KJ+cjweVHIA63ROM17h2DOzQruGdD8eg80Wr+aJVVLbkWfTnpnYFnhKYLWn3zji30Lsf1lucaxm3t7ZAIapHvzlIONuM719lfsZBOzDVQHJr4zG5J/AyLYx+NyFIpKisFlNkdXpnhf147H18CJs7jkYQVacQHIogaANNdzweMbuwOXCVn4BjMvbyHxp8aKRQcOsDkFcrJYm0a/gDsrs/Yu6fEMRgbGOnzxopqiHZnT6VqR/hxot0n3VSELe+JbD/zuy+RDgbxisBg4YNvkWJIHhUpiNUOvH3tEtB/l5pKawM4NqCd8hVbPYA4e15FH0YQh8Q4eWyhLO/E7bMqKqILB8HVgZQopaTf/k+1ZuHyO7aj4b1yJ3WW1SBGI+oMg2ckXLvnPY0WyBadya44DbaMdBOe2svLmzHOZAG3RZFFCeK9R3VW0W50v/bQua57XKAld5M2VAtoKjQNf5wvddTHnebmvnUUkstte1g/wGvF590xH3dvwAAAABJRU5ErkJggg==",
    "info": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAOhUlEQVR42u2bf4xc1XXHP+e+92Zmfxrj2A5JpKKIBHVNaIxjoMFm1lACVRtFrTtuEgIYY3BA/SGgalrUdnaURlWFEhGRujGxzYJJWu2kJanSEH7ZnjXll+MkKtg0QkrUpA14Adt4f8zOzLv39I/75seuvev95Rg1vtL+MzP77jnnnnPuOd/zfXB2nV1n16/ykjO1saIyWRQB/X9pAM3nDXsxAPTiKBT0ZMpqPm84tEIYWiose0MpbnCn2yhyWk842xdQKtiTKrvm64sJqv7zzqXCR/a/LYWCO+F32XxIL+5k370jDaDkDbkVIsUNtvHZVbt6ILwUdb+Biy8G1wXmAkh0kgDUvYYErwM/A36EMc+xJDpQf46iQq5oWp/7jjLAZAE1u+t9oJ9E+H1ULyVsC0BALaDgai3bK0gIYvwfAq4C6g5B8F2M7JLdn/7PZu7oE2FhPGJBDKC5gaCp+MMXIeYuYD1BuhuNwVZA65one0qSExoPEQVVEPUGIcCkBJOCuGwRsxtj7pXdn35y8p5n1ACa3RNKaV2sv7l1GenuvwK2EKRS2DI4F/v0Xj9WFFXXPPaTyCIYkLpcDlWHSEiQSTwnfgyt/LmUNr+sqAFUEP2lG0BByKtIQZz27rwWUjsJ0u8hHgV1FjGJ0qqoWFDBmACTAgyYYNIDrXcAVwNnHeASLzEthhPCNoPaKs59Tko33FfPO3MNCZlzvOdJlH84j4R9qANXixEJmorjMEFAkPHK2fEx4CDoMeBF0LjlsRdDsAS1KwgzS5DQ5wFbsyDSCBlVi0hA1Anx+ADjh2+X5+8+onk1UhB32g3Qmuy0t/8BokW3Ujl2opAm9Irb8WHQb2HkUUz6gDy14WfTPv/qh5Zg3YfBXIfKpwjT78VZsBXbDA9VVC2pc0Lisf3Ex6+VZ+44OhcjyNxPvv8Bwq5bqR2v+RTecHclajfY6hCwFdUdUrrhfyaHDsViyNJRQ+WIcE7o6DovpnhQW11ZL93VTZuux5i7MKmLsOM+PHxOAdUaUUeErTaNMMtwkLlke72y/wFSXbdSPR4jEvovncVEASYCF99P5P5WnrxxqP5/AHUFT5bB66dX9zCGDoqUCnHy/ynerGwB8wXEdBGPt+4bE3WG2PH9BPrbPHXjEQRmmhhl1tl+7Y4+MkvyVI/WQKKG8mF7gNqj2NpnZXDjQKOKK/XZVmE0nzdSKDhds+P9RG2fQONurHtM9m18UVGZ8NvJtcXanZcQprcTpFdSHW4xgtZIdUfEw0/J3o3XzOaKlNmd/M5rCNseJ65YBJ/smsr/EFu+RQY3/1Cze0JKvXbyKTROObvjM5j2rxBEi1D1udCOf0lKN989lQs3DmDN1sWE3V8lSG2gNto0Aloj6oqovF2Qfbf01X8/bwP4uO8Tnl6+iKDjFSRYjtYciGko72ovEQ9n5Zk7jk61sebzhkKfsnbX+QTyMmLacdWaTx0Y0t0BlWPrZXDTv051gpMKrn6i9pt8GJrQi4ojTBviclYGN+2biSeYUx5/rmikUHCYzOcJO5bjqtbXq6qYSFB3FFe7fjrlAdjbawRRjP0DwrZ2bLUeQhGoYmOHmFumPa3iBqt5NZobCBgp30Fc/j5he9ioEXyLLYi5T6/7cpqenOopDtlM38aqv+7Wbb+QILWFeNQlBQ6oOExkqI3cJoObXpqpy4F0+qJggmC+YVTtAKAnN2UCk4I4enIqB7aMYcsbUHsEEwGqiBjisiXqvITxrk9KQRw5NXP3gENFL6QL7sGkQ9RqI+6jjoB47B/kmdu+qau2RadUvrfXx7W138XFAiKoxkmPEBOkDCLf9t6yd1q5fB7ZE8q+236KHb8dExo0aS1FBFtV1PylXv7FNgZw03mBTBf7gqiu3XYeJvMqSDsk4SQhqB7BjnyAqw+/TaFvRvV4Mwk++EWiRXf5jtBBkIHqsUHgWkobKwk+dOrn5TSQoli9cucewo5e4jFfJaqzRJ0BcfnjUrrpO9Plgqktnd3r726Tvp6ovQO1Njk1R5ARNL5fnrnjaCO2Z3LlFMRpPm+kdPPd1I7nUPstbO1pqsfvZKT6W1K6eXymyvtV9IWVSAF1rtlECagqaj97ypCa7rQo9MGV5z9L2HaZb0kxEAjCCOXKBbyweWh2Ak/0rpM1WLOFwFq86kWCttUT5IRhXPlC2bfltan2NFNheFIQx5r3XoAJV2LH1bsWjjADLv62vHDrYXJFM7dWVNBV26LW603zeTMn/K+RL+QBD6Yo3lNjS5jpIsh8bIJHT1rhVFcWFBxB6gqCdIraiEVM4B+ugBkAYOigzLEFVQ5sqelV/ZdC2EGxOCgU3VSnNO0q9frYdpV/J5ZRJOwAmwArAmqvAh5iWa/OpQ5Y5aMkQWskDIjHR5HqD/zmfXa2rq/kjfbkU5rtfwTSL0C0m3Wf+A9d98ivCUY1nzezM6aoqgrvXjyE6n9hUr4kAoPHYz6kq7ZFDOBmboD6lYX+Oh7AERRHkAL0EMuefE11DqeVw5e5S8//HOnF1xOPx8RjNcKOy7Dxds3+TQh9s3ep3r0+yxu3jyAkAVPEww1yPotpFxE9cRYxpQf0odk9IUhXgty2ZtcjUixa+uYApvQ0Yvx3qZVtMg0JqQ474HIq3d2NjnBOSI0ZmvSBIiakEnUnep3aAIqKFAqOyg+6gQ/i4mRog2ICEA7MpFiZtrBCXsa0YGIiBqFK2DY3bG/ZG5ogiAd8bZEAJ84qJtVFIB/0HrhCZp4DvDAnxo1odc4I6tDSBPjUn/iMPSHrzx+hNieTTcFNjRKZU2OfJ7iZmbegKqnTMo5ywcllE9XZGyCOxHdqJ0gfz19SPU3zPneibB5CjGZlAFUVOF4Gfo4ENAYavuv88IS4eyesemgFbiUeGkiubSPYWhmsxyR7Dp66EhRE6UPk+bvLoIf93C4JBVVQlivIdPX1GVzvbtYtgBjB2Sqjb/0CgELfzEphDiUJSflf31+IIhhcFZALWX3/ufO6rhZ69fZ6WdSsxtkkoYoiAYgeJnp/1Xv1THPA0N4kW5sXvQGS+trFjjD1Ljq6L6qjRWdad39tiyPbvwhYiav68Zqq+nDgZXl+Q5kNJ+9bTlEJ8hy26oCgMaszITj7OxNi70yuXNEoKghXEGQW4+J6W6zJpPmZ6WQ1U/btqNB27CVs7VWCtCTlZUBcATGf0Wvu7aDUa98JYSCI4vR2xEjj6hYJiMtV0MeSctnNGhCR7/1pBeE7BCk88CiCq1rC9vOoLF0viJLjjIWB5tVQzLkEs7yKeEwT97d+Hhn/iNLGH3vMoDBLA5SSMDA8iB2vDz3ruQCEe3y/UOSMecHevT6unbkHk2lrokIKJhAw2wXR6cp2M41bOc2rkT0bD+Jq+wjaJJnMGuy4Jey4EPeTLVLcYKcCG6YrBReElFFaF+uV21diMn/YRKxVPVo9+haMP6qoNDCDOaPCaj8/oSquw89h29/pmq9dLKV1cWP+N7OojedNx+nJqa7a1o5J94OkW9p2S9guoF+R0pY3fQsuOicD1AcRMrh5D7b8hB+BuQQctYJIF2H6EV2zdTE9OdW8ziwfiJ57MuLYjJVfdSCUgjg601sJ2i7Glm0yMfazinj0dUJzv6JCETe/yVDjl/ZPcFXrS+PGECImbP8QQcfXpCBOCuKm9YT69apyGda5RgeoqkCY9B+n4CZg5MBHaprdcSdR103UhmMP1+ETddhmsPFfyNM3vXWq05+RAepKyZ7NP8bGf0bUEaDESaEUUh2OCdvWa+/Xd+hH/75LihusT47TVJjIK4QpA8Qo1eSafY10ODZVxaa5gUAQlaJYzT58JybzJeKRZnKuj8lrw//Cvv/eVZ8ZLNx4vD6EyPZ/k6h7PdW3a0jLeDzVHRCP78dVr5fBTa9qXg2HihP5gvXkl+1fjgRPE3X2eOpM9W1s5fdkcOOeyUMMJW/I9hoprYv1o9u7SLXdR5jZRHXYIWo8StUY0v6UeHgV+24/NlOOgMyWHcLT/7iIsPNxgsxqaiP1ySyoxoRtIc6+hdo/ktKN/9w642+QI+oTp1XbFtHdsQmlG1f9hgxuerU+Gm/8T5KHALT34cuQYCsmdYnft4WYEaQDkKO4sY9JafP3Z0OVkdmyQIWCS2b0jxOkVlMbbfEEdZjQJCyRJzHuXtl945MT6DHZfMDIe0QObKlNeHbPQIqlB91kWmzCO7wTuAETRAlnMJioPEexI9fK4Jb9s+UPylyqLylI0whh2+qEJxQ1wA5FCdsNGoPqs4jtJ0p9T5741M9ntMfVDy3BmStQvQXV6wjbU55+py38IOc9Tl1T+RlPqOdLk2s1QtT1TwRt11IbcahqMympH1EFGUECiMtjCAdRngV9E8eLCDXUCMRg5GKI3oXGlyOsJMicixiIy6B2Eu8QS9QZ4mqvYoevn6vy8yRKNqksDa6giKe1YiZS5oAGSVJCX6262iRJ6p/HCVkydr6jk4mKmzAkbIe4PMDo0Ttk/x+/NR/arMy7Isv3iRQKTnsfvBqJvkCQuQxbAVu1E6mvCXGyWfDIxP3FJV9JC11WfY2gigmDRPFfIO6vZc9NOxeCM7wwZOlsPpRSIdZVt0V0r70B5E5M5EETWwFnbTJea3pGkw/ckiPVo0++MFLPEU5777Djh1HzVap2qzx341CdczQfnvDC0uVbCUw9AymWx9eh8S0o6wgzXQ0+sIsTrN66iXR5YxDx7w6YhDpfG7NI8AJi+pHRf5Pdtx5eSKb4gr8woSDkBia81KDZXe/DmGtQXQu6ArUfQEkTZtqb0WAgHrMYcxzkdVReIQj2gX1Cdt9wqNXIFHNuvqd+2l+ZqRuCnpxOLkg0++g5uKNdRKkLiGMghrAT4uHXWXzBa6TeGJ5YCSbPWmDFf2kvTflSFsOyFTN+CUpzAwFDS4XevaftXaEz9tpc/ZWXEwaVPQfV4/Zn5vW5s+vsOrt+Ndf/ARuh3NBWMHokAAAAAElFTkSuQmCC",
    "base": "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",
    "traveller": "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",
    "pose": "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",
    "bone": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFgklEQVR42u2bTWwUZRjHf887M0votk0hQQ8aD3rDk4BEMLTdIFSTepBkK/GmUQk3D0aO2z148uCBRCOCJiYm2r0QP0KhSrvhQ0ngYkLjwRAxGk39ALqWdndm3sfD7tYC3e5HC50p+2w22WQyyf7/7/P9n4G2ta1tbbuPTWLxL1UlncNMbfr//+YnsGTFrvkTSo+oU+taRtWAytr1gIwasmJ3HteudR2k1PAEgMJVB8ZOPyO/VT0EEV1TBKRVnZxI2HdKXzUew2J4yHiViAjB+hQ05FjhCm9dOiB+qyRINA9eTVbE9p7Q9xLdHAxmwQaEKFWAIgbH6wJ/hnMJy8DYXm5WrjRFgolizGdFbO+ovpLo5mCpQKA+VsARwa18HSxauo6f6OLpYshhhpFMCwcqUcv2AH0TJJnjqiTo0RIgtQ9KlcBL4oazPLVpLxenJpB8SoJYekA6h0FEZY7dTgcbbAldCvy8Oagq+3IiYT4lQTPVwY0SAfN1XthqPKSc8Ou6sBPOgrjsT53SH63HWFbk10arg4liEsQ2EZqCqI+gPGLW85FRJvvH9N2tH6iHiFbDKl4EwM8aNpGjBDRA/X8JrE+Xm+SNzkcZ33NSkwtzS+QJyPcTAqjl62CWojjIgtJX1xNEcJutDtHyABFNj6iTH5Q/NOR9rxujgm2yrokYvOI1Aq+Tl3ftYFtWxNZqqSMXArk0NpNR81eBQ/4Nxp0EBmht6DGoKPtvSbCRzwEi+tXzOJNDUgqLvC0OYYtNvqhFRNgC0N+/OImRI6BvXN1L28Tf9aVu95J8Zks4osto2Orc60YNfD4lQe8X+qTTwSjCBuujYloiQMVgVbgKMEnEQ+AW8ElOImwI57C3g1cIVRvICRbEYIzyeTm5RHgWWAK8ua3vt24SowGERUIRFs3sagncTtxwhgvFAqmByxSzWRTu7ApNjMAHiR5MOMuRsMTEuo04FW8IFML531oGbwP+DkNe+n5IZhmGxcCvOgFNgneDaY7mB+TAOmEwmOGo24HjdeG6HTjuehyvEzfRjaslzgXX2Xl2UK6QKe8WIjcOtwD+w4kBeb16H8DuMd0Rwj5VthiDKvwiwvHpnzhR2RIZZOnFqcQJfHpEnVx6QQJcatKr7BMjtxBZNvgFoNMj6kxtQqpNzmSujCc3hK0V86tKwEqCXykz9zP4e0ZAVMHfEwKiDP6uExB18HeVgDiAb74KNKjSxgV8UwSkR9TJDUlYW8oqDxtxAt84AQ2qtFsvqndpm/hxAd8QAY2qtFPXODQ5JKVdo7rd9crLjKiDr0tAwyptN5RuMIHhHQOfiktPHMAvSUA15ntH9ZVEF8dKBQJRzB1aXVl7sU4CBwW1sNgaK4rgaxPQgkoL2PkFpMQDfM0+oEWV1iCVT0zA1ySgFZW2hnZvq5ucKIKHemtx2/q4rBC6SRx/miP5ATmQVnVyRAt8I61wcyrtbYKEBiiGx/ac1OTmFr1oVQhYlko7Xx8xYRGb6GZ30XI4OwyZCD6UZRpSaTsxqgQ0LfPhFP8h8JL1VdrIhUBVpX2wwJv+NN8lNuKplnfvzXpDIypt9HKAiGaH0c2X0fWWZ8MZjrrJ8h5ePKRhChpUaaNZBUQ0qwoi08BrqW/1Y2t5AXhRXB7W4M6mp1WVNpoEVHfvlc5wXOQ8cL7vhP7gdvGJXyAUcFZCpY0uAQsEiL5xdQHsHN8EMxTFwSNEl/SCBlXaqPYBt5bHlAQP/ImeeU5+V1u/OlRVWv8GF+YKnM5k1JRFC2L8woSqZIaRyceRqW7OeD3sKF0jrES5VCdEADdZVmmDm2w/OyhXquN1bD2gXnVYjkobv1dmFjyGuhIqbTxNVeo9ikpGDWv9pamVUGnb1ra2ta1tq2D/AQ1+QaLDaUWYAAAAAElFTkSuQmCC",
    "tool": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAEH0lEQVR42u2ay2ucVRjGf+8538w4pNOYhYIoFgQpFlyIoAsvmUKtojthstdlcePCpcT5D9z6D7jILESwYkQxQ221VfFS6MJU0YUgVWmbJnQu3zmPi2Rqb5kvyUQ6mZ4fzCqZTN7nvJfnPd9AIpFIJBKJRCKRSCQSiUQikUjcRdjQn0q2dyIx3d1HOS+3kwOzYad/5DP2d7o4P4XCGmOZDX4K7cuw48/ZRYDGgnxrzsLOBZAMM81+oHtV5XvnmVZeWCx3DAn5MgYsrl7mjW9etX9mv1DWPmz5SAI8+5FmfMbvrkxtnAVY/5/BT0HssKwOry29YicbC/KtBrGoNwwXwHPePDMKaMwlQCL4e8gQeQy81T5q726lJIoy4BfzzChHGGM/ESSiGa5Ug/wqC2srHCsqCTdRM91wCPVWyH2VuX3TfFU/rmeG9YOJEmAjp82MrL9CjvEoVT6fXdTbLyxqink5uHFUTp4A18UWeoSsSgXH01dEZdAwryebxMgVyQcNsX+FNwcNEWQ0b5wKk5UBQhJ5aZoMsawO9fZRe7exIL/uEm8diROTAYMJUK6R3TwBWkOaYFb0RxFRIDR8DJptL5sk4m7G7yt4RN5fu8kDFDjCTQXIM6wCtayK24oTDN1bG8zQD67uUvkJLIPY52flvN5+8T8X2LLinSDbbK2sVFhRhyP9LhmbaLhumZDBFOJ989QUCkyTkJWIeZdjiGUXcdGNkA05+BlsrcO3Z162laKU3959wBZ5/lM95j0/xj5+aGMVsjKmPn+0X7KHdn8jlmuabUvMoT2gsSBftI0C4U/xgGWU1CPaEEllxKyMz/ucZl6u0SDjHGE3gm81iNsNvlCAor26sSBacxZmP9EBc4AVdAEh82DiO5oWL9QV29vY3f8XtzTKmy/ct1FC4oBl6wEWfV7sEYPja4D7/+KOX2ONJMAgAMHDCus+fNjpO48LHVZdl58GabunBTjUuHaCjygWTitZGSSWqXFJG2v3nhYA4Mn3VDKoEqHALEVfAgcn2octry/hGQPcCN7Tmmax+iD7BAdjH2z4WDVFiHBiXOp/VzLAR3xh99+wyqFDz4xzN5XPHWXHy1CjhWtBiBUOlcpM5531ZWSz9HdlXOjy299X+FWS2Q5m9lhmgAwrui+UiK4CiFPn5qw3N0ZruBvVA/jIE5bd7q7llhLAGT8AXFganwvW0U8iMGO+UAAfrpKb40uAep245wW4FoTn8ZgPMUFCroSFHpfWAssATdDEZICgJhGAoNu9jL6VCQZnz5xmdV5y4/QkN9upB3gHtHhKVbvMQV/BW8TfTk4FfHk/dFc5SdPiUl0ZjE8JZDt/CGF66mOVcJztX+Y8mzw+E8TeRZzEh4PSaZNgb3xDZIu3MFv5vSYofYsjkUgkEonEOPEvgk7sAryAZOcAAAAASUVORK5CYII=",
    "picture": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAJcElEQVR42u2aW2xcVxWGv7XPPjNOHCd2kqZQRFVAVCItfUkLjUg8NmriXEp5KGNVtKKC1klVgSgSUgUqmpiLhFARCARtEgEPgQc8gNooNzcJ9jSRqGiDqEoiUdpKwANqEyepb5nL3nvxMON04owd23EcG+Z/suWZ4/P/a+211w3qqKOOOuqoo446/k8hU/uYCroQ2cnVv3W6R6OFat10j0aoysw9QFUQ0XSPRqPvZ+mwQ/3IVL3m+iBqRGmGpn9T3HefjFbzmIYAFZcX0dRhfcoYPh8CN+LnN/mLMKgYhkV44cIAT77UKWfJqKFbwpQEyKiabqD1EM8mV9DlhkD91CPGfEG8DErneVnzbGk7wdnuHeh4T7iMUlo1yor41oP6zeRKvlc4QxGwsuDogyqlRAuJ0nleyG2Wjoyq6ZZLvUDGn3kF1mZpSDbxN5PkFl8AEUzlgQEI8/xeE4Go6jB7E4ErcsfxLXJqvAj28ptD9O5DughYoQ4jVC5AhagBEyXLYlzPi1vMRQtfZg514EaqTBsQk8REyk3AqVPZS41ua/0P61CiS0JeiBowPk8u5OlXwYjOnSeooKKIlj1xBOWCKAokEZowKAEBFOEWE/NwKKFIFQOHq8l1MleqOkvBNGBCngP9m+UH19MBUnt1pWlkiypN1vL8kTb5R/Xf1/XqmijmYS2h1XFLpXYMs1M3AyAsSfWprXzPzRXpVacx2ZO41k+ywyR4yjaWyQQHbYf1d66BbdEbXOAWHHlappO12mlG1ZBrF5fqU3Lt4uYqm8t2SrH1oHYmW/hW8TxaOIsbs2fDDXxOz/B27ovyZYDWQ+qnlzLMc6xOo6k+tSI86QoEVbwYrAhWICqexYnhS/cc1psnc/WFKYCqdIuE0XMsAz6qBUz1FYcgwWFMkkXFErcDmDA9Tma+V3OqKotbGFF4RyxBGXfCIzSU8BLxLwAfTa9unfdHoBNMrl3yKL+0TRjAqeIVvCqFxFIiLfLH3EZOVjwg/E8JkIWgqnLmgzxdHOBAoplE3EhkFxElmkn6C7yO4XF2zCxVN3OXyqjM9BiIwKnbpZjbJFv9EF/wBZ7zeY6GC3x98AyfyG2SN1JtM+NimZtrzCNVP09fhYvnum+j7AH2jA+Wq7Iz61nZuSCf7tHoHViU7ZThyZoTU8oE+9SuOo2uTqP9/ZhcGx4RpWdmj7TXmvz6g9pxOuaHIrSkevWZnMh3Mxk1tWrzqWBcAnbV9cg1ESDVpzbbLi61X7uiRnapK1dpiRa+09arN3d3yLb0bRplVcP0RHivUzV7zaPZtrxqlGsX17pX15oGdvo8wRfw6tHiACW7lK62Xt2V7RSfzmKmGhzLzVnRsR7lbL2vnXW3F/Gte/WuaAn7NKDqQcCoEATi0ruU4mV0tfUq2Q7Zlu65sifUjCXzzQMunvnn9UNRI73A8lAqV+hiEbuYqNJRiovncVP1hFSf2myn+NaD2nl6Ja+alfw9dUi/gqrMhifMjgAZNdlO8ev2aYttpEcsLb6AB7CLEfX8x4/yh7gJo+BFsFMRIdWnNleJJfESfivCbeq4KbmSn6w/QCbbKb5Snl9HATJqMjtg3T5tsQ30mgbudKN4AWMsqDKA577cJrnfjfKLxDIiVdyVRFizU+Mx8lETu9wFvC/gNRAKA5TixWRa9+uGXLu4q/EEc7XVWvo2pFskRDG77RLuKg1REjBEhCiJKY3wQG6rvLK6RxO5jfKoG2R3ohk7mQirezRxYruUxsj7PB6PAQRFUKLgUZNgz9peXZVNE946NzMu5mrIp/qJsp3i23p1l23k/uLZMikx+KiByA2x7fi9ciTVp/ZUmlK6R6P+Dtk2kQitFRFOdUqx9YBuqyavoFESIzGCYkIRNQluTMBz6SyGNXN8C6T6iXLt4lIH9Fm7lK7ieZyYMinbhC0O8tixrbJ77BwDZFVDukejbIdsa+tVEs2V71VESC6nq/Wgjgi8apew040SCBiFEDcRuWH+osqNUZIPhALiRnGJZax9O/D0iTvla2TUzJUH2Fy7uPUHdbtdxvYxEqq4RDPWvcvOY5tlZzX5scImmyZM6AnnCFGSJ0ySX7mRcqdXFR83EYU8JwqDrBN4SAyqhiAQFQdxtpEn1u/TR+iWoEJ8bQXIqMm1Sz61X7viRp71wzgRIg24uAnrBtmd2yKPpfrU5trwtaq7iUQATCgSQpEAFfJLsT7Py6U8G15Kk89tlv7SCN9ONBEpeFGiUCDEjfy0/YB+RDznxFwjAVRJ0C3hU3t1s62cTw3lqJ5YjnUj/L6/ktxcLFImKHFriYBS7uaDUaU0Rt7l6Th+r5xLZzHpHo2ObZUdbpAjcRNWIQQHRCwKhj0KLcFd2hKfFQGkHIPfXndYb0028RtfIFSCU4ibiN0wL/sSXRlVkz05hUKnlggtxAio4hPNxNXkM1rONbLpcoMkinjA53lrbFLlhlETs9YYfuQLBGQWBRDB+DwYQ1vkOIyhJThQCHYxUcjzytiLdu+AWmPoyUTIqJr+DtlWepcfmxhnFxG5UQ7mz7JpjPzFeZ6IdmYxRzfIQGmEB1GQCBWBUCKYmNUiRDNbkanU6uv2aUtkeVMiWtRVRkwKJlkek4dSufkQLUbwDIZh1uTu4830SWJOMe2Gxzs3lN8j1y6udb9+XBazLNcux8cSog+3XF72Di3BHtoihdZ9+nhiOT8rDhKkbNBQbVhVgl2EcXk+/eIm6RvflLHTGUqGIgFFREAsiPLPCyNs+tNn5Y1K/654tYnli1vlterfT2yX0onaH/UAL94rP08d0FvtEr5ayUCj2ckDaq9FmYrPBDEEd4Fn4kW0tB7SDbM1KjMGox4JgSBXaHGHgLEWNHAk5HnQRKy46LHj6UzwrJoCOIsYxUwSRUwoIibm+yZ5bTYGpnOINYDPE0QmDn2itR9ZUwCTp0QDeaR8H080PVYPbuT6L0yIvLfEUcuT1aM+MHRlAUS0siIzlDqk++OlPFIYoCiQmOyGmLdDBaVkG4n9CK8PDPFXVRWRS7vSttYgIpNRczTwjdJ57kg0c1fpPHrZSGoBwDYSq+OsKg+d6pTiDlXDOB4y2X7g3T26vGEFv0bZaGKiBSOBlJuwGF5zwzx67DPy51oLUpMvSlbt1d3Trx8Llve54QVi+QYQGD7axgmQMBH5KdX8Mx5pzRdcoUSWqT1DzfjtqoWAbCeheqxWRx111FFHHXXUUUcV/guRNBykFWas+QAAAABJRU5ErkJggg==",
    "light": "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",
    "import": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFKklEQVR42u2bTWyURRjHf8+883a3LbQUxINnL9ST0RIhQD9iAkEgetgaw4mDHHrwakzU7RovHj14wcQYE412E0MiAg0EdgnGEBJNSCRGveiJA7bY2HY/5p3Hw7a1FrZdutt3F3mfyyZ7mfn/5plnZv4zLySRRBJJJBF/ZFVNZkqD5d/HS72qNPRfDGHbIl5ED36je20Pb6nSh+NMQeQrsmrIiY+zOybutEfg0Hkdsj0UTYqXTciY7efLQ+d1gpz4uKdDrABu5xEQFSFn0qSrf1OOFqi6BbwYJvef1e35DD7O6RArgMEMCqDQpQ5dmoKWCKNK6NOEiOj/NgMKhVp7RvnehAhaA4KAGLx1aNwlydCecPcXR9qyCrQFgEp7xHZSBpAASAAkABIACYAEQAIgAZAAePQBqGR0lbW1pUfZ1rfVAkdINC9ED3J9Wg+g9W3ZZn294QKBVHkz6GbMl/nNl8gWRe5kVU1OWmRvqUp2EimMYB7UVjMQNj0FsiBMIpT4tGsn73vHWLCd05LmyoFzOpAT8VlV0wrxmTwmlxMvFT4LB2pt2e2clpArL1zUndqEqbqpDmamNMiJ+IP7eD7o5mT5LtWoTFSZoWK62GPTTLcEwpL4/LhEI9N6JtjGa8ttlWcoh/3sScMpEdHhAkH8RTBimxjwHhEIROhy87ggzVDTENaIt328Xp3DiRAKBChGFfDsiH0VyGfw2ayatOWGW+SH1A6s+prLI4KtzjUN4T7xlXs4kVrNUo8PUoRugXk1fI6qFAv4+DJARHPApcMy78q8Ei1yM+xbBcE8GEL3YmNpOlzYQHwaA8z6RY4Xj8jP2Ulks/cJm58COfFk1Xx3Qv6o3uFwVNoYwsWjUl6vWJUrGFSlOCpuXfHKbDTP4WvH5GpmSoNcE5cpzdWApYuM6ydl1pU2hjD0te5aWq7s/VMek+rCI6Ij0/rxhuJPyM3hq2rz4xI1tbOgRTc+ORF/4JwO2DTTQZqh6hxOzErnXdiHjUr8qAH7tcQbXQN8UJnFCQQSIlplljRPUuXDsI+JyuzG4ouj4jriLLBc5K4fWz8TbC/PUuasCE+pA1a5wwoVynxhe5hoZORbIb5lGdBwJig+SGF8taZ4bU+CFLhFvEhtYLZafMsBNAIB8PUyTzVe8VsCoEEI6++BYhK/ZX7ARjWhU8RvqSGyGQhxi99yR+hhILRDfCyWWF0ISnVV8YvaIX7LimAjhdH2MlT5iwhFbS9Wq/GLj9UUXZ0JpRmOuAUuBCkC24P1ET+1QzxteiC4An3ssu49dFlHh7Nql40WHpt3gmtOhdmstsWib+tLjeURz2dqp8COBvCfznZwZPK1upYfx0OroLbpGWsc/baNWmBjl3Wvc/SGAbfK5c7NAmN42vaw7cpHXEMk2ujOQNalN4kMPoPd3c8nQTcnNYKoxF8ieFVEBO2cwa71RwwDQQ/4MjeAV6++KL9n31VTzzarCyCjGuRFouEL+k7qCd4r3cUBxtjOvlDVCFWPS+0irMxwiTRHR0bw9W6p6k6BQVZecR53izgEETDqOmfU6+S0iGAr94gUDoaO/pzIn/WmQl0At//NjltBiiE3T1npcPGsOE2R7Sbl5vnVWeZVVaROHagLIM/Sq+1vebs6x77UTgaXfLwOL/w1DzIqMYcwURyV0nhtCY8efh+wlDbPTWl//25O+Yh+70C0MzGIoN6gQYivLjB1/SX5pfmPMB7VPcCac0dzO0FV2ezta7uiWMDH/flNEkkkkcQjF/8A1VuRK0HRmqwAAAAASUVORK5CYII=",
    "send3d": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFLUlEQVR42u2by29bRRSHvzNzbSduUzehrfgDgEXZIKUtKlLipALaNLB0uugKiQYBC4SEeEiAMduyQEhIfQjYVF3YC1AhTSraJA7dIDUsKlGJh4TY8lLS0NaJ753DwkmaNolx4vTabe5PsizZV575fXPmzJm51xApUqRIkSKFrqyqyeTVLrxvNvdm2Weqsim8p8fUA+j6Wvf1XtIvey7qpZ4RPbL0uzAlYZsv9orffU732y2MmgQtGoCJw9wUr030ySedVzQ2uUfKDxyAJeb32q2MqKNDy5QVDAb1WvCCfxks9svphWsfGAB3mN/CBYT2YBYnQiUXKIpBbSsmmAkXgmmI+dIS85VhEBwSlAhsG6fSQ3qs2Ct+GDnBNMS8WaFdQQgwYUMwTWG+gRBM05hXFNCwIZgGmHcrDr5FAEHDjQQTtnmTwNwFQcWAC5ieB6FoeJFgQjRfjrdjghIfI1yySVAIFJxNgsCEwlGbRLC4sCCYMMyr4sdSxOam+WyiT15XxSytQNQBwraJQ3J2bpqXbQs2LAgmDPPx7Xj+dU4Xn5UXURUUD12WBF1W1XzXLyeCGQZrgdB5RWMNBZDJq63V/PhBGew8qTFEVFZJhDkRd+i8Jor9cvp/IYzosck9Uq53K23q2c8XBiToHtJnbBsXoLr5TF7t1seWjfsyPdlHufOkxqpCuIWzrZzqOq9vFAYkyKqacAGoSg40/Y0+bDzOAu3BHEE184UMrqdn5ZG/W5MvSTk9pt6qEBwSzBLE2zjedUEP5ETceiNhXQAyBQwiiscTNskO/ya+GGw184joWtpYSHR3QDB3LJFOPALr6AP4Y+f6NnbrAlD4sRLKRvnNlfCNhyWgjFKOp+o3XwWCmY+EsgoqglW4CrDrTzS8KZCrhNxYn/zkyrzjJREvRSzWTqw8Q378oAxmVU095pdC6LyymBPe9Fqx3jZi8e3E56bI75rhbDZbyUfr+f11r6WFAQmyWTW5w/JR15D+EO+guzzNr8WDcoasmhxoveYXc8J8ti88J8e7hnRysa1DcmahmGyuA84qKwdAelhHD0yodo+o3z2i/oEJ1fSwji69pt627nkE3D0dFpLQPT3FuQdtbUg5ud751wxtGTa5IgARgAhABCACEAGIAEQAIgARgAZLqe247MEAILdPb0QxrgwCjz71lbblRFyYzwt5DRpuD8GhOEDU4RB2GC/8/oQaAdcKiweXJ4yHMTFiGEyiAwt8cbmfqUxe7UadJDXdQ1JA5VQnJ65rWF/14rytSlLgjLO8VexhttKr8AA0KONV5njnOU2mx3T7fdHnTF5tJq+2cm+v/tfSm5vpMfXIqtmI313s54YelN6vT3HW0O/asq6IHrio+3yfLTHL1dnZxqzZNWV1wyNekq2jnzKBSICqVMspUpXeB8jux/F2pvjctnJUAwhKTIvgVBERtHkGu9IfMbTbJLhZvgeOjD0tv2ffV5PLiVsTgIyqLYgE6WF9L7GDD0t/4QPGeM1dPmuAqsNPPERs7h++pYXDPT24nKwMYNUpsJv50RWe92/hI4iAUZ/mXqIEEcGbmyJQ6Ir5pHIif682FVYFcO12dFy1Cfb6N5hVmtz8/KYCCLxWEv4NfvE9bqiqyCp5YFUABajU5EO8W77O/kQHu9VvSOm01lyAGLygxHWEV4q9UhqoPDsQrL0SnA+bzrymUjt5wQWknA+izYlBBHUGtTFc+Sb5y/3y80LluflqgBpvpkqtENLj3Ff/6ymO4+ob+UiRIkXaBPoPQhelAXt+TWoAAAAASUVORK5CYII=",
    "move": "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",
    "print": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAEVElEQVR42u2aO2xcRRSGvzMzd9frPGxDRYFEbSQaI9mhwEVaJCSkdYdCQxBpQoEUUsD1zUuK0tCkoUYUNg01QsIk2AqyZRQpFZRIAQEJxPhxd2fmUOxGQYAV7/re3Ti+f7PN6s7MP+f1nzNQoUKFwwwpfQXV/a0hotU1HVgLUJUprh5v8Iex1DWQ73m9zv9HxLKzsSSZL2uLrjSzF9FZ3htrMbEeGB3zBGBkz59ogyZEaWNeB240dcEuylw4GAR0EWiIwrMWc0zRngxOUQSLEpMy9+gG4GNtJagSFET2TgBRCUaIeqAJ6JxapHP7Ir1xJ6VnKXPYs0BFQEVARUBFQEVAyXWA7q+kNHpgCfDkolAH1f4Ob0VKrlXKIUBEU01NneMPgG8NdVGIPXwhGpzx5L8I23dQZJFmPFAWkAFLkvk6eirQ+tXgDHskQUENViL+zRty5W6TBVNWX6A8F5AsNnXBLkn2M4QzBieKxMcfPvqEhg3sfHxLLn5ZlgocWEdoVlO3JJmf0Y+u1zh2psWGF4zbRQEGx4j15N8/z+TLAIs0Y5ldodKzwBLzoakL1rD9gWf7tqXulBh3CXooYcOhpxZlLkxyR8tuiZVfB3QPsCzXNpTWW4oGwUVFQ0fyEun8+oSGjbTO35Ts9qymLpMs8jQUQosyF2Y1dStyaT2Sv58w6iw166gZR80YnKlzPGmx+fmKXLj+0G14KrrC/9MqO6EXXxWifVQveEY4iofVZTm38fB/VHjaLKCLpjYtNP/rKiVH/AoVKgwoBqjKLPO22IKKyADqgicb+x20UvZcoJu/ZzR9xpG86/HOdGr8vjeuEC0jJrL5xYrIeqqpKbJCLJTRVFPzNdRy5Ks6Y69E8gKKzc6IzLN1P9CavsWlHyGVotzBFXn7mUic0XQUeKnFAw9RtZDpjgbHyISgLyD80NQXzeKTOhpz5OppOEFMpMeJ6C4mGlEMlthbV2loLmBy5HqNI6cDLWSfSyiKISGw851h+7WT1H7PmC9MJrsio3PGPHRU3DszevmzjuDxBdySk5zN1TW5+udJTU2n1/ykCCZNzUFOi4W4wJSeG2swbiw73WcwY+SoiT08iXkcEoiOXOHR85mbcv7+0AhINTUZ83qC+bcN9cuRluiAGiyCRkvNBPzCGONnp7nX7rc2kH29AdKz4zkTP1mSI4ofqLpWlIQGbTZnVyT7pt/u8b6CYM64AdoRX2DO3zNixFuDqQ8nCyhi2GpHjmwljI5HWgOctWp3rYgg9wAmaergCOiOvjLJNqb1wzcCrQuBtu3OQqX8GCDBUreB/NMVydY6e5EBxYB/SN2/uCtr8kl7mFl4Sk8nR3lOK8ncZ23ghil1C4wIfUtmGa7ULY6CfiWzG77ULYyEviSzG6bULVLS9iuZZZhSt8iqsF/JLD25mXQePP17tjdsBKLWGRXPb6vLcu2Qzxa1N7OUImd7w0Y1W6xQoUKFChV6wt8QyijiH30CdgAAAABJRU5ErkJggg==",
    "printeye": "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",
    "printsize": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAD70lEQVR42u2Yz2skRRTHP6+qu5Pszq4H2QX/AXHxpOKyhoW4J9mLt97jSi6eBdkfKjppWRBcPHjdq7fZkyAe1oMOSHLQsAdJLgoigoLij2R/ODNdVc9DT5vJbEw6mAxJrA8MzMzrb3fXq/eqXj2IRCKRSCQSiUQikUgkEolEIv8nZFurIqBHYJSy+0Hk2rFHZZZz7VhUZdcRcE4/mEkYTFt66unLYRq0ZUoB7jOjy3J9rXEKqKossCB3MG8K9lXFH1eC7JQtBzS/FawX9JMUf7VL8RvoppSQ8VC5LZf8rC68lfLYjZJ7hz78FSXjBH3W77yEXgQopAiPOkBVQJjlSitw/DuDfTzgEMQoGgRCdUOMIGZkcXSbH3jg7IA4Q5oG3NklaX9VTzRAMhYzGtSlIBmorUJIxZJZQ2oBAiWBwdB3QsJ0Wn1XQA6Y/R+nWEHUwsnxCEke/WNK/cZsB0tmA4NuYPDF8JIXDdlcoETRnufhhwo9xRghhANkD4AZnV7F+B0dMMwbEQSBYMisMvh0UYr3AWa1fdWQzgVKBB4uSnF9VHsw7Nmcpwyy2QFUi3kDB4y7I0BrTtsJQB9adphfCnJe3zhlyf7oczKdYr0skRNsY5+kvgmm4XYSulK4rhSuXgxHHOS6UriSlutK4SD0NnSi4/ZJ6puQ7NV20+InHc7Kk0oIoKIgrmEBtff6PYyA8cJ6h+PDE4bEGDIRUENSVmeKyektqQFN9sUBQhhsDtGK0zytKCL4a47+CsjPwGuLcvNem7bUM7T/envN0fvGYNdpsBiYZtUUJteOzbVjFTmjG2mYgCS55vYXViSnY5bkxt0/KZ/tsXZmSRY+yrVjV1mV08N77L/+nbs9fnjOYF+xpKLgt3NE0uzELH/VldM5bU9XJYhBCb9/Ke/9Oq5YlWIADABqHdWLTES/LLfK8/ruj02Gl+yQT6I4hPDUrBYXqn/DYsC9bLCpw39+Vt++YDDWjBQZ9X4rGN1cohL2Wx8IViB4wjOmihTZdQTUuSWo9fQR0ssGe7l6gCPgFARB5jNm5humETIBvRmpXqqzDEarrVMbFUKWKXWoBfH1/RSnDl+704yuxI6B30X3SSegr6+TjfcngCR2i1LYjLaNcu3YLsWawMcZLauoVwg6stpWvzc+uzqZTkZfXze8NriMY4mn/+0Mx75WVblNHraMgNqQoa+XPDhlmbpYn6oOXzuk6gUIYjzlCvj5z+TKgwW9b9iyH7AFL2jxvJC0HD2SvSsaJ+yEzA/4fmlZbpWoSrMGqar8WxPx8LaG2mbXTdFccwv5oR/7bS4F5Cj09yORSCQSiUQikUgkEolEIpHIf+VvmKn72hOpt74AAAAASUVORK5CYII=",
    "printstand": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFh0lEQVR42u2aXYgcVRqGn++c6u7EgcSIJuLCXonITEAFwfzBqDDgjYs3HRC8U1iVZcULWZcVekpN9EIURFDwzj8w7ZUXKnjj4EJiUNllkyi6rChENAuBmJ+Z6qpzXi9qejKZ9CSd7p6OP/VCX3VVnXqf853vfHXOgUqVKlWqVKlSpUpjllqupZZDsqaa/nfju6WWa2rf+YYla2qfR9hv0nhTTY+0ZG6nnpzaoadf26GnP9ypdObca8cHwsZhvM2ksDQCbNdTO4x4P7j7PLW6iAiIFB8ayUt/IPugbWmnC6LN7oihXxcAYU32uTaHl4zv1J4ZER8z3IzhCSwgFBZfwnkaBo5IfkjohROEN44sgphWK5ljNmCmXzaArnHbHc6G+nLjjsCCBNEwt7x9QQDhqXlHQugBooyIZhwlCFsL40216kdp3CWKvziSGcMoyCJIhl0s40chlSBqBLJDDnsxx737if3jx1FHxHAAJJtm1s9ZWgBMqlXfiL/PsEcdta0QCWTdHr/UqW4FiM6Pglci7uVzQRC7w2x8ACRr0l7q8eXGPbWtkYJAHsAwGHaOj0JyeO9p9ARRDo2z+WbtAKzo8du0Z0uN+KeI/uppbI3kBPJgmAFuxJlVwoLDJV0QYC+L/O39ln45KAjrt2qbBrfcuCM+ZPCgp75lbY1fFEQGekuE5/dbeqgLYpLDSvsAYRcz3mTKuqG+0nggIxLGZLwXiDK3JKwjkHdAby4HUQ7V3a5t7TBUBGzT3us98V6hhz31a0vjsTDkKc1f1q8KoeUgMhFfT/CvfmxPHBwsAhaT3Hd8cavHPe6o3eOpU3CGSJ4vznxG6d6No6JcdQIuAciwCMiwesIEAAXzn0Xingbx/Tlms17TZtIbi+mYWuZxdcG/A50Tgc4NoBsd9U2OBBCRgAiIGAVx6e61gbJkFkyAM8w5vBkJhnkRCOSnC05/I/QVuP8mWF76tAxhK8vqS3rJaT13dcbpKeAWg5sMmxS6wZFcOWIoq5ll0Syl2eKMoW+FvgR9biQHPeu/uJY/fr+8Gh04CbbUch+B28yUVvsoGRCK9agPuv+NxGxTTX+MSdvMEQ2dBM/NDbtd+eDBoZSGsmXNC0cNR21Is1Nqc1iQqt8vSBtBDu4bygIntxrc7PB3Gu7uQBHL+TNxgeJfgnfq2KcwcWQtzI7xc/jCULardaNR/0+kcIZCwkSt4NTf91v67FqavSwLIivLaICMnzYYG7823FUi5AkTtZzTTzXgyfVc5T/geL4WZntpfNWbmeaYDXOWFgkNaQV8gzhnaTHP8YClcRzmGX/5+stTBaACUAGoAFQAKgAVgApABaACUAGoAFQAKgAMt+Bx0R8YkmU92y2vOcV11tezRnSExo3MuJn6+EXMFGnMGyvX5y1gps/sz3l/z0KoNfT7J8MejOjutuzSM5s8Cwpkq/ZMwTWW8H8F3PXgrhBR5Q6TAK7Ypcc3eRo+kK26jO1pKLDF/snDJ7A0LsFn3GuCiw1Pq3V1TvIasE2E85a6erQng3WGrddSEBhCC8B895oLPECGw/BHA50HDlh6sKWWSwc8JGHDnPf7CFwG7zXYMNPhJNb3iBI6z6OVxyn6vNvTINI55lm4+WP2/gBikEhwg/Z+amnM+GkD2I4OpwIQywjo5yf13u7u736Qcs4UnvpmUZvCUJO2G3sOSGiowOYNmxBRQ26V26UEpOFcJAbhwmVLgp55FaxbLywsbmQaY1nNNkDR4Wsij5dlY6Q8AbovbmP2hQYbHylY6HsMD79PHklYR4eTB+po5nY4kzKrQXKADTUFLiae7UqfcCR3BDoaQ3UZHTUz9L9A8bcDlh4fdir8dWvIitBGcyC6PJU1Tt9HmLJRH5utVKlSpUq/N/0MfI+xXfjlW5QAAAAASUVORK5CYII=",
    "printsave": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFEUlEQVR42u2bS2hcVRjHf985986keRgrRRRc6ibZCKFNJ6AjgqCCy0kXXQk2RUVEUFvB5sytXRTqQl21DeqmdDGzcOPGRQspklQkIoUEfIC4LQj2lde993wuZmJjzaN59M4kvX+YWcww99z/73znO9895wzkypUrV66HV9Kqhp06M0O/9DGtM/RLXYbThwe7OvP/z1rXGZmqrC4AOKjuwJCe+mZIT10a1Oqh5d/t2iFQVheMS5QM6fES9Fy2BB1KiiEk5va7kxJ9MaDnwik5Gmd1TyZr8yU9sV/o/hZ8R8JsnLCQLjKbWIqfD+nokSk5GmcZCZK9+eJ3AntTFr1gmh2gCkYtBeOZG5mQk2NLv9nxEbC+eQAR8JKymBr2nB/S0SPjEiVZRIJpvfn/QDBZQzDtYb51EEz7mEcbr2whmBaY9ytnYyONpKyZRoLJ2rwhNPdAUMGgpDeaILQxK2QDwWRoPg7pNp6Fz0AvWYoopIp6SwHgiqKHLUUB47OCYLIwr5AEdIUxd76clJPv6b/tavNdAR65KtHFmDtvWgo2KwgmC/MhXUHC7NikuDdQFYFghQzonTpzVT4565kbuR8IA3oubCmAitbsBsyPDOhIiIjqKokwksi/rO8UJ+Tk2P1AmJKjcUVrtiUAnDpTl+F0UE+8JHSsa76iNdvNk7redQd5LB7QkXAdCN7Qcb6k7v26DKdupcfrBwpAVSIiLat7whBcbJiP07XM16n4F1bp+Xs1JefjsrpgDQiSEqeWPWdK6l6MJPKbjYRNAahQNwiaEjwbUNyXsJAIYtcyj4hupI2lRHcPhOVTpBdMqsgrANeZlswA1JnWRkWjf6TEicFa0Bg0DuncsvnVIYSmGQkxiArGClwDeJx+zW4ISOQrWrETMvqLknxkKUpAZxjSHSbM1SbFjTh1Zivml0NYygkJ8x9airbRVlch5nbtKaYvLuWjzVx/03NpXeqpU2ciiT4tqfspoPv5hLnfJ8VdQJ2JqOpWzS/PCRWt2boMnympm7rbVvXCVtcTt1RMRBJ51JlJiS4Dl5dHCETbWrPXZThdsa1G/awtAbB8OFynT5ZC9sGtX21/W8H29E49szX97W4rs0XRdlUOIAeQA8gB5AByADmAHEAOIAfQYul9LpftEgB31wkauyAJgjwzpB/0NB6xNbOTK0GLOjwA8QIeVBTvgX0GG+zqCJihXxq97s8arBGCEIwp0GNBv/6e039XtGa3ayWpPc8JqjNI5EtafVuwx4FO4EJIcmyc6kLzmICyq9Uc4wPqOsvqHt0R91zRiq1ozaIq2/FavrlZVhegzmzHde/e53ZGd4ZZ+UFE2tZnARE9qKcOeNIuJbxW5KZvV88pe54Wgu4Jfr6CSIqqrJVTZG16VemDoBfzlaVwWPF4Fm8o4pu/1TY7+K0G2WvowBP/oOihSTnxZ3P/wm8oAirUTV2itFdHjxXoObzAzUTACLa3nceD4jVhNinQM7jIrbGyuldZo8pcFUBfc/9PkdcSFhJQATFK2uZTlIhAEHM7BXkuYL43ktN/rTYUgvWLFq5Zwv0p8wvaOMa2E9JfGlAsJiz8llC8o6oiq+SBYPUd4IpHVQpUP46ZLRXo6VNS2h+AAibwLN40yFvjUp0f1hkLpBuvBJthM6DHejvoeV3xvR6P0J7ToiDqEbUEfpFbtR/l9K9LledWgMqu+mfKpp4FVKVM1e4k7+Pgt9bzuXLlyvUQ6B9xooxh6bm8twAAAABJRU5ErkJggg==",
    "printship": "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",
    "printme": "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",
    "s_export": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFBElEQVR42u2bQWgcZRTHf++bmew2SRsDPdSTIG2aJgeF0EIPGip4UPCY9NCTYFMUQYrbSIuyXQ9Sk4ptT02LepEKm4MXLyJtSfHiIR4q0WwtSEEEDxabJmnTme97HnY2JGk2icl2dpPOg73Mwnzf//fe9773vZmB1FJLLbXUnl6Teg2seQzdCBMo3Yj0Y58a6prHPHZN6+eMhMX3+gB6Zs8BPdf5rZ7bd1XP7ju88L8tuwT0eq8vh8Yi/aTzIM1yjcBkcQq+wHT0npwoXdCRnkCOjYdJzckk6fmy+I79tPAdSpbZKOShtczaiKx3Xoc6j8qx8VCvJxcJkpj4Qiy+2fseaCdUh8QOUBSDkjGGWTcgg5OXK9Gy6SNgVfFlNwgOYc5Zms0lHeo8KofGoiQiwdRd/GIIJmkIpiHE1xGCaRjxoIAmDcHUQbxbfiYigKDJRoJJXHxgzBIIigGc3gPAQ9HkIsEkt9VpyHbfENpzqF4la0CxKI6MB3AD0SNkjGBwSUEwCYmPaPUD7kdfSK50/LFxVQHdIe+XrjBt3yZjvKQgmJqUt6uL95mJLktu8q340PP45FWc5jHyQekis25gTRBGeoK6AtAi3nx5u6r40oCO9AQiKMiyiVAKOD2/OyODk5fXBOHYeKhFvLoA0DxG+rF6pvNVWtYgvojHX+O66o3v3g51pCdYBYJjm7mkQ3tz0o9d7nj9RAGoIhRQHeraRcAVRNoJnV1RfB+u6ha4NBLiA9EKEIRHztLsDetwxytSwK03EtZHbhQjoHjRi2S8nczZCJHKBJYVXw79/3FKixPdEggLtkh1eGLBvAbARK8kB2AiFmPkD0IbYYyH0xDVkBZvw+KrQmgyphwJGiJoGbq7CUD3mCYGQAo47cOT46USoZ4kK0KrH7AjCJixRcmVBjSP2Yj4RRDmc4IdJGs8WvyA7UET01GR525dqeSj9dx/3XupjJaTjwyWzupwx8+0Bi8zbW9LbvJrzWM4jW5U/KKcUMST/tKwDneMLxwrPkSsu6+xoWJCCpT37hO3rgHXFl6nUOPOTZztl44Vd3W0boVQJQPr9V7/STc1n8RYfq28A2PJ9PBqPFZiTdFGtRRACiAFkAJIAaQAUgApgBRACqD+5p4eAIv7BIZQQXSPfrp3uxRwSb4v5NfH2eoj803Scn8PduKa/K0dAd0Vz8pFPDH4EiAY2nwP5StO/vKvFvFq1UlqOADzXZ3c5DdM2XeBP/G4y1R0gZ0PcyjE7fOtbZU1rvlnm/XzF57ZHJPuw9MinipSk9+Clpbme33NY2py38o8a/kC2GZ9i3Mt815T1hVB9bOuA0S2BSs3kaBx16k/t5umoJUfJ26IYFWRlZKqrEjvNAJdPq3uS7LmCA4I3T1QFz+g0sZxdzwfY9rJGnikPxHqYTnx2x3NY6SwfHKtDqDY50n/qNWhzo9o9z/mXhiBGIw0dvnsVHEa0RYETIU/ML3rdRhz1QBUXwIToxXvvsGcjVARBINVpbE/ABBEfO5HFuElMn+3ySn+qbYU/FWLFsNNAm8/s9FcOc9uhuwnlm0mwwP3O3MPZlbKA9UB9MU1+bD5kJnoIG1+F1br/JnFmnIBGHwe6RRG35HCnYf6Kx4s//BUVttGRFA983wb25reRGkjAlQbE4GIIiiBOKa1KKcmb62UALd0DVDty5R1vS5f3hJ7vc0lv3rmTy211FJLLbb/AGLQhTs2dWLyAAAAAElFTkSuQmCC",
    "s_picture": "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",
    "s_import": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFHElEQVR42u2a3W9URRiHn3fO2bK73X5jUElMEDBBE6KJRSNiWm6aGEn0AozhikS54B/wyiw1/gveaGKMiV6UC70ykga2EYHQxqINxA9EaIlpaamtu92P7p4z48XZQqHsbml3z27LeZPNJvuRmd9zZn4z884LQQQRRBBB1CGMUZgB6+77YyZeVvXZphZ//cI+Jke/ZWr0DOPD73rfxdVjMOwRJs53MzWaZf6qYeZXw8IfhomLJ7zf+DsdfCZ+ShAM2uonEg4zn1wknSmQWtAYOclvP7XAYe3ndPAZwGFTHAlNFBwDYgM2rquAEM0qhIjZxCNgyGtPyUWaQgJ4YkXAiMa4xu9ZWR/TMdpZ8ZnUZxWoDwCRhlnyNvmyEwAIAAQAAgABgABAACAAEAAoGXaVEhyqeLARQNfsRFeDtuwq7OsN4K7oaC0g1KAte/15vSGLf2IfEo0eZDH3F7lkHJEpjFGI6Oo9+ZPCUI9i9/K2nKW21gxhPR7gdepm+Eue6PyEQv4grS3HaYqdZfxcByIaY1R1xJ9SSL9mV/Qrthbbams5ji1nmbjQuZ6k6to6aAYsRDS3+l4mFj3K1EyB7KLLzGyecHgPduQ0Y1WAcFf8EZeJ4c9obXmPqWmvrenZRTrb94Ac857+kOX/KiAmhmWBNoJgIdJEasEhGumma50QHhTf0foBc0kHkRCCd5+gNRjTXodl8LDGxBWzC5dYSI/S1W6jjVM0Kpv55HohrBQ/O+cgRc/SWhMJh0il02jztQdrSPsHYMlwXuxLU8i/QzozQnvrPQiqBAS2r26YDg09RLwsF68wZo509hA79v8OJwXp1/5OAen3RsHOAxPMTPaRyVaGoJ5bLGtW6ZzCGKG31ykrHubI5PrY/XoCY6y1iq+CB/RrzIDF3rfmmM1WhnB1sAsRgzEPWX6NojnsbWxuDX9eVnw62cfO/SOYhI2IW9+tsBxxMUax90BlCO0dg9xIhEElUWr5lAKN5m8nxa1Ln9LR9n558T1F8b1OY5wFlkyuEoTW2EuoyHfA0xScotkt9UTyPBv+hpbYCb/E39+Bat39iWjGznXQFTlNNNLNfNJBLYkxnph8HrT2nvzyURDZAumsRkT5Ib76AFYDwZh7Alf+11fxtQGwGgiVwifxtcsHVPKEBhFf24TIWiD4LL72GaFHgVAH8f6kxEpBMLqwTLxbD/G1M8Fyxjh+rgM7cprWWDez8y5gaGm2KRR8F09daoQArvzQyeTP33P7suHOmOH2L1e4fr7b+03CZlNHfFkl2MTIPiYv95Ioih54XOoFjZEVp8JqpM82XAwMWMVqUdlYnW3kV02gbtQy1lX02151CmxyZB85t5mQjOHmdcOKli27iIRiJK79iIhb6c5AKl5GXH3BpuWZL4hFj+K4kMv9B6LBCIhpoMft9ceyOohFIbd4CZ19l+37x9FxVSptVg6AhYjLzfMf8dSTHzM544BRhOzGdmvHNWjtsG1riOl/B7mRfZOeHl3qlqrcFCiWtapDpDIOIIgor8S1gUNEUGJzZ85FOMDuaBsis6Wmgl1xm6zUGNFwN6mFRW/IN7gfehJdYtEtpNLXKGTS5XxAKjro9PA2CuoMnW3PU3DuT2M1pvODZUEmmySde5sdrya8q7wj7qNNAS99LWx7ZYrrg6+RtI+h3TbyTt3qelfhgwalDOGQJpUaYOcbfxKPq1LiN/ce4MFzx7qOw97d2wY6qPRQrB7RBBFEEEEEUTr+B405if+SAXuqAAAAAElFTkSuQmCC",
    "s_ship": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAGyklEQVR42u2bW28bxxXHf2dmySUpKTbsuHWcwLHaIje5D0mk2LKjmkoCGP0A8kv73G9RWAH6EfoplLc+FDCKQrQUXyO7VZvWjYsgjQtfgLS+NCa5S3Lm9GFXF0aUJavSLkppnsgFwd3zm/P/z5nDIeyNvbE3ch2qsgdh9836eQPA11ff5evL55JrMzaPRzH5EKim95UziPl58nqK3QRAU/2/h9OT6GwA+F0EAI8uFMC/TSU8xD/DY4josjT6GoCeN4god90wNniVMFTUnu6WRl9nQBqk86col0OcE1SrXdLocwCp/qliBKIWoON8PlPMwwdMLvpPgj1Juw2djqdQGKZyZDgPHzC56L9yZJhCMEwcK6qegXIRa8fz8AGTi/6tHWegUsSrBwEEVM7k4QMmJ/1PpoWQAoY4BvQUt38bZu0DJtNNj4jj/oUBlI9oRoBaBEMzUkrhjwgP/jjxATX9mAHJrk/3vUE5/D5xSxFJd4LiKJcMuPeT97V+BJAG1fYTlEsWxHXB8X6VD3yTmQ8E2QFIg1I5g/crGZFcNEQxKGPcvzCAnK2nktH+ALBa/xFjRHES9BIDESFuKeXSYby8AdxIAWm/SGCV/kuHu/W//BFHObS0/USWPmCy13/4Xf3n6gNB/vrP1weCjJqeyq1Ph4DRNfpfnv8lHwgP4/e/iepN+EQA9/8nAVXD7GyAqoVpQcQzIK9SCo/Qavu1+l/lA5WypeVOIuJhyqMzFp0NmJmxO9FB3h4A588bVC2zswGQBDw52UHEwbTlX39+k2L5FwSBQZ/p7EkW2MIU926OwYMKcs4hkx3OnXNplWhTuGY7gMiWA56eFmo1YXLSrVmu7t18CysnUJ3A+RN4/zph0dJo6vqzv5w9EBaTb3TuDsYsAPMUw0u8ePxmArXr85ZaTahWPaDP6xnyHDo26wZ8d+EoIqPABL5zGs87vDBoUaDVIjE39YiYTd4v+f6wKIQhWAONCLz/K9ZcQ2Qeq9c4+OQ2MtnpCaRW83z8sd8aAFWBTwwcEqj6RI+9AvYTOH8aZYSBSoXAQqsNzSZ4dcsbm2TWZWvNU9Vk16iWUkkopdlRb3QQub0BEGF21lKtKuB7ZcfmHurx5QM8Dd7HyAd4Hcfr8a6AoxicTzJDkNRbZAfMNZmMZHm0hGEiF1YBEbmOMEeov+fA6J3nzwBVw70br9BxJxA9iTIKvEVYfJGwCO0OxK3ugFdmOdP+EqraDaQIxSJ4D43mtwkQ/oANroJcJXr8JccmY2RFwmvrgFrN8IPK94Ax4AOEEQYHC0Ay0602QCfFl1fw6d2F9P4epUMUW5wXwiIMDQ5Rr78L7EO9wcpdBgt3QGNUZAnCxg/+1ex+pPwOVn6KMWdwfuSZ6b+zQHrM+ndlwN/xeo2C+Q1D9joDb9/digkaajVDdQsGGMXg3HYY4FojFIKeut+cEa6NZVMPtrQi1A5tsAT6Cbw/jWeEocEKQtLzj2NQdWnKPscyKA7UriyFFv7zrcOYLza1FAJMT+tGS6FsexH0cOEosXyI8hNU30P1NQYrAa02NJqwkTpUEyMbKEO9CV7vICxg7TxBcIGDx29vZzEk21IGrwdEZwMe7n+dDmM49zOM/ZAoVmSdElzxhAXBuS8R82uMvYJ3n/PyaGM7q7/tBdALSLVqqFa1a6a++nScoRcu87S+fkWodDiwL+Dh419ybPxXK9dn7HJR9j8GvPMA1iuhXxvaT7vzBQV7gHan955A1VMpC3H0Ea805/jLN4aRqfZO9gR2th+QPLhLV4N/848ri5RKk7TrHrBrjK8QGBrRQ4z/IzLZyaIhkmVLTBHmKAT0bnaKp1QCdJGjpx6l0PqlKZq2xIxcJIo16Qj1cIBCAMJcAqivmqJTyVqsfpFG9IhCYJa3vN09QcXIxSybotkAWKoKj556BLqYpPqqqmxF/49Qv9gFrc9+GlvHB/LRf8YAnukDSmAz13/GAFb5QDN60u0Dami3wchc1j+OZgdgtQ94vUS5nKS+qlIsGBrRPVrBjSz1n8MJkdQHDL/DmiUf8JTL4PUaPxx9gs7YrPSfxxGZdGbdJZpRst0FxciS/klqfvr2mFwys8X6LZrxA8KiICI0Y0eB+W5I/QhARNEZy0tn6wifUSyCNZZm9AB58rcuSP17UDJNcdGLiEAYgvAZL52tZ63/vI7KJileMPM0IpfW/7U89J/XUdn0rEBwi3brPp0OWDuXh/7zAbDkAy+PNjDmTzxt1GkfupWH/jM+JdbLB7iOMsTwcJTq3+0SAGmqa+cKxj7NS//5D10ocOdymb2xm4ey98/RvZHj+C+wJpNbUhSwTQAAAABJRU5ErkJggg==",
    "s_person": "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",
    "s_mode": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAMdklEQVR42u2bW2xc13WGv7X3OTPD4U2UbSVAEaB1HbugkSKVbMFpzZtjyaYkGE7hYVH0IX2qASt19ZBWCgp1OHVvAgxUSCIHcR9aI31IOA4auBIpxUnEIQW7SRq5cFs1dRu3RhvYlRNTvJNzzt6rD+fMcChRDmkNaTPxvHAww7P3Wv9ee13+tQbef/1sv+Rd2VVVCmAuj6/s3z+OL5XE/3TDrSqFEbXX+7qoaiiq+em0AFVBRAH2ndNdLsuv+Sq/jAET8prGvHj+4/LvNSBKsjXWEGzFJsViotDeUe1ozVKKhN+0lg/YVhAB9eCqLPd/S8/EV/hMSeSVwoja8pC47W8B6cnfM6I7czcxFrSyN54B73CA1uQQwQbt4Jd5y83x4MRD8t2tsATZbOWLIGNjtOUDvmHz3B3NEIkQINfsrepxNkcATMkS/d8a5J+LIJsJwoYdTlHVFEbU1v6+3f8WypiSiM8JpbAzVd4QrqF8YgWGwC0Rm5AuB39dKGMYbp48N24BDY7sbT9r+Pxj53RXRvg3hB3EyHWUv+pRXJDH+nnuHz8g37yuP9iIPDfsBNOFe/5e9wZ5PqNKh4t5elLkK2vd1UIZUwaXgd6ghZ3RHE5k3RanJkCd8OvANy/fsgZoRTWI+EZ5iHl6XOQrFNWwzpzCrNfsEegd1buDPBWT5WETcF92B1/uHdXHSiL+avOrC+35iFi0weGtxy7FO0SVboD+fvw18nCtPEFnIg+la+W5IQAulREQFUPR5MhFcyy7RaJ4Hm8spXtGtKVcwKN6zUmJ8o4Tm+tZzCWQ9IT/eJU8C3gxFH/1a9p+PXneEQDdheT0FDrVoUCAEPoqavPcnGnjDxDRwhrrqfCaemRD/kZRMSjwP3WFa1drRG1ZxPWN6f02z33RLE4gCwQ4RCFvAoL1+oENWACI51SjIgImXsTbLH84MKZ3lMHXzLN/PDFbo5x3iyyJQTZwDQRFVBgFqNcM6Yl2j2gG4RSQQZPvFLzNIwLPXDjElcKI2vWAsC4AykPiiqqmckC+7OZ5PmzFquIQRB0qIaGHzyKiNbBK6T08f0B+oI5zQTvGe9w6IoC3GUw8z+uS5TlUpdKfPFcAUx4Sd3Mrnw7bud0tEqfXxJsQ4xa57GKOA5QL+ObmAcOgqoLwmKsyIwGCoiLYeAEXtLK/97QOlYfE1RxQ97+iqIoaft8vMBXkCNQTv53yYlCTQVB+rzIgc4UyBhEtFtWMgO87q7eZHEejBbyATU9fbQbxy/zuhUMyVRhJnmkqAKWS+CEwlQflP/0SJ8I8RklORkBcFTUZPnfvae3qLiSKl0riiyAT++U/3AIPAFNBO4EqTpVYwSnpeyW2GUyQx8Yz/E5lUMqN8f/SnYiIKJ6nbIYOjVEEqeUM8TxfnzgkIxutITbkocvgCyNqfzTPk9Esr9gcgSoeMD7C21Z2GXiiJOJrDrEWIiceku+6JT6uEf8QtGAzOwjCNmzYis10EoRtBCq8Fs3xG5WD8leNitTe943qI0Eb+6J5YhFs6ixFq0QGHkdVag5702qBujBjer/Jcc5VUVEsoBi8sahbZu/EAXmpMUFaUUhloMI+PH2uSrcxGAn4L2IuLs/zdy88LLOrTlFVCmXMDzPkM3n+SQJ+wS2jIhhVXNiBrV6hNHlQhguaRIhNL4ZqG/WN6d8EHXwymsGJYFXxQQvGLfESWfbuehMtF/D1+1hUwzCKiPY+qx+2XRTV0K7LfKHyoJxdDdTqvXpH9fOZHRyuTq/sZbOIj3hl7iY+cmgPrkSy9qYWQwDlYbRYVIPjmFtgyoR1h2jiRVzYzq/4JR4tD4krlAlRFVSlcGcCeN+o3mO7uGRb+C1jeSizk7HeMX0cdCXcqcqef9SwDL5nTHfbLI+uSqcFNQHiHY9/7y6JLpWRjSp/Q+Vw7aR6zujhTCefj2aTk0FRCVGU6TjijgsH5M2rU9jzZzkTdvBgNMsyHmuyGI34cWj58DfuZ+ZqRfrP6YRpoSdewAlJCA7bsfE05cpBGboR8uSG+ID6VTirEzZ/lYCtWDfP15zhL3Pw/Uye6OdamHv6Lol6x3QsaOWBeAEvihGLqGfqzRk+eGlIqvtf0J3uDSTKcasJOGCyDMcLeBFMI8DLnl96cT9vMlxPjbcWgJqT6xnT3UGGb3uH4DFpJqcmmxS/bpkrxqI+5v8EXgduk4AP1UIZCS0WI1wQJS+G21VRsXSZDLiF9P/SUjnTgV2e4VOTg3LqnTi+pjJCq5xUJ4eXp4mNScpsVbwIiE3urViQAHwVNLpqdwHbAnjwUZoYOVRT31LnCVqw13Wy7woltjpMvWwy/Hy8SCQ1rqGxAhBUQUUxaxEj9cRK646u/qyCFwsmwLgl9lwdZreMElujZlWAFx6WWaocQZgN2wjFImm6jCZ+3aviUTT5dO0qMMkh8cljqASIWMTmsEEe6xb504kD8lJhRG0zuMKmkaL1qPCc7g7aOKGe3T4CE7DTZFK0w+SvWwK/fO0VCNpSmtwlVLn6uv/wYvmhW+ZPJgY3nu5uGSvcaJIHX9auuR+jfpnbwxyt8QI7bMhHncOjPGyzfNRXkzRaDHjHEnDSZlj2Ea9pwH8bj7fCv+Q+gD/zVaYpiW82Vd50Wryoan5SRtY3qsfCLv68eoVYwEqAaMxblUG5aT1Wtj36Ail5USiv+JnLtxACsS7yR5kdHK9ONwDgmHKeO2wLU3PtyK2vJvV8va6X1D1um9ZYagFlVkiQvvMqlQGJ+8Z0bRP2xJUBiVGV793VfGU3Jwps89f7ALwPwPsA8LMzmvOeACAJj2syw/HC1gOzpQDs6k8SJFX2eJf0ABsKIYm6cOtpZ21LAGotrd4x7QnyHIznU14/aYS6sJXOtiqPXa/Ftr0BaGhpiXASIWisB0Uxbgkkx7G+s3rbCPjiFk2Lbckmq1paneyOF+otrZV2eIy3GTrwPCUieunOrfEHZismxMrg7z2tt5ocR6O5hDdsrP/TVriN5omDNvb1jeojjS22bQ3AeH/SpzOWEzZLh8ap81PArJAmKSDGx6gEnNg7qh2N12dbAlAYUVsZkLj3jO4LW3kk5fUtoGJRlFl1vJ6yvCqCcUv4oJ1bW+BoeUhc3zh2ewKQ9un2jmqHBHzBxykZBqjHB52I9/yZCJ+wOUQlKXvFYKJZnMnx6Z4x3V0ZkLjWT9hWABRIRuRa4GjYwS+6pYTXV8XbHCaa5get8NT4A/LtaJpnw7Z05gBEHUhAxggni6qmNnOwbVLSGis0cJbbNcPL6rC1foGCC/PYaJb9Ewfl+cKI2v/t5Kas4fsInRolnYI6/z/Nb08ekGdulP/fUguo9ek8fNaEZNSl4V5xYRs2mufZiYPyfEHVXr4FefEBuexijgctGCW9CoLEi6gN+It7T2tX93DKF7/XAajxdr2ndShoZX+80NAzDMAtM+MdR1GV7mG0MoArjKg1Ob4YzXIxaEk6vw0zBx80hidKpZWZg/cuAKnju/e0dpkMn3NVVKgPMbmwDeuXOHHhkLxaAJP8QCKhvioDEqtyJJVqJTeYwwV5DveOaU9Zmp8bmM1wfAaesK3s8lFykuncQBBNc/FH8zxZGFFbZmWIqTwkrqBqJwZlMl7gVINDBJ/SocLJvvMaNDs3MM10fGUR1zOmu20Lj8bzDb18gyp4VY5cGpJqI2naOH5TLKrxnuNunjdMmEx/Ncwc7K7PHDRR7qYtND6erGWEkxISpLxv3fH5Rb40MSiTBb0Oty+il4aRC4dkysUcC1oQraXJtXnEgCc+9lXdVQbfrJ/WmGZmfD2jeiRooyeeT/N9RU2IuAWmcBxTVSkPX3+IqXbH7xvkS9Esk0HDPKKPUJujK9vKKUS00KRiyTTF9IfE9Y7q3TbLk2mdb+rTmzmMq3K8ckjeGCrzE6e4uwtoScR75YjGVCUtm+oOsYNH+s7qp5pVLJmmxPwkhS3aLFY9vj6/14qN55icPJgOMqyjrVUS8X3nNZgclIt+iSfDdqymE6ZpbuBRjm9kIHpTAVg1SK04SWo7LwavEbFPQ1v3BsblK/1JbrAIJ+JZXjU5jCoxCpqovKGB6K2xAM8pE2AlIEQw2ZsJ3SJfnByUiwXdYC8/Vew7B2RGY46GeYwJCTCY7E6swDMXDq5/IHrza4H0Fxo9Y3o4yHBMlbzA3y6+xbEPQfWdjrE0TqIFuZV1veVopZ/ltcIp7+avQgH2PKf5vvO64z2/7mYRIKveNylj26x1N88SNkPATVr3/wEovfekc5JnJwAAAABJRU5ErkJggg==",
    "s_pose": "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",
    "s_move": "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",
    "s_parts": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFi0lEQVR42u2bTWwUZRjHf8/7zm63W0qLwknjxYtBLwISxYMtxK8ED5JsJcYYLVDCzUQjx+0cPHnwQKKxFIkaEu1euKgQwBYjGBI0xgSiiTFiNBgNH23Tdndn5n087LbWwrazS4FZ3CfZ407m/3+f7/870LKWtaxl/2OTZnhJRaWQw6xZW33fMRjrwfm+uDv+hEZyamsSk1cDekOH6CUZfD6vps+X6HC/dq629DrhYQwY5YKBY+LLH7MeIojeUSGgObVSkGh0QHemDYNGuCdV9QXnIHBMBhEHfvqON3d/K0GjJCSSAM2rEV/c8Z36bncbe6YDCB2RKrMAxRhsZxtMlThVnOHppz5mGoF6STBJjHnxxZ3o1/7uDHsmSoRBhAOsCF71Z52iV2cIVmZ43GbYNygI+foPVJKW7QHGcnRoFxdShu5yBCK1D0ohXJHGmwp5tPcKZ8f+QnpPStiUHlDIYQRR7WJLe4pVZYcuBn6WASOoOrZJQaLekxLWUx0SVQXm6jysT1mEMrqkjwp2JgDPsP2rAf0x7TgmvvwetzqYJCZBp/FDU0AChwD3ZTw+iCznx3bpO++v15Qgqkt4QiIJMMKvTuPnKAFCh06WCMuOzhVtvPbAOkaPvqQd6L+5JfEE9PhEANMBn02XKVmDKGhcTxDBq7c6mGQNJqIjObVbP5Q/I8d7KzMYAVdnWRMjpC7PEHameXXzDjaIL65WS524EMgVcPm8mksT7B2fYTRtMSiugZqKCBoJ2xck2GQTIIg+dxHbV5By4HjLM5WwqPs5gjiHqLIOoKeGJyWOgNG8ehuGJDjysm7MpvmkFGJVGm/YdIlE6iUNfK8v4eev6CMr2jiCsipwqGmEAEWN4IALADyY8BCYD35lG0eBVcUQdx3wkcbICQ4wBmMsnwIUCgmeBRYB/58DUsV1pDGRg2JIJIKt0UiFK9rwpsqcaR+n9+haSr6Pcp2u0DQR+LC7HTMdMFSMGLs7i616QwhEQKQQqlaGozDikot4cVNBZgYrZ62JC4E6wXuTRYY3D8vusMjWyTLD2TS2sw0vm8JmU9jONF5XBi+IODU+zaYnD8ov+epuIXHjcN3gS+zv2S8Ds/8D+HpAH3OwzSnrrEGB30Q4fM7xxe4hCXQJ8LeNgEbBj+TU5grVBKggUnvSy+fVxNkaS7OBnz/ejuTUrlmLzDU555FCtZuMuxqTZgW/bJPn/xn8LSMgqeBvCQFJBn/TCUg6+JtKQDOAr7sKxFVpmwV8XQSM5NT2FSSqLWVVho1mAh97HxBXpT07oKkNvgTNAj6WB8RVaVdfZe9DBSkf36EbMx5HmgH8kgTEVWm7MnBlhjGrvI3hkGfobgbwixIwG/Mn+rW/K8uBiSKhKmahVqcVEc6lLVYrywiC6No1VhLB1ySgEZUWxc0uIKVJwNfsAxpSaQUjgjQT+JoEXKPSKg29rCquux1vvMhwEsEvWQbrUWmvY1FHGjteZGjzsOzWEbX0JQv8kq1wvSrtgtOXUFEr3P/969rBORIFfFECbkSlnSdNmVKA62pny+Vx9g360MgdnttCwEKVtrMNU10/16vP2UvThB0xVNrEhUCugNOKSvvGeJFv7sqS0uoeXutJijFV2sQRIIjio+fWotl2npkqM9yRquzhUzZ+Jour0iayCgii6iuCTAC7Tu7SgyI875QXPMO9YXRt09OoSptIAuZIQKW6hz8NnB7dpT9kU3w0GREBdjlU2sQSMBcOAqNPqEcPFH/muEDJGlJRpW+WG1VpE9kHLLTekxL+fR599pBcjFMdZlXa8SJnMlf4Mp9X01dIVg4wjdzhqVUdbkSlbRoCrlsdlkGlbbpPZuZfQ10OlbYpTVFRXfwqaj6vhjv9o6nlUGlb1rKWtaxlt8H+AQ3eTrwTU+wVAAAAAElFTkSuQmCC",
    "s_tool": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAEA0lEQVR42u2av29bVRTHP+fe++yWEEoWJkQRKqowYmBCiCEZ+BdekNpCBEOGigEGRuS+/6Abc4RaoVhCZWSoRFQCDCB+FDIQQHSgQyXUqkol2+/eexieQ0AkthMb1XbuR7Is+T3/uOd9zznfc/0gkUgkEolEIpFIJBKJRCKRSCSOEdLvoA44PmEL0WN9JbXZNEe5YNL36q/mj7GTGbJMKcvJVEP2QHlkTuSDq3cBNM+ttFrhyAFQEAHVlZXH0QffYuUUcYLVpaJYI8Cn3O28Ldeu/amLi042NvxoATh3boGsewtn5yc6AAioQi0D77cJ+qasrW9qnltarTioNpgBH14SVYkae88T+IiKqtLueJBnMfKZriy/I61WEFDNczuKAn7FmAWiKtPQEVQjIoZ6Dbxfp+xclA/7p4SZraYuBlDaXY9zy2T1L3Vl+ZV+9WC2ArCrasHR7u6mxHVdyd/XCxfmtMl/WuUsBmA3HwwhBGpZHZGXqHfq+53lZnPteJxzoJ52911ZW7/8z/o2ywpQFM+JmgPdJuiSrK1f1jy3+y1+tgKgGgHhRM31OsDLsra+qYuLbrclHiUFYu+DFVUZogIf9gePq+4pzllUPZ3yvb8lX9nivo7w4ACUpZDJPFlmhnKC3h/uN2fZ+NRnBEL8mahv/csFDjETuAPHykbjPrd+fJXgHQetLapgRFGZQ/Qq1swPYZoUYyLeX0RlGwkGtSOowUOtJnTs13Llo/s9yfux7AcMrebXX3sOx/fEaAfUlWpwCfEPWWs9+X+MxFIUcXwbIgN8NGCBQJ1F6u46ZRkH1IJALbN0ux/z9PM5W1sOCGNZ/RCDz6GL4KAc0jxHWq2gbyyfRgREdGCTqs77RooianMxSrEReIiMVogad6RXhE9jpFrgIHfmQwS+AmDriYc+Z48WgL0FPIVq5cL7578h+B067odd2U53ABqN3QA8MzD7VBVjAdnm9u17qiqTsJE5ci/W1dUMOIkq/c2SRKwB4YZsbHguLVkmAHN0041IUUR2dh4FzhIDiEjfITUqBHNjUvJ/PLOAqkVVh/quELp4s1Xlf2PKA5Dn1Xuz0MC5U4QY+/iKiLNCDL/j/W+KilDEWVGA9JV+lS8RY0HlC2m1uqwvT8wUakb2AEZexEg1kQ32nN8B8NMdmf4A7ClggUoA2mdatZTBI3xevbAUZyAAvUUILxD7miDFGCH6e/jaNgBFobOjAHS+N9Ac9CixLgA3OXNmR5tNM0n/5LqjegAuXVLd2joJehZnLajdtwlEtdRrUJabvQHIAXGqA1DtgInq+fMZdG7Sbv9SDUL7OEEl0lZDjJ/spc4GCabgDpFhd2GGOrEo9NjfxZFIJBKJRGKi+AtG50uVRAeWsgAAAABJRU5ErkJggg==",
    "s_light": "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",
    "s_camera": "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",
}
# ---- /LOGO ----
