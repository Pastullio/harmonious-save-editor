package main

import (
	"encoding/binary"
	"os"
	"strings"
	"testing"
)

// a made-up entity: two components, the second the audio component naming a sound
func fakeEntity(name string) []byte {
	b := make([]byte, 0x200)
	binary.LittleEndian.PutUint64(b[0x30:], 0x28) // list at 0x58
	binary.LittleEndian.PutUint32(b[0x38:], 2)
	binary.LittleEndian.PutUint64(b[0x58:], 0x60)
	binary.LittleEndian.PutUint32(b[0x60:], 0x12345678)
	binary.LittleEndian.PutUint64(b[0x78:], 0x40) // data at 0xB8
	binary.LittleEndian.PutUint32(b[0x80:], audioComponentHash)
	copy(b[0xB8+0x3C:], name)
	binary.LittleEndian.PutUint32(b[0xB8+0x30:], 10000)
	return b
}

func TestEntitySounds(t *testing.T) {
	if n, a, r := entitySoundsReach(fakeEntity("POI_Crystals")); !a || len(n) != 1 || n[0] != "POI_Crystals" || r != 10000 {
		t.Errorf("named: %v %v %d", n, a, r)
	}
	if n, a := entitySounds(fakeEntity("")); !a || len(n) != 0 {
		t.Errorf("unnamed: %v %v", n, a)
	}
	plain := fakeEntity("")
	binary.LittleEndian.PutUint32(plain[0x80:], 1)
	copy(plain[0x150:], "Settlement_MediBay_Lp\x00")
	if n, a := entitySounds(plain); a || len(n) != 1 || n[0] != "Settlement_MediBay_Lp" {
		t.Errorf("loop: %v %v", n, a)
	}
	if n, a := entitySounds(make([]byte, 0x40)); a || len(n) != 0 {
		t.Errorf("empty: %v %v", n, a)
	}
}

func TestCorvettePropScenes(t *testing.T) {
	files := []string{biggsParts + "wall_ew_a_tech1.scene.mbin", biggsParts + "wall_ns_c_tech1.scene.mbin", biggsParts + "wall_ew_a_tech0.scene.mbin",
		biggsParts + "airlock_nesw_b.scene.mbin", biggsParts + "landinggear_leg_c.scene.mbin"}
	for id, want := range map[string]int{"B_WALL_TECH1": 2, "^B_WALL_TECH0": 1, "B_ALK_Z_B": 1, "B_ALK_B": 1, "B_LND_C": 1, "B_WALL_CANT0": 0, "B_COK_A": 0} {
		if got := len(corvettePropScenes(id, files)); got != want {
			t.Errorf("%s: %d scenes, want %d", id, got, want)
		}
	}
}

// HSE_GAME = a folder with an archive holding the corvette parts' files (the owner's developer zip, packed)
func TestCorvetteSoundsReal(t *testing.T) {
	if os.Getenv("HSE_GAME") == "" || os.Getenv("HSE_TEST_CORVETTE_SOUNDS") == "" {
		t.Skip("HSE_GAME and HSE_TEST_CORVETTE_SOUNDS not set")
	}
	got := corvettePartSounds([]string{"^STA_22", "^B_WALL_TECH1", "^B_ALK_C", "^B_LND_A", "^B_SCISSORLIFT", "^SERVERSTACK", "^B_COK_A", "^B_WALL_CARG0"})
	for id, ps := range got {
		t.Logf("%s %s %v some=%v", id, ps.Kind, ps.Sounds, ps.Some)
	}
	if ps := got["STA_22"]; ps == nil || ps.Kind != "always" || ps.Reach != 10000 || !strings.Contains(strings.Join(ps.Sounds, ","), "POI_Crystals") {
		t.Errorf("STA_22: %+v", ps)
	}
	if ps := got["B_WALL_TECH1"]; ps == nil || ps.Kind != "always" || !ps.Some || ps.Reach != 90 {
		t.Errorf("tech wall: %+v", ps)
	}
	if ps := got["B_ALK_C"]; ps == nil || ps.Kind != "used" {
		t.Errorf("airlock: %+v", ps)
	}
	if got["B_COK_A"] != nil {
		t.Errorf("cockpit: %+v", got["B_COK_A"])
	}
}
