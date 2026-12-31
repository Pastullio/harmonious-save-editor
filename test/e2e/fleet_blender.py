# The LiveLink add-on's freighter and frigate list (add-on 1.45.0, owner 2026-12-31: their own button, not in the
# starship list), against a running app (HSE_LIVE_FILE=<its live.json>) whose page shared a freighter and frigates.
# Checks: the check-in fills the list, Import draws its own row, Add (source FLEET) brings the freighter in as a
# backdrop, and the camera then draws as far as it reaches. Usage: <python with bpy> fleet_blender.py <addon dir> <want model: 0|1>
import json, sys
import bpy

sys.path.insert(0, sys.argv[-2])
import harmonious_live_link as live

live.register()
live.check_link_now()
out = {"fleet": live.LINK.get("fleet"), "ships": live.LINK.get("ships")}
out["items"] = [i[1] for i in live.fleet_items(None, bpy.context)]


class Lay:
    def __init__(self, rows): self.rows = rows
    def __getattr__(self, name):
        if name in ("row", "column", "box", "split"):
            return lambda *a, **k: self
        if name in ("label",):
            return lambda text="", **k: self.rows.append(("label", text))
        if name in ("prop",):
            return lambda data, prop, **k: self.rows.append(("prop", prop))
        if name in ("operator",):
            def op(idname, text="", **k):
                p = type("P", (), {})(); self.rows.append(("op", idname, text, p)); return p
            return op
        if name in ("menu", "separator", "operator_menu_enum", "template_icon"):
            return lambda *a, **k: None
        return None
    enabled = True
    alert = False
    scale_y = 1


rows = []
try:
    live.HARMONIOUS_PT_import.draw(type("P", (), {"layout": Lay(rows)})(), bpy.context)
except Exception as error:
    out["draw_error"] = repr(error)
labels = [r[1] for r in rows if r[0] == "label"]
out["has_row"] = "Your freighter or a frigate" in labels and ("prop", "harmonious_fleet") in rows
out["fleet_ops"] = [getattr(r[3], "source", None) for r in rows if r[0] == "op" and r[1] == "harmonious.add_starship"]

if sys.argv[-1] == "1":
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    before = cam.data.clip_end
    bpy.context.scene.harmonious_fleet = "0"
    res = bpy.ops.harmonious.add_starship(source="FLEET")
    out["add"] = list(res)
    held = [c for c in live.backdrops()]
    out["backdrops"] = [c.name for c in held]
    out["objects"] = sum(len(c.all_objects) for c in held)
    out["clip"] = [before, cam.data.clip_end]
print("RESULT " + json.dumps(out))
