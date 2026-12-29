package main

import (
	"encoding/binary"
	"math"
	"testing"
)

// a GcGameplayGlobals in libMBIN's layout with plausible flashlight numbers
func fakeGameplayGlobals() []byte {
	b := make([]byte, ggData+0x1D00)
	binary.LittleEndian.PutUint32(b, 0xCCCCCCCC)
	binary.LittleEndian.PutUint64(b[0x10:], gameplayGlobalsID)
	g := ggFile{b}
	for k, v := range []float64{1, 0.95, 0.85, 1} {
		g.set(ggTorchColour+k*4, v)
	}
	for _, p := range torchStrengths {
		g.set(p, 4)
	}
	for _, p := range torchFoVs {
		g.set(p, 50)
	}
	b[ggData+ggTorchDisabledDay] = 1
	return b
}

func TestPatchGameplayGlobals(t *testing.T) {
	in := fakeGameplayGlobals()
	out, err := patchGameplayGlobals(in, torchChoice{Colour: "#00ff80", Bright: 2, Width: 1.5, Day: true})
	if err != nil {
		t.Fatal(err)
	}
	g := ggFile{out}
	near := func(a, b float64) bool { return math.Abs(a-b) < 1e-4 }
	if !near(g.f(ggTorchColour), 0) || !near(g.f(ggTorchColour+4), 1) || !near(g.f(ggTorchColour+8), 128.0/255) || !near(g.f(ggTorchColour+12), 1) {
		t.Errorf("colour %v %v %v", g.f(ggTorchColour), g.f(ggTorchColour+4), g.f(ggTorchColour+8))
	}
	for _, p := range torchStrengths {
		if !near(g.f(p), 8) {
			t.Errorf("strength at %x: %v", p, g.f(p))
		}
	}
	for _, p := range torchFoVs {
		if !near(g.f(p), 75) {
			t.Errorf("fov at %x: %v", p, g.f(p))
		}
	}
	if out[ggData+ggTorchDisabledDay] != 0 {
		t.Error("daylight flag not cleared")
	}
	if (ggFile{in}).f(ggTorchStrength) != 4 {
		t.Error("the input was changed")
	}
	// a file that isn't laid out as expected is refused
	bad := fakeGameplayGlobals()
	(ggFile{bad}).set(ggTorchFoV, 900)
	if _, err := patchGameplayGlobals(bad, torchChoice{Bright: 2}); err == nil {
		t.Error("a wild angle should be refused")
	}
	bad2 := fakeGameplayGlobals()
	binary.LittleEndian.PutUint64(bad2[0x10:], 1)
	if _, err := patchGameplayGlobals(bad2, torchChoice{Bright: 2}); err == nil {
		t.Error("a different template should be refused")
	}
	if (torchChoice{}).any() || (torchChoice{Bright: 1, Width: 1}).any() || !(torchChoice{Day: true}).any() || (torchChoice{Colour: "red"}).any() {
		t.Error("any()")
	}
	if (torchChoice{Bright: 9}).bright() != 3 || (torchChoice{Width: 0.1}).width() != 0.6 {
		t.Error("clamps")
	}
}
