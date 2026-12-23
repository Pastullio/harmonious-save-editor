package main

import "testing"

func TestHudSampleWants(t *testing.T) {
	for n, want := range map[string]bool{
		"TEXTURES/UI/HUD/RETICLE_DOT.DDS":                true,
		"textures/ui/hud/anything.dds":                   true,
		"textures/ui/frontend/icons/crosshair_small.dds": true,
		"textures/ui/frontend/icons/quickmenu/wave.dds":  false,
		"textures/ui/hud/notes.mbin":                     false,
		"gcdata/gcuiglobals.global.mbin":                 true,
		"metadata/ui/hudlayout.mbin":                     true,
		"metadata/ui/emotemenu.mbin":                     false,
		"textures/common/spacecraft/fighters/target.dds": false,
	} {
		if hudSampleWants(n) != want {
			t.Errorf("%s: want %v", n, want)
		}
	}
}
