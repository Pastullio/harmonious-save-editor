# Landing gear in Blender (add-on 1.44.0, owner 2026-12-29): a starship .glb with DryDock's "Gear down"/"Gear up"
# clips comes in landed; the buttons put the gear up or down and it stays put whatever frame the timeline is on.
# Usage: HSE_GEAR_GLB=/tmp/gear.glb go test -run TestShipAnimDeltas (in desktop/), then
#        <bpy python> test/e2e/ship_gear_blender.py /tmp/gear.glb
import bpy, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../desktop/addon"))
import harmonious_live_link as live
fails = []
def ok(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails.append(name)
live.register()
bpy.ops.wm.read_homefile(use_empty=True)
holder, n = live.add_starship(bpy.context, open(sys.argv[-1], "rb").read(), "Test ship")
ok("the gear clips come in", live.gear_clips(holder) == ["Gear down", "Gear up"])
ok("it comes in landed", holder.get(live.GEAR_TAG) == "Gear down")
leg = next(o for o in live.gear_objects(holder))
def tip():
    bpy.context.view_layer.update()
    return [round(v, 3) for v in (leg.matrix_world @ leg.data.vertices[1].co)]
down = tip()
live.pose_gear(bpy.context, holder, "Gear up"); up = tip()
ok("Gear up moves the leg", up != down)
bpy.context.scene.frame_set(2); ok("…and it stays up on another frame", tip() == up)
live.pose_gear(bpy.context, holder, "Gear down"); ok("Gear down puts it back", tip() == down)
ok("the clips stay on the part, muted", all(t.mute for t in leg.animation_data.nla_tracks) and leg.animation_data.action is None)
bpy.ops.harmonious.ship_gear(name=holder.name, clip="Gear up"); ok("the button does it too", tip() == up and holder.get(live.GEAR_TAG) == "Gear up")
print("ALL PASS" if not fails else "FAILED: " + "; ".join(fails))
os._exit(1 if fails else 0)
