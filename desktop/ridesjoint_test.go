package main

import "testing"

// Under a joint: a part modelled round its own pivot hangs on the joint (the Iron Vulture's turbine discs); a part
// modelled in place, or skinned, stays where its vertices are (the haulers' landing gear).
func TestRidesJoint(t *testing.T) {
	cube := func(cx, cy, cz float32) *meshStream {
		s := &meshStream{}
		for _, d := range [][3]float32{{-1, -1, -1}, {1, 1, 1}} {
			s.pos = append(s.pos, cx+d[0], cy+d[1], cz+d[2])
		}
		return s
	}
	rigid := &sceneNode{Attrs: map[string]string{"FIRSTSKINMAT": "0", "LASTSKINMAT": "0"}}
	if !ridesJoint(rigid, cube(0, 0.1, 0)) {
		t.Error("a part modelled round its pivot should hang on its joint")
	}
	if ridesJoint(rigid, cube(6, 0, 0)) {
		t.Error("a part modelled in place should stay where it is")
	}
	plate := &sceneNode{T: [9]float32{0, 0, -90, 0.6, 0.6, 0.6, -0.1, -2.2, -0.6}, Attrs: rigid.Attrs}
	small := &meshStream{pos: []float32{-3.8, 0.7, 2.9, -3.6, 0.8, 3.0}}
	if !strayOnJoint(plate, small) || strayOnJoint(rigid, cube(6, 0, 0)) {
		t.Error("a small piece placed only through the joints is left out; a part modelled in place isn't")
	}
	skinned := &sceneNode{Attrs: map[string]string{"FIRSTSKINMAT": "0", "LASTSKINMAT": "2"}}
	if ridesJoint(skinned, cube(0, 0, 0)) {
		t.Error("a skinned mesh keeps the model-space rule")
	}
}

func TestRefPieceLabel(t *testing.T) {
	for in, want := range map[string]string{"_Wings_S13xNEVER": "Wings S13", "LandingGearFront": "Landing Gear Front", "_Thrusters_D2": "Thrusters D2", "Thrusters_D2R": "Thrusters D2R"} {
		if got := refPieceLabel(in); got != want {
			t.Errorf("%s: %q, want %q", in, got, want)
		}
	}
}
