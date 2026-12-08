package main

import "testing"

// A hauler-style turbine on a joint out on the wing: a rigid mesh in the joint's own space must go there,
// a skinned mesh (vertices already in the model's space) must stay where its vertices are.
func TestRidesJoint(t *testing.T) {
	cube := func(cx, cy, cz float32) *meshStream {
		s := &meshStream{}
		for _, d := range [][3]float32{{-1, -1, -1}, {1, 1, 1}} {
			s.pos = append(s.pos, cx+d[0], cy+d[1], cz+d[2])
		}
		return s
	}
	bind := identity()
	joint := transformOf([9]float32{0, 0, 0, 1, 1, 1, 6, 0, 0}) // the wing's turbine joint, 6 m out
	m := joint

	// the Iron Vulture's turbine disc: no skin run, so it follows its joint whatever its vertices look like
	disc := &sceneNode{Attrs: map[string]string{"FIRSTSKINMAT": "0", "LASTSKINMAT": "0"}}
	if !ridesJoint(disc, cube(6, 0, 0), m, bind, joint) {
		t.Error("a mesh with no skin matrices should always follow its joints")
	}
	rigid := &sceneNode{Attrs: map[string]string{}}
	if !ridesJoint(rigid, cube(0, 0, 0), m, bind, joint) {
		t.Error("a rigid turbine modelled round its joint should ride the joint")
	}
	if ridesJoint(rigid, cube(6, 0, 0), m, bind, joint) {
		t.Error("a mesh already modelled out on the wing should stay in model space")
	}
	skinned := &sceneNode{Attrs: map[string]string{"FIRSTSKINMAT": "0", "LASTSKINMAT": "2"}}
	s := cube(0, 0, 0)
	s.bones = make([]uint8, 8)
	if ridesJoint(skinned, s, m, bind, joint) {
		t.Error("a skinned mesh keeps the model-space rule")
	}
	// a joint at the model's middle can't tell them apart: keep the old rule
	if ridesJoint(rigid, cube(0, 0, 0), identity(), bind, identity()) {
		t.Error("a joint at the origin should leave the mesh alone")
	}
}
