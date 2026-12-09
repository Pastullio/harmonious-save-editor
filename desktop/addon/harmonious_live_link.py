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
    "version": (1, 42, 3),
    "blender": (4, 2, 0),
    "location": "3D View > Sidebar > LiveLink",
    "description": "Send your corvette build to Harmonious DryDock every time you save",
    "category": "Import-Export",
}

import base64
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
    ("Discord", "https://discord.gg/3PfZfPYDn", "COMMUNITY"),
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
    bl_idname = "HARMONIOUS_PT_live"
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


class HARMONIOUS_PT_build(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Builds: corvettes and bases"
    bl_idname = "HARMONIOUS_PT_build"
    bl_order = 1
    header_icon = ("build", "MOD_BUILD")

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        base = base_info(scene)
        if base is not None:
            # a base file says which base it is; warn when the editor is on for something else
            col = layout.column(align=True)
            col.label(text="This file is the base:")
            col.label(text=base["name"] or base["address"], **ic("base", "HOME"))
            if LINK["state"] == "on" and not (LINK.get("kind") == "base" and same_base(base, LINK.get("base"))):
                warn = layout.box()
                warn.alert = True
                warn.label(text="The editor is on for " + ("a corvette" if LINK.get("kind") != "base" else "another base"), icon="ERROR")
                warn.label(text="It will ask before writing")
            self.draw_send(context, layout)
            return
        # a picture file with only the traveller (and maybe a backdrop) has no build to send (owner 2026-11-14: "Choose a
        # corvette" there was confusing)
        if scene.harmonious_target_slot < 0 and has_traveller() and not scene_build_objects(scene, first=True):
            note = layout.column(align=True)
            note.scale_y = 0.8
            for line in wrap("No corvette or base in this file. Open your corvette's or base's .blend to send it into your save.", 40):
                note.label(text=line)
            return
        # which corvette this .blend updates (saved in the file, so each version keeps its corvette)
        col = layout.column(align=True)
        col.label(text="This file updates:")
        current = "%s (slot %d)" % (scene.harmonious_target_name, scene.harmonious_target_slot + 1) if scene.harmonious_target_slot >= 0 else "Choose a corvette"
        pick = col.row(align=True)
        pick.label(text="", **ic("corvette", "MOD_BUILD"))
        pick.operator_menu_enum(HARMONIOUS_OT_target.bl_idname, "target", text=current)
        if scene.harmonious_target_slot >= 0 and LINK["state"] == "on" and LINK["slot"] != scene.harmonious_target_slot:
            warn = layout.box()
            warn.alert = True
            warn.label(text="The editor is on for a different corvette", icon="ERROR")
            warn.label(text="It will ask before writing")
        self.draw_send(context, layout)

    def draw_send(self, context, layout):
        layout.prop(context.scene, "harmonious_live_on", text="Send on save (Ctrl+S)")
        row = layout.row()
        row.enabled = LINK["state"] == "on"
        row.operator(HARMONIOUS_OT_send.bl_idname, **ic("send", "EXPORT"))
        if context.scene.harmonious_target_slot >= 0 and not base_info(context.scene):
            row = layout.row()
            row.enabled = LINK["state"] != "none"
            row.operator(HARMONIOUS_OT_send_ship.bl_idname, **ic("corvette", "EXPORT"))
        box = layout.box()
        box.label(text="Last send", **ic("info", "INFO"))
        lines = box.column(align=True)   # tight lines, not one widely spaced row each
        lines.scale_y = 0.8
        for line in wrap(STATE["status"], 40):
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


def apply_ready_pose(arm, name):
    """Aim each bone's line where the pose says (parents first). An upper arm or thigh is also twisted so its elbow or
    knee bends the way a real one does towards the pose's forearm or shin, and the forearm is twisted so the palm faces
    where the pose says (owner 2026-11-13: hands faced the wrong way, the wave looked like a salute of the wrong kind)."""
    import mathutils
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
    skip.update(o for o in bpy.data.objects if o.get(PREVIEW_TAG))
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
}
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
        set_quality(scene, scene.harmonious_quality == "BEST")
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
        bpy.ops.render.render(write_still=True)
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
            return "Pose the traveller: click a part of the body to pick it, R turns it"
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


class HARMONIOUS_PT_traveller(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Your traveller"
    bl_idname = "HARMONIOUS_PT_traveller"
    bl_order = 2
    header_icon = ("traveller", "ARMATURE_DATA")

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.scale_y = 0.8
        if LINK["state"] == "none":
            col.label(text="Open Harmonious DryDock and a save")
        elif LINK.get("traveller"):
            col.label(text="In the editor: " + LINK["traveller"], icon="USER")
        else:
            col.label(text="Open a save in the editor")
        row = layout.row()
        row.enabled = bool(LINK.get("traveller"))
        row.operator(HARMONIOUS_OT_traveller.bl_idname, **ic("import", "IMPORT"))
        row = layout.row()   # the travellers other people shared, kept in DryDock
        row.enabled = LINK["state"] != "none"
        row.menu(HARMONIOUS_MT_shared.bl_idname, text="Import a shared traveller" + (" (%d)" % len(LINK["shared"]) if LINK["shared"] else ""), icon="COMMUNITY")
        if not has_traveller():
            return
        arm = find_traveller()
        posing = context.mode == "POSE"
        everyone = travellers()
        if len(everyone) > 1:   # which one the tools work on
            who = layout.box()
            who.label(text="Working on: " + traveller_label(arm), **ic("traveller", "ARMATURE_DATA"))
            col = who.column(align=True)
            for t in everyone:
                col.operator(HARMONIOUS_OT_choose_traveller.bl_idname, text=traveller_label(t), depress=t == arm, icon="USER").name = t.name
            tip = who.column(align=True)
            tip.scale_y = 0.8
            for line in wrap("Pick who to pose. Every tool below works on that traveller. In Pose Mode, a click on another traveller's body switches to them.", 40):
                tip.label(text=line)
        box = layout.box()
        modes = box.column(align=True)
        modes.operator(HARMONIOUS_OT_pose_mode.bl_idname, text="Pose Mode (pose the traveller)", depress=posing, **ic("pose", "POSE_HLT")).mode = "POSE"
        modes.operator(HARMONIOUS_OT_pose_mode.bl_idname, text="Object Mode (done posing)", depress=not posing, icon="OBJECT_DATAMODE").mode = "OBJECT"
        tip = box.column(align=True)
        tip.scale_y = 0.8
        text = ("Click a part of the body: its bone shows. R turns it, Shift+click adds another part, a click on empty space hides them. "
                "Object Mode brings back other add-ons' tools.") if posing else \
               "Other add-ons, like Base Builder, hide their tools in Pose Mode; they come back in Object Mode."
        for line in wrap(text, 40):
            tip.label(text=line)
        layout.prop(arm, "harmonious_keep_shape")
        layout.prop(arm, "harmonious_natural")
        layout.prop(arm, "harmonious_reach", **ic("move", "CON_KINEMATIC"))
        if arm.harmonious_reach:
            t = layout.column(align=True)
            t.scale_y = 0.8
            for line in wrap("Click a hand or foot, then G moves it and the arm or leg follows. Click an elbow or knee to steer which way it bends.", 40):
                t.label(text=line)
        shown = not any(is_hidden(arm, b) for b in body_bones(arm))
        layout.operator(HARMONIOUS_OT_show_bones.bl_idname, text="Hide the bones" if shown else "Show all bones", icon="HIDE_OFF" if not shown else "HIDE_ON")
        pieces = traveller_pieces(arm)
        if len(pieces) > 1:
            box = layout.box()
            box.label(text="Outfit parts", icon="MOD_CLOTH")
            grid = box.grid_flow(columns=2, even_columns=True, align=True)
            for piece, o in pieces:
                off = piece_hidden(o)
                grid.operator(HARMONIOUS_OT_piece.bl_idname, text=piece, depress=not off,
                              icon="HIDE_ON" if off else "HIDE_OFF").piece = piece
            if any(piece_hidden(o) for _, o in pieces):
                box.operator(HARMONIOUS_OT_piece.bl_idname, text="Show every part", icon="RESTRICT_VIEW_OFF").piece = ""
            t = box.column(align=True)
            t.scale_y = 0.8
            for line in wrap("Hidden here only: 3D prints and poses sent to DryDock keep every part.", 40):
                t.label(text=line)


class HARMONIOUS_PT_poses(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Poses"
    bl_idname = "HARMONIOUS_PT_poses"
    bl_order = 3
    header_icon = ("pose", "POSE_HLT")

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
        row.label(text="Pose")
        row.operator_menu_enum(HARMONIOUS_OT_pose_pick.bl_idname, "pose", text=pose_label(arm))
        layout.operator(HARMONIOUS_OT_pose_reset.bl_idname, text="Reset pose", icon="LOOP_BACK")
        row = layout.row(align=True)
        row.operator(HARMONIOUS_OT_pose_save.bl_idname, icon="FILE_TICK")
        row.operator(HARMONIOUS_OT_poses_folder.bl_idname, text="", icon="FILE_FOLDER")
        tip = layout.column(align=True)
        tip.scale_y = 0.8
        for line in wrap("Picking a pose puts it on at once. Change it by clicking parts of the body; Save my pose keeps yours in the list.", 40):
            tip.label(text=line)


class HARMONIOUS_PT_parts(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Body parts"
    bl_idname = "HARMONIOUS_PT_parts"
    bl_order = 4
    bl_options = {"DEFAULT_CLOSED"}
    header_icon = ("bone", "BONE_DATA")

    @classmethod
    def poll(cls, context):
        return has_traveller()

    def draw(self, context):
        layout = self.layout
        arm = find_traveller()
        tip = layout.column(align=True)
        tip.scale_y = 0.8
        for line in wrap("Pick one part or several, then R turns them, each at its own joint.", 40):
            tip.label(text=line)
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
        hands.label(text="Hands: open to fist", **ic("bone", "HAND"))
        col = hands.column(align=True)
        col.prop(arm, "harmonious_curl_r", slider=True)   # this traveller's own sliders
        col.prop(arm, "harmonious_curl_l", slider=True)


class HARMONIOUS_PT_tool(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Multi-tool"
    bl_idname = "HARMONIOUS_PT_tool"
    bl_order = 5
    header_icon = ("tool", "TOOL_SETTINGS")

    @classmethod
    def poll(cls, context):
        return has_traveller()

    def draw(self, context):
        layout = self.layout
        layout.prop(context.scene, "harmonious_tool", text="Multi-tool")
        row = layout.row(align=True)
        row.operator(HARMONIOUS_OT_hold_tool.bl_idname, **ic("tool", "HAND"))
        row.operator(HARMONIOUS_OT_drop_tool.bl_idname, icon="X")
        tip = layout.column(align=True)
        tip.scale_y = 0.8
        for line in wrap("One of your multi-tools, in the right hand; it follows the pose.", 40):
            tip.label(text=line)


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
PAINT = {"due": 0.0, "ship": None, "busy": False, "result": None, "error": None, "loading": False}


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
        elif holder is not None:
            n = apply_ship_paint(holder, data)
            set_status("Repainted %s (%d materials)" % (holder.name, n))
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
    action: bpy.props.EnumProperty(items=(("OPEN", "Open", ""), ("CLOSE", "Close", ""), ("RESET", "Reset", "")), default="OPEN")

    @classmethod
    def description(cls, context, props):
        if props.action == "RESET":
            return "Put back the colours it came in with"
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
        scene.harmonious_colour_ship = holder.name
        load_colours(context, holder)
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


SHARE_TIP = ("Light your traveller here, frame it with the camera, then go to Export: both go to the editor's Traveller "
             "page, the 3D pose to turn there, the picture as you framed it.")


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


class HARMONIOUS_PT_share(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Lighting & Rendering"
    bl_idname = "HARMONIOUS_PT_share"
    bl_order = 6
    header_icon = ("light", "LIGHT_AREA")

    @classmethod
    def poll(cls, context):
        return has_traveller()

    def draw_header_preset(self, context):
        self.layout.operator(HARMONIOUS_OT_tip.bl_idname, text="", icon="QUESTION", emboss=False).text = SHARE_TIP

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        box = layout.box()
        box.label(text="Backdrop: a corvette, base, starship or any .blend", icon="SCENE_DATA")
        row = box.row(align=True)
        row.prop(scene, "harmonious_blend", text="")
        add = row.row(align=True)
        add.enabled = bool(scene.harmonious_blend)
        op = add.operator(HARMONIOUS_OT_add_blend.bl_idname, text="Add", icon="ADD")
        op.filepath = scene.harmonious_blend
        box.operator(HARMONIOUS_OT_add_blend.bl_idname, text="Choose a .blend file…", icon="FILE_FOLDER").browse = True
        row = box.row(align=True)
        row.prop(scene, "harmonious_ship", text="")
        add = row.row(align=True)
        add.enabled = bool(LINK.get("ships"))
        add.operator(HARMONIOUS_OT_add_starship.bl_idname, text="Add", icon="ADD").source = "SAVE"
        if LINK.get("dock"):
            box.label(text="From the Dock Yard (newest version of each):")
            row = box.row(align=True)
            row.prop(scene, "harmonious_dock_ship", text="")
            row.operator(HARMONIOUS_OT_add_starship.bl_idname, text="Add", icon="ADD").source = "DOCK"
        for c in backdrops():
            row = box.row(align=True)
            sel = row.operator(HARMONIOUS_OT_backdrop.bl_idname, text=c.name, icon="RESTRICT_SELECT_OFF")
            sel.name, sel.action = c.name, "SELECT"
            if c.get(SHIP_REF):
                open_ = scene.harmonious_colour_ship == c.name
                cb = row.operator(HARMONIOUS_OT_ship_colours.bl_idname, text="", icon="COLOR", depress=open_)
                cb.name, cb.action = c.name, ("CLOSE" if open_ else "OPEN")
            rm = row.operator(HARMONIOUS_OT_backdrop.bl_idname, text="", icon="X")
            rm.name, rm.action = c.name, "REMOVE"
            if c.get(SHIP_REF) and scene.harmonious_colour_ship == c.name:
                cbox = box.box()
                head = cbox.row()
                head.label(text="Colours (only in Blender)", icon="COLOR")
                if PAINT["busy"] or (PAINT["due"] and PAINT["ship"] == c.name):
                    head.label(text="Painting…")
                col = cbox.column(align=True)
                for x in scene.harmonious_ship_colours:
                    r2 = col.row(align=True)
                    r2.label(text=x.label)
                    r2.prop(x, "colour", text="")
                rs = cbox.operator(HARMONIOUS_OT_ship_colours.bl_idname, text="Put back its own colours", icon="LOOP_BACK")
                rs.name, rs.action = c.name, "RESET"
        box = layout.box()
        box.label(text="Lighting", icon="LIGHT")
        box.prop(scene, "harmonious_lighting", text="")
        box.prop(scene, "harmonious_glow")
        lights = scene_lights(scene)
        if lights:
            lb = box.box()
            lb.label(text="Lights (click one to move it with G, turn it with R)", icon="LIGHT")
            for o in lights:
                col = lb.column(align=True)
                row = col.row(align=True)
                row.operator(HARMONIOUS_OT_select_light.bl_idname, text=o.name, icon="RESTRICT_SELECT_OFF", depress=o.select_get() and context.mode == "OBJECT").name = o.name
                row = col.row(align=True)
                row.prop(o.data, "energy", text="Power")
                row.prop(o.data, "color", text="")
            if scene.harmonious_lighting != "KEEP":
                tip = lb.column(align=True)
                tip.scale_y = 0.8
                for line in wrap("After changing them, set Lighting to Keep my lights so they stay as you left them.", 40):
                    tip.label(text=line)
        cam = scene.camera
        box.operator(HARMONIOUS_OT_camera.bl_idname, icon="CAMERA_DATA", depress=cam is not None and cam.select_get() and context.mode == "OBJECT")
        box = layout.box()
        box.label(text="Camera view", icon="VIEW_CAMERA")
        sp = view3d(context)
        through = sp is not None and sp.region_3d is not None and sp.region_3d.view_perspective == "CAMERA"
        col = box.column(align=True)
        col.operator(HARMONIOUS_OT_camera_view.bl_idname, text="Back to the normal view" if through else "See what the camera sees",
                     icon="VIEW_CAMERA" if not through else "VIEW_PERSPECTIVE", depress=through)
        if through and sp is not None:
            col.prop(sp, "lock_camera", text="Frame by moving the view", icon="LOCKED" if sp.lock_camera else "UNLOCKED")
        clean = clean_view_on(context)
        col.operator(HARMONIOUS_OT_clean_view.bl_idname, text="Show the lines again" if clean else "Clean view (hide lines and boxes)",
                     icon="HIDE_ON" if clean else "HIDE_OFF", depress=clean)
        if through:
            tip = box.column(align=True)
            tip.scale_y = 0.8
            for line in wrap("The bright frame is the picture. Turn on Frame by moving the view, then orbit, zoom and pan to frame it.", 40):
                tip.label(text=line)
        box = layout.box()
        box.label(text="Rendering", icon="RENDER_STILL")
        box.prop(scene, "harmonious_quality", expand=True)
        if scene.harmonious_quality == "BEST":
            tip = box.column(align=True)
            tip.scale_y = 0.8
            for line in wrap("Best uses Cycles: real light and shadows, slower (up to a few minutes on a weaker PC).", 40):
                tip.label(text=line)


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
        if o in skip or o.get(PREVIEW_TAG) or o.hide_render or not o.visible_get():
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
    "Pose your traveller: pick a pose in Poses, or click parts of the body in Pose Mode and turn them (R).",
    "Optional: put a corvette, base or any prop behind them: Lighting & Rendering, Backdrop, Choose a .blend file.",
    "Pick a lighting in Lighting & Rendering.",
    "Press Traveller camera, then See what the camera sees, and move the view to frame the picture.",
    "Rendering: Best for the finished picture (slower), Quick to check.",
    "Press Render a picture. It's saved to the Exports folder and shows on DryDock's Holograms page, ready for a background, glyphs and text.",
)


class HARMONIOUS_PT_export(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Export"
    bl_idname = "HARMONIOUS_PT_export"
    bl_order = 7
    header_icon = ("send3d", "EXPORT")

    @classmethod
    def poll(cls, context):
        return has_traveller()

    def draw(self, context):
        layout = self.layout
        big = layout.row()
        big.scale_y = 1.3
        big.operator(HARMONIOUS_OT_picture.bl_idname, **ic("picture", "RENDER_STILL"))
        send = layout.row()
        send.enabled = LINK["state"] != "none"
        send.operator(HARMONIOUS_OT_send_pose.bl_idname, **ic("send3d", "EXPORT"))
        tip = layout.column(align=True)
        tip.scale_y = 0.8
        for line in wrap("Render a picture: a finished image of what the camera sees. Send the pose: your traveller in 3D, to turn and place on DryDock's Holograms page.", 40):
            tip.label(text=line)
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
    bl_idname = "HARMONIOUS_PT_print"
    bl_order = 8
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
            for line in wrap("To print a corvette beside your traveller, add it as a backdrop (Lighting & Rendering).", 40):
                hint.label(text=line)
        tip = layout.column(align=True)
        tip.scale_y = 0.8
        for line in wrap("One solid STL in millimetres, ready to slice, saved to the Exports folder. Takes up to a minute. For your own prints; the models are Hello Games'.", 40):
            tip.label(text=line)


class HARMONIOUS_PT_support(LiveLinkPanel, bpy.types.Panel):
    bl_label = "Support the creator"
    bl_idname = "HARMONIOUS_PT_support"
    bl_order = 9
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


def wrap(text, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    return lines + ([cur] if cur else [])


_KEYMAPS = []

CLASSES = (HarmoniousShipColour, HARMONIOUS_OT_ship_colours, HARMONIOUS_OT_send, HARMONIOUS_OT_target, HARMONIOUS_OT_traveller, HARMONIOUS_MT_shared, HARMONIOUS_OT_choose_traveller, HARMONIOUS_OT_pick_part, HARMONIOUS_OT_show_bones, HARMONIOUS_OT_piece, HARMONIOUS_OT_pose, HARMONIOUS_OT_pose_pick, HARMONIOUS_OT_pose_reset,
           HARMONIOUS_OT_pose_save, HARMONIOUS_OT_poses_folder, HARMONIOUS_OT_hold_tool, HARMONIOUS_OT_drop_tool, HARMONIOUS_OT_send_pose, HARMONIOUS_OT_picture,
           HARMONIOUS_OT_body_part, HARMONIOUS_OT_body_parts_clear, HARMONIOUS_OT_pose_mode, HARMONIOUS_OT_tab, HARMONIOUS_OT_light, HARMONIOUS_OT_select_light, HARMONIOUS_OT_send_ship,
           HARMONIOUS_OT_tip, HARMONIOUS_OT_camera, HARMONIOUS_OT_add_blend, HARMONIOUS_OT_add_starship, HARMONIOUS_OT_backdrop, HARMONIOUS_OT_print, HARMONIOUS_OT_print_preview, HARMONIOUS_OT_camera_view, HARMONIOUS_OT_clean_view,
           HARMONIOUS_PT_live, HARMONIOUS_PT_build, HARMONIOUS_PT_traveller, HARMONIOUS_PT_poses, HARMONIOUS_PT_parts,
           HARMONIOUS_PT_tool, HARMONIOUS_PT_share, HARMONIOUS_PT_export, HARMONIOUS_PT_print, HARMONIOUS_PT_support, HARMONIOUS_OT_print_pick)


def register():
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
    "send": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFI0lEQVR42u2bTWhcVRTHf+fe92YmzVdb2uJWUBddCaGVCmnSgqCCy0kXRdqEmmIFRRA/QH0dt3WhrppGE5XYxcxC3CnSJJN24yIuChbUQnGrKCZtmmTmvXtcvEmb1CSdfPRN2rwDbzPzePf+f/ecc8+58wZSSy211FJLLXHTIDCaL1oN1Gi+aLeXeALz/89Utof4rsAD0M7Bg3pk5FvtHrmk3V8di78b85KejyQrfsyT8pFQD58/hG0bxfg5NALjQ2X6DZno/Uw7BnyZPF195ADcFT9wANvyPaq70WoVVQNW8bIe0Wy/lHsHF+59ZADcI/4HYBdRxSFSywWqYBSbM0S3E4VgGiN+fpF4ABFwQjQXYXdc0K7hV6R8JEwiJ5jGiDfLjCsCziQNwWwN8Y2DYLaOeDS+koVgGiDeLb/4RuKkrIl6gklcvMmYeyAoYsC5qRiE1XhXSAaCSVB8lUy7IZr7BLiEbQLVCFWHzYHoBOqOY3MCxiUFwSQiXjXEb/WpTH8hE31vopglJYgqIG0y0XeRysyr2JxNCoJJRHymzSO8OSjlE6fipke9ONaXPMlpoEYu954nut1fF4SOAb+hADRftHWLHz/Zrx0DviCKLJ8IpSBOn/80K+XewbogTJ6ubrSVXjcADdRIqSfSw4PPYdvuLz5ftLQ8pfd98DOvV7VjwL8PBIdtuqCdQ29JqSfSQE2iABQVCqh2DT+GyVysiY9WFV/KO7q7XV0NyuTpahxaK0IQovmITPM57fz6qBTErdcT1kcuXzKCKPA0NreHcDZErF1NfO3++ru0WqK7B8LiLdIhXoSNXgDgz72SHIDSL7EYE93AVUKMteCq8VbXumHxK0PImponVFEUEYtyFYB9f2liAISC03zRytipX3HV9/CaBK/Fx2/zqc4UZfxkvwZqNiJ+CYQ7OeHW23hNFq/FJ9OeoTJVZF/zRQ0CI6WeaD3PX/deGiefwEih72PtHPqZTPthqjPXpXxiRAkMBXSj4pfkhHzRSqnnnHYOTcZjTV+Xcu9IrYlY97nGhooJKRScEhi53DcKjC72EChs7slNqSdabizuNhDJA1gcDnESGkfKhQd2ivMgxvI2a3USO8Tc5LEM29xSACmAFEAKIAWQAkgBpABSACmARpuq20YAFp0TCAZXBZEn9dnPW6UgLsn3hRoEQD0QF18o6iKQPZiK92h7wLVSbWXdeYw1GOuDGLI7LTDMlTP/ar5oN+skqb4zhqTXnsAIBaedw6/hZd5FdQeiI7jwHcon5+NJJQegMQFQi3HtGNihXcM7H45J54tW80WrqGzKtejHTe0KPCUwm/LcO/PcRO9+WN/irGfeXn2JQlSPfnOQcLYZ37/K/IyDdmBqC8mtzcfknsDLtDD63YQgkaKyWk6R1emdFfbjsffxIWzuOBpBVJ1CcCiCoFtoueP5iNmFzYGr/AQck7GX/9DgQyOFglsbgLxaKUmkXcMfkN39EXP/hCAGY7d2+ayRohqS3elTmfoRbrxI91knBXFrC4H9d1b3JcLZMI4EDBpu8S1KBMGjMh2h0om/p10K8vdKobAygGsL3iFXsdkDhLfnUfRhSH1AhJfLEs7+Ttgyo6oisnweWBlAiVpN/uX7VG8eIrtrPxo2onZaa1MFYjyiyjRwRsq9c9rTbIFozZXggttox0A77a29uLAd50C26LYoojhRrO+o3irKlf7fFirPbVcDLJTdm9ILKCp0jT9c/+spj7sNrXxqqaWW2naw/wCvF590MSAFFAAAAABJRU5ErkJggg==",
    "info": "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",
    "base": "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",
    "traveller": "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",
    "pose": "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",
    "bone": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFjklEQVR42u2aTWwUZRjHf887M0votk0hQQ8aD3rDk4BEMLTdIFSTepBkK/GmUQk3D0aO2z148uCBRCOCJiYm2r0QP0KhSrvhQ0ngYkLjwRAxGk39ALqWdndm3sfD7tYWut2PFjoD+2w22WQym/n/3+f7P9C2trWtbfexSSyeUlXSOczUpv+fNz+BJSv2nj+h9Ig6ta5lVA2o3LsekFFDVuzO49q1roOUGp4AULjqwNjpZ+S3qocgovcUAWlVJycS9p3SV43HsBgeMl4lIkKwPgUNOVa4wluXDojfKgkSzYNXkxWxvSf0vUQ3B4NZsAEhShWgiMHxusCf4VzCMjC2l5uVK02RYKIY81kR2zuqryS6OVgqEKiPFXBEcCtfB4uWruMnuni6GHKYYSTTwoFGywO0nND6Jkgyx1VJ0KMlQGoflCqBl8QNZ3lq014uTk0g+ZQEsfSAdA6DiMocu50ONtgSuhz4eXNQVfblRMJ8SoJmqoMbJQLm67yw1XhIOeHXdWEnnAVx2Z86pT9aj7GsyK+NVgcTxSSIbSI0BVEfQXnErOcjo0z2j+m7Wz9QDxGthlW8CICfNWwiRwlogPr/ElifLjfJG52PMr7npCYX5pbIE5DvJwRQy9fBLEVxkAWlr64niOA2Wx2i5QEimh5RJz8of2jI+143RoXm+n1BxOAVrxF4nby8awfbsiK2VksduRDIpbGZjJq/ChzybzDuJDBAa0OPQUXZvyjBRj4HiOhXz+NMDkkpLPK2OIQtNvmiFhFhC0B//9IkRo6AvnF1L20Tf9eXut1L8pkt4YiuoGGrc68bNfD5lAS9X+iTTgejCBusj4ppiQAVg1XhKsAkEQ+BReCTnETYEM5hbwWvEKo2kBMsiMEY5fNyconwLLAMeHNL32/dJEYDCIuEIiyZ2dUSuJ244QwXigVSA5cpZrMo3N4VmhiBDxI9mHCWI2GJiXUbcSreECiE87+1DN4G/B2GvPT9kMwyDEuBX3MCmgTvBtMczQ/IgXXCYDDDUbcDx+vCdTtw3PU4XiduohtXS5wLrrPz7KBcIVPeLURuHG4B/IcTA/J69T6A3WO6I4R9qmwxBlX4RYTj0z9xorIlMsjyi1OJE/j0iDq59IIEuNykV9knRm4hsmLwC0CnR9SZ2oRUm5zJXBlPbghbK+bXlIDVBL9aZu5n8HeNgKiCvysERBn8HScg6uDvKAFxAN98FWhQpY0L+KYISI+okxuScOmeQ01WysNGnMA3TkCDKu3Wi+pd2iZ+XMA3RECjKu3UNQ5NDklp16hud73yMiPq4OsS0LBK2w2lG0xgeMfAp+LSEwfwyxJQjfneUX0l0cWxUoFAFHObVlfWXqyTwEFBLSy1xooi+NoEtKDSAnZ+ASnxAF+zD2hRpTVI5RMT8DUJaEWlXdqRsNVNThTBQ721uG19XFYI3SSOP82R/IAcSKs6OaIFvpFWuDmVdjEDogGK4bE9JzW5uUUvWhMC8itRaefrIyYsYhPd7C5aDmeHIRPBl7JMjadfrNJ2YlQJmv1zEZziPwResr5KG7kQqKq0DxZ405/mu8RGPNXy7r1Zb2hEpY1eDhDR7DC6+TK63vJsOMNRN1new4uHNExBgyptNKuAiGZVQWQaeC31rX5sLS8AL4rLwxrc3vQslxSjmATdBgJ5/kWjcZHzwPm+E/qD28UnfoFQoF5MN6TSRpeAKgmVRQeAneObYIaiOHiE6LJe0KBKG9U+YHF5TEnwwJ/omefkd7X1q0NVpfVvcGGuwOlMRk1ZtIiOtdDgqGSGkcnHkaluzng97ChdI6xEuVQnRAA3WVZpg5tsPzsoV6rjdWw9oF51WIlKGx8PWDgyV3LDaqi08TRVqfcqKhk1UYawKiVpNVTatrWtbW1r2xrYfw1+QaIvJVPOAAAAAElFTkSuQmCC",
    "tool": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAEIUlEQVR42u2azWucVRTGf+fed2Yc0mnMQkEUC4IUCy5E0IUfmUKtojthstdlcePCpcT5D9z6D7jILESwYkQxQ221VfGj0IWpogtBqtI2Teh8vO99XCRT+5X3TSaRvpneH8xqmI/z3HPOc86dgUgkEolEIpFIJBKJRCKRSCQSuYuw3Gcl2zuRmO7uo5yXG+fALO/0j3zG/l4f56dQtkYps8FPoX0Jdvw5uwjQWpDvzFk2vgCSYabZD3Sv6nzvPNNKC4vljiEhX8WAxdXLvPHNq/bP7BdKuoct3ZEAz36kGZ/wu6vSKLMA698Z/BSEHsvq8drSK3aytSDfaRGKekO+AJ7z5plRhkouARKZv4cEkYaMt7pH7d2tlERRBvxinhmlCKP0jiARzHCVBqRXWVhb4VhRSbiJ8nTDITRYIfV15vZN81XzuJ7J6wcTJcBGTpsZyXCFFONR6nw+u6i3X1jUFPNycKNVTp4A18WWDciSOjUcT18RtVHDvJ5kEiNXIB01xOEV3hw1RJDRvtEVJisDhCTSyjQJYlk9mt2j9m5rQX59SrzVEicmA0YOUG2Q3OwAnZwmmBS9KSIIhPJt0Gx72SQRdjN+X8Mj0uHaTTNAwUS4qQBpgtWgkdRxW5kEs/6tDSb3g+u7VH4CSyAM+Vkpr3df/G8K7FjxTpBstlbWaqyox5Fhn4RNNFwfmZDBFOJ98zSUFQxNQlYhpH2OIZZdwAW3g2xIwc9gaz2+PfOyrRSl/PbuA7bI85/qMe/5MQzxuY1VyKqYhvzRfcke2v2NWK5tti0xc3tAa0G+aBsFsj/FA5ZQ0YBgOZLKCEkVnw45zbxcq0XCObLdCL7TImw3+EIBivbq1oLozFk2+4kOmAOsoAsImQcT39G2cKGp0N3G7v6/TEs7efGF+zZKSBywZD3Aos8LA0Lm+Brg/r+449dYOxJgFIDgYWXrc3je6TuPy3qsuj4/jdJ2TwtwqHXtBB9RKHQrWRUklmlwSRtr954WAODJ91QxqBOgYFgKvgIOTnQPW9pcwlMCxhdAsrZZqD/IPsHBMATLt1VTgAAnylL/u5IBPuALu//GqJz1GJhx7qbyuaOMvQy1OrgOZKHGoUqV6bS3voxslv6uisv6/Pb3FX6VZDaGZ5cyA2RY0X2hRHA1QJw6N2eDuRKt4WN/kdEM4ANPWHK7u5ZbSgBn/ABwYak8F6w7P4mMGfOFAvjsKqk5vgRoNgl7XoBrQXgeD2nOECTkKlg24NJaxjJAGzQxGSBoSGRApts9jKFVyQzOnjnN6rzkyvRL7nguINk7oMVTqttlDvoa3gL+dnIqw1f3Q3+Vk7QtLDWVQHlKYGwbNDM99bEqOM4OL3OeTX4+E4TBRZzEh6PS6RIpDTu2o3lpS32kDYr/4ohEIpFIJFIm/gWCTuwCIngjBwAAAABJRU5ErkJggg==",
    "picture": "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",
    "light": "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",
    "import": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFLklEQVR42u2bT2xURRzHP79573W3LbQUxINnL9ST0RIhQP/EBIJA9LA1hhMHOfTg1Zior2u8ePTgBRNjTDTaTQyJCDQQ2CUYQ0g0IZEY9aInDthi47b7Z978POwWSmHbpbt9u8j7XTbZy8z3M7/5zcx35kESSSSRRBLxR6hqMjPqLf8+WepVpan/Ygi/I+JFdP93utvv4x1VBrCcyot8Q6iGrLg4u2PiTnsEDpzVEb+PgknxqgmY8Af5+sBZnSIrLu7pECuAmzkEREXImjTp6r+Uo0WqdhEnhum9p3VrLoOLczrECmA4gwIo9KhF61PQJ8KoErg0ASL6v82AfL7WnlF+NAGC1oAgIAbnWzTukmToTNgHiyMdWQU6AkClM2K7KQNIACQAEgAJgARAAiABkABIADz+AFQyusLa2tSjbPvbaoMjJJoTovv7WXN92g+g/W1tHECd/mgeT6q87fUy4cr84UqEBZFboarJSpvsLVUJp5H8GOZhbbUCYcNTIARhGqHE5z3b+dBZJrytnJQ0l/ad0aGsiAtVTTvEZ3KYbFacVPgiGKq15W/lpARceum8btcVAxILgMyMelkRt38PL3q9HC/fphqViSpzVEwPu/w0s22BUBefm5RobFZPeVt4Y7mt8hzlYJBdaTghIjqax4u/CEZsEQPOIQKeCD22iPXSjLQMYZV4f4A3qwtYEQIBD8WoAo5tsa8CuQwuDNWkfa7ZJX5KbcNXV3N5RPCrCy1DeEB85Q5WpFaz1OG8FIFdpKiGL1GVQh4XXwaIaBa4cFCKtsxr0RLXg4EVEMzDIfQuNZemo/l1xKcxwLxb4mjhkPwaTiMbvU/Y+BTIiiNU88Mx+at6i4NRaX0I5w9Lea1iVa5gUJXCuNg1xSvzUZGDV47I5cyMetkWLlNaqwH1i4yrx2XeltaHMPKt7qgvV/6DUx6T6sEhomOz+um64o/J9dHL6ucmJWppZ9GOZXp5zd93Rof8NLNempHqAlbM3c7bYAA/KvGzeuzVEm/1DPFRZR4r4EmAaJV50jxNlY+DAaYq8+uLL4yL7YqzwHKRu3pk7Uzw+3meMqdFeEYtsMIdVqhQ5iu/j6lmRr4d4tuWAU1nguK8FMZVa4pX98RLgV3CidQGZrPFtx1AMxAA1yjzVOMVvykAmoSw9h4oJvGb5gesVxO6RfymGiIbgRC3+E13hB4FQifEx2KJNYSgVFcUv6gT4jetCDZTGP1+Rir/EKGo34+v1fjFx2qKrsyE0hyH7CLnvBSe34fvIn7phPjORHjvWDxxUXcfuKjjo6H6y0bLk+FFq8rqU2EYakcs+o6+1Fge8VymdgrsagD3dbaLI5Or1bXcJA7aBbVDz1jj6Hdz9wIiOnFRd1tLf+Bxo1zu3iwwhmf9PrZc+oQriETr3RnImvSmkeHn8HcO8pnXy3GNICrxjwhOFRFBu2ewa/0Rw5DXB67MNeD1yy/Ln+H7ahrZZg0BZFS9nEg0ek7fSz3FB6XbWMAYv7svVDVC1WFTOwgqc1wgzeGxMVyjW6qGU2CYu684j9olLIIIGLXdM+oNclpE8Ct3iBT2B5bBrMjfjaZCQwA372XHDS/FiC1SVrpcPHedpsjvJWWL/G59iqoq0qAONASQo/5q+3verS6wJ7Wd4bqP1+WFv+ZBRiUWEKYK41KarC3h0aPvA+pp88KMDg7u5ISLGHQWRLsTgwjqDOoFuOoiM1dfkd9a/wjjcd0DrDp3tLYTVJWN3r52Kgp5XNyf3ySRRBJJPHbxH9VbkSuXXYRsAAAAAElFTkSuQmCC",
    "send3d": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFLElEQVR42u2by29bRRTGf2fm2m7cR5rSIv4AYFE2SGlBICVOK6ANgaXbRVdIUAQsEBLiIQHGbGGBkJCACthUXdgLEJA2FW1TBzZILYtKVOIhIba81LQUkvje+Vg4CekjIU3Sa7e5n2RZsi3PfL9z5sy542vIlClTpkyZUldFcuWa/MzzanPvrnhNslXhvTSqCKDvc92z47g+GTim4wMj2jv3vTRlaZtv7LC4/zPd59dywhVYowRcHqbO8ezYoL3Te0q509usedMBmGN+u1/HiAKb1KQpcDgUrSFK/mJ/Y8gOzHz2pgFwifm1HMXoSSYJZrRqgRAO+S5cciFdCK4t5ifmmG+FwQhYMkHi1/NBaVhPNHZYnEZNcG0x764yrmEkuLQhuI4w30YIrmPMCwFKG4Jrg/lw1eB7DDCUbia4tM27Au4yCDIHIWF8GoRQepngUjTfzPfgkgnexjjuiyBIBMEXwWBMsM8XMTwhLQguDfMSca6b3NQ4H44N2nMSbm4HogAYG8Z226GpcZ7ya/BpQXBpmM9vJIrPc6DxkD2OZIgIXVEEQ0VyXw3Ze8kF9i8GQu8p5doKoFyTX6z5k7tsf+/7ymEmm6cQVs3C7sMqNIbswP9CGNETp7dZc7mX0ksGUJFcfY8l/cN60K/nKCxsvlyTX3fnFXG/QvcO0ux9X7kFIfxD8F180HdYz9f3WFKRXLoAJKuCSl/oNhdxCOhJpkgWMl8vEwYGrh75y3X6SWuWRhXNCyFgySRJfj1v9h3VzqpZWGomLAlAuY7DTETc7Ytsjv8mNodfyDxmupYxZgrdJRDcJVtksIjEBwYBft2ytAu7JQGof9dKZSd+DhPELsKT0EQ0893LN78ABDedCU0ZMsMLzgDc+htKbwlUWyk3OmjfhyYvR0Us6iaX6yHXvEDt5C7bX5HccszPhdB7arYmvBB14aMN5PIbyU+do3brBQ5VKq16tJTvX/JeWt9jSaUiV33Y3uob1rf5TfQ3x/mpscsOUpGrgpZrfrYmTFf7+iP2Zt+wTs+OtdsOzjSTnXXAucDOAVA6ohM7x6T+EcX9I4p3jkmlIzox9zPLHeu6Z8Dly2GmCF3XU5zrMNaKtJNLXX+dMJZjlSsDkAHIAGQAMgAZgAxABiADkAFos8TijstuDgD23+mNCReaYHDH/Z9qfdUspHm/UNSmcEcYAREAUyBgbHZR+vNJNQPO1mcPLt9zEc7lyOFwhU144OOvhzhXrsmv1EnS4pIxbVXkqFroO6JnojwvSRQNDgbPi40BJluzSg9Amypea433fqZiaVQbb4g5l2vy5Zp867e95T/m/rhZGlVERW4lvnd2nit6UHqj3sW5iHkvruqaaecx3RPHrM15zkxOtmfPXlRVd9weFVl34l3GMEuQbKGaYgvSex3behfRlm4+8l3sUwLJBONmBAkzQ50T7NZ8zNHjixAm+QbYO/qA/VJ5Ta5atXBNAMqSr5slpSN6tbCZNyZ+Jwacizq7fVaCFIgLt5Cb+pMvWcPDAwOEql0dwLxLYCvT0TUejf8hxjADp5jO3qIMMyOaOkci6MvFdFfN/phvKcwL4Ox/2XHGF9geX2RS0Pn7c2uGSdRFIb7Ij3HERUlm89SBeQHUodWTD/NK8zz3FTaxVXFbWqdrrQWYI0omOI/xdGOHTexp3TuQXHsnOJ02vTV1d2/hsZDQHWIwdSYGMxQc8jlC829qXw/ZDzOd5+rrAWba7hW5FpCsdJIb6n89jZOE5UU+U6ZMmVaB/gVCF6UB9mfGSAAAAABJRU5ErkJggg==",
    "move": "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",
    "print": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAEbklEQVR42u2aPWwcRRTHf29m9s7nfNiBigKJOkg0RrJDwRVpkZCQzh0KDUGkCQVSSAHrzQdSlIYmDTWisGmoERImwVZQoqBIqaBECghIIMax925mHsVeFARYuTvv3sVk/801p52Z/7yv/3sDNWrUeJIhla+gurs1RLS+pj1rAaoyx4WDLX43lqYG8oHXK/4/JZbtjVXJfFVbdJWZvYi2eWemy6EbgekZTwCmBv5EDzQhSg/zKnC5o8t2RRbD3iCgj0BLFJ62mAOKDmVwiiJYlJhUuUc3Bh/rKUGVoCAyOAFEJRgh6p4moDi1SHH7IsNxJ5VnKfOkZ4GagJqAmoCagJqAiuuAXeRxVcHoniXAk4tCE1RHO7wVqbhWqYYAEU01NU0O3gO+MTRFIQ7xhWhwxpP/LGzdQpEVOnFPWUAGrErmm+ixQPcXgzMMSIKCGqxE/OuX5cPbHZZNVX2B6lxAstjRZbsq2U8QThicKBIfffjoE1o2sP3RVTn7RVUqcDz9AKCtqVuVzC/oB5caHDjRZcMLxu2gAINjynry757l8IsAK3RilV2hyrPAKkuho8vWsPWeZ+umpemUGHcIeihhw6HHVmQxHOaWVt0Sq74O6B9gTS5uKN03FA2Ci4qGQvISKX59QstGuqevSHazranLJItVb28shdCKLIa2pm5dzt2I5O8mTDtLwzoaxtEwBmeaHEy6bH62LmcuPXCbcexNGCf6rbIjevZlIdqH9YJniv14uLYmpzYe/I8a/zcL6KOjHQudf7tKxRG/Ro0aY4oBqtJmyZZbUBEZQ13weGO3g9b/gCt9gyK6oOlTjuRtj3emqPFH3rhCtEyZyObn6yI3Uk1NmRViqYymmpqvoJEjXzaZeSmSl1BsFiMyz/27ge78Vc79AKmU5Q6uzNvPROKCptPAC13ueYiqpUx3NDimDgn6HML3HX3erDyWLgA4cvW0nCAmMuREdAcTjSgGSxyuqzQxFzA5cqnBvuOBLrLLJRTFkBDY/taw9cpRGr9lLJUmk11pwQ/IWIJCxb21oOc/LQSPL+GWnORsXrsuF/44qqkpes2Pi2DSdHKzhRLSYikuMKenZlrMGst2/xnMDDlq4hBPYh6FBKIjV3j4fOaKnL47MQJSTU3Gkh5h6U1D83ykKzqmBoug0dIwAb88w+zJee70Rq0NZGTTE9G2npzNOfSjJdmn+LGqa0VJaNFjs70u2dejdo93FQRzZg3Qi/gSc/7AiBFvDaY5mSygiOF+L7LvfsL0bKTL+Gat2l8rIsgdgMN0dHwE9EdfmWQb8/r+a4HumUDPFj6gUn0MkGBp2kD+ybpk14u9yJhiwN+k7p/cluvycW+SWXhOjyf7eUZryTxibeCG+nDJUrfEiDCyZB5489VI3fIoGFUyu0FvvzqpWxoJI0lmN5y/lCt1y5S0o0rmYV2gVKlbZlU4qmSWodxMigdP/5ztTRqBqE2mxfPrtTW5+ITPFnU4sxzJhnea7U0a9WyxRo0aNWrUGAp/ARDKKOIh2LzHAAAAAElFTkSuQmCC",
    "printeye": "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",
    "printsize": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAD70lEQVR42u2Yz2skRRTHP6+qu5Pszq4H2QX/AXHxpOKyhoW4J9mLt97jSi6eBdkfKjppWRBcPHjdq7fZkyAe1oMOSHLQsAdJLgoigoLij2R/ODNdVc9DT5vJbEw6mAxJrA8MzMzrb3fXq/eqXj2IRCKRSCQSiUQikUgkEolEIv8nZFurIqBHYJSy+0Hk2rFHZZZz7VhUZdcRcE4/mEkYTFt66unLYRq0ZUoB7jOjy3J9rXEKqKossCB3MG8K9lXFH1eC7JQtBzS/FawX9JMUf7VL8RvoppSQ8VC5LZf8rC68lfLYjZJ7hz78FSXjBH3W77yEXgQopAiPOkBVQJjlSitw/DuDfTzgEMQoGgRCdUOMIGZkcXSbH3jg7IA4Q5oG3NklaX9VTzRAMhYzGtSlIBmorUJIxZJZQ2oBAiWBwdB3QsJ0Wn1XQA6Y/R+nWEHUwsnxCEke/WNK/cZsB0tmA4NuYPDF8JIXDdlcoETRnufhhwo9xRghhANkD4AZnV7F+B0dMMwbEQSBYMisMvh0UYr3AWa1fdWQzgVKBB4uSnF9VHsw7Nmcpwyy2QFUi3kDB4y7I0BrTtsJQB9adphfCnJe3zhlyf7oczKdYr0skRNsY5+kvgmm4XYSulK4rhSuXgxHHOS6UriSlutK4SD0NnSi4/ZJ6puQ7NV20+InHc7Kk0oIoKIgrmEBtff6PYyA8cJ6h+PDE4bEGDIRUENSVmeKyektqQFN9sUBQhhsDtGK0zytKCL4a47+CsjPwGuLcvNem7bUM7T/envN0fvGYNdpsBg0coCCybVjc+1YRc7oRhomIEmuuf2FFcnpmCW5cfdPymd7rJ1ZkoWPcu3YVVbl9PAe+69/526PH54z2FcsqSj47RyRNFoCkb/qyumctqerEsSghN+/lPd+HVesSjEABgC1jupFJqJfllvleX33xybDS3bIJ1EcQnhqVosL1b9hMeBeNtjU4T8/q29fMBhrRoqMer8VjG4uUQn7rQ8EKxA84RlTRYrsOgLq3BLUevoI6WWDvVw9wBFwCoIg8xkz8w3TCJmA3oxUL9VZBqPV1qmNCiHLlDrUgvj6fopTh6/daUZXYsfA76L7pBPQ19fJxvsTQBK7RSlsRttGuXZsl2JN4OOMllXUKwQdWW2r3xufXZ1MJ6OvrxteG1zGscTT/3aGY1+rqtwmD1tGQG3I0NdLHpyyTF2sT1WHrx1S9QIEMZ5yBfz8Z3LlwYLeN2zZD9iCF7R4Xkhajh7J3hWNE3ZC5gd8v7Qst0pUpVmDVFX+rYl4eFtDbbPrpmiuuYX80I/9NpcCchT6+5FIJBKJRCKRSCQSiUQikUjkv/I3mKn72u5wF14AAAAASUVORK5CYII=",
    "printstand": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFhUlEQVR42u2aXYgcVRqGn++c6u7EgWQjmojCXonITGBdEMyPMKsw4I2yNx0QvNuFVVlcvJBVVqgpNeqFKCwLCnvnH5j2ygsVvNnBhcSwLsomUXRRFBSNEIj5mamuOuf1oqbHyaTHdLp7Ov7UC33VVafqfc53vu/UOQdq1apVq1atWrVqTVhKXarUIVlbbf+L8Z0qdW0dON+wZG0d8Aj7WRpvq+2RVszt1SMze/TY83v02Ft7lc2de+3kQNgkjHeYFpZFgN16dI8R/wDuLk+jKSICIuVbRvKPa8jf7FjW7YHosC9i6KcFQFibA67D0RXje7V/TsQHDDdneAJLCIXll3CeloEjUhwReuYk4cVjyyBmlSYLzAfM9OMG0DNu+8L3ob7auCOwJEE0zK1+viCA8DS8IyH0AVFFRDuOE4RthPG20uYXtG4T5Z8dyZxhlOQRJMMulPGjkCoQDQL5EYf9vcC99o797etxR8RoACSbZd4vWFYCTCttbsXfZdj9jsZOiATyXo9fbKlbA6L7teC5iHv2XBDE3jCbHADJ2nRWeny1cU9jZ6QkUAQwDEat8VFIDu89rb4gqqHxfb7ZOABrevwm7d/RIN4R0X2e1s5IQaAIhhngxpxZJSw4XNIDAfasKF45aNmHw4IYDIBSNwtutXFHvMfgbk9zx8YavyCIHPSyCE8ftOxID8Q0R5UNAMIuZLzNjPVCfa3xQE4kTMh4PxBVbknYRKDogl5aDaIaqvtcxzphpAjYpcev9cQ7he71NK+qjMfSkKcyf0m/KoRWg8hFfCHB//Nte/jwcBGwnOQ+54MbPe5BR+P3niYlZ4kUxXLlMyr3bhIzynULcAVAhkVAhjUTpgAoWXw3Eve3iG8sMJ/3K5tJfyym40rN45qC9wPdk4HudaDrHc1tjgQQkYAIiBgFceXujYGyYhZMgDPMObwZCYZ5EQgUZ0rOfCr0Ebj/J1hR+bQcYWun1Rf1krN66oqcMzPAbw1+Y9i00HWO5FdjhrKeWZbNUpktzxr6TOhD0H+N5LBn8wdX8esvV89Gh06CqVL3L3DbmdF6HyVDQrE+84Pef2Mx21bbH2fatnNMIyfBc3PDPlc1PDyUylC+6vHC0cDRGNHsjDocFWQa9AvSxpCDB4ayxKmdBjc4/K2Guz1Qxqp+Ji5Qvid4tYn9B6aObYTZCX4O/zCU3UqvN5r/i5TOUEiYapScfuigZU9upNlLsiCydhoNkPPtFmPrx4a7XIQiYapRcObRFjyymcv9m5woNsJsP01u9mamBebDgmVlQktaA98gLlhWLnIiYFmchPnJAviRqgZQA6gB1ABqADWAGkANoAZQA6gB1ABqADWAUSTZBX9gSJb3fW51zWmutoHaGtMRGjc242Ya4BcxU6S1aKxdn7eAmd61PxWDtYVQOvL7J6OZx3q7LTfriW2eJQXydXum5EpL+EYBdy24y0RUtcMkgMtu1oPbPC0fyNddxva0FNhh/+bek1gWV+APKRup5800q/SKguR5YJcI5y119XmeDDYZtlkrQWAILQGLvWt+oAEZDsN/Eej+8ZBlh1OlLhvykMTQAHqbJjm83mLLXJdT2MAjSug8j1Ydpxjwbk+LSPe4Z+mGt3n8KxDDRIIbtvczy2LOt1vA9nQ5HYBYRcAgP6lfo4PeD1LB2dLT3C4aMxhq03ETzwEJLZXYomFTImrErXK7mIA0nIvEIFy4ZEnQs6iSTZuFheWNTGMiq9kGKDp8QxRx1JaGUnUC9EDcxfwzLbb+pWRp4DE8cuUlkrCJLqcONdHc7+BsxryGyQEjVAGsl3h2K3vYkdwS6GoCs8voaJihTwLlXw9ZdmLUUvjT1ogzwrHEbO9U1iR9H2PGxn1stlatWrVq/dL0HXyPsV3AqKyJAAAAAElFTkSuQmCC",
    "printsave": "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFFklEQVR42u2bTWhcVRTHf+fe92bSfBgrRRRc6ibZCKFNJ6AjgqCCy0kXXQk2RUVEUFvB5s6rXRTqQl21DeqmdDGzcOPGRQspklQkIoUE/ABxWxDsV77ee/e4mMTGmu9M30zad+DNYob3zv3/7rnnnnfvHcgtt9xyy+3hNWmVY6fOzNAvfUzrDP1Sl+H04cGuzvz/u9Z1RqZWVhcAHFR3YEhPfTOkpy4NavXQyt8e2CFQVheMS5QM6fES9Fy2BB1KiiEk5va7kxJ9MaDnwik5GmfVJpO1+JKe2C90fwu+I2E2TlhIF5lNLMXPh3T0yJQcjbOMBMlefPE7gb0pi14wSx2gCkYtBeOZG5mQk2PL9+z6CNhYPIAIeElZTA17zg/p6JFxiZIsIsG0Xvx/IJisIZj2EN86CKZ9xKONK1sIpgXi/erZ2EgjKWumkWCyFm8IzT0QVDAo6Y0lENqYFbKBYDIUH4d0G8/CZ6CXLEUUUkW9pQBwRdHDlqKA8VlBMFmIV0gCusKYO19Oysn39F+/uvSpAI9clehizJ03LQWbFQSThfiQriBhdmxS3BuoikCwSgb0Tp25Kp+c9cyNbAbCgJ4LWwqgojW7BfEjAzoSIqK6RiKMJPIv6zvFCTk5thkIU3I0rmjNtgSAU2fqMpwO6omXhI4NxVe0Zrt5Ujd67iCPxQM6Em4AwRs6zpfUvV+X4dSt9np9XwGoSkSkZXVPGIKLDfFxup74OhX/who9f69Nyfm4rC5YB4KkxKllz5mSuhcjifx2I2FbACrUDYKmBM8GFPclLCSC2PXEI6Jb8bGc6O6BsHKK9IJJFXkF4DrTkhmAOtPaqGj0j5Q4MVgLGoPGIZ07Fr82hNAsRUIMooKxAtcAHqdfsxsCEvmKVuyEjP6iJB9ZihLQGYZ0hwlztUlxI06d2Yn4lRCWc0LC/IeWom346irE3K49xfTF5Xy0nedvey6tSz116kwk0acldT8FdD+fMPf7pLgLqDMRVd2p+JU5oaI1W5fhMyV1U3d9VS/sdD1xR8VEJJFHnZmU6DJweWWEQNTUmr0uw+mqvhr1s7YEwMrhcJ0+WQ7Z+7d+1XxfQXN6p57Zmn6zfWW2KNqulgPIAeQAcgA5gBxADiAHkAPIAbTYdJPLZQ8IgLvrBI1dkARBnhnSD3oar9ia2cmVoEUdHoB4AQ8qivfAPoMNHugImKFfGr3uzxqsEYIQjCnQY0G//p7Tf1e0Zpu1krSpWMx+sDuDRL6k1bcFexzoBC6EJMfGqS40WpUdgBZlvMYYH1DXWVb36K5oc0UrtqI1i6o041q5uVlWF6DONOO5d9vZzOjOMCvfj0jb+Swgogf11AFP2qWE14rc9O2qOWXP00LQPcHPVxBJUZX1coqsT68qfRD0Yr6yFA4rHs/iDUX80r3tlKwEUIPsNXTgiX9Q9NCknPhzaf/CbykCKtRNXaK0V0ePFeg5vMDNRMAItredx4PiNWE2KdAzuMitsbK6V1mnylwTQN/S/p8iryUsJKACYpS0zacoEYEg5nYK8lzAfG8kp/9aaygEGxctXLOE+1PmF7RxjG03pL80oFhMWPgtoXhHVUXWyANrAqhT8ahKgerHMbOlAj19Skr7A1DABJ7FmwZ5a1yq88M6Y4F065XgUtgM6LHeDnpeV3yvxyO057QoiHpELYFf5FbtRzn963LluROgu/efHJs4OrM5capSpmp3k/Zx8Dvr+dxyyy23h8D+AXGijGEFi3DvAAAAAElFTkSuQmCC",
    "printship": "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",
    "printme": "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",
}
# ---- /LOGO ----
