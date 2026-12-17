package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestQuietEntity(t *testing.T) {
	off, ch := quietEntity(fakeEntity("POI_Crystals"), "off")
	if n, a, _ := entitySoundsReach(off); !ch || !a || len(n) != 0 {
		t.Errorf("off: %v %v %v", ch, a, n)
	}
	near, ch := quietEntity(fakeEntity("POI_Crystals"), "near")
	if n, _, r := entitySoundsReach(near); !ch || len(n) != 1 || r != quietNearReach {
		t.Errorf("near: %v %v %d", ch, n, r)
	}
	if _, ch := quietEntity(near, "near"); ch {
		t.Error("near twice changed it again")
	}
	loop := fakeEntity("")
	copy(loop[0x150:], "Settlement_MediBay_Lp\x00")
	if out, ch := quietEntity(loop, "off"); !ch || strings.Contains(string(out), "MediBay") || len(out) != len(loop) {
		t.Error("loop name not emptied")
	}
}

// HSE_GAME = a folder (a copy: the mod is written beside it, in MODS) with an archive holding the corvette parts' files
func TestQuietModReal(t *testing.T) {
	if os.Getenv("HSE_GAME") == "" || os.Getenv("HSE_TEST_CORVETTE_SOUNDS") == "" {
		t.Skip("HSE_GAME and HSE_TEST_CORVETTE_SOUNDS not set")
	}
	m, dir, err := writeQuietMod(map[string]string{"^STA_22": "near", "B_WALL_TECH1": "off", "B_COK_A": "off"})
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(dir)
	t.Log(dir, m.Files)
	if len(m.Files) < 3 {
		t.Fatalf("files: %v", m.Files)
	}
	for _, f := range m.Files {
		b, err := os.ReadFile(filepath.Join(dir, filepath.FromSlash(f)))
		if err != nil {
			t.Fatal(err)
		}
		n, _, r := entitySoundsReach(b)
		if strings.Contains(f, "CRYSTAL") && (len(n) != 1 || r != quietNearReach) {
			t.Errorf("%s: %v %d", f, n, r)
		}
		if strings.Contains(f, "TECH1") && len(n) != 0 {
			t.Errorf("%s still has %v", f, n)
		}
	}
	if q, err := readQuietMod(dir); err != nil || q.Parts["STA_22"] != "near" || !sameStamp(q.Stamp, gameStamp()) {
		t.Errorf("manifest: %+v %v", q, err)
	}
	if _, _, err := writeQuietMod(nil); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(dir); !os.IsNotExist(err) {
		t.Error("the mod folder wasn't removed")
	}
	os.MkdirAll(dir, 0o755)
	if _, _, err := writeQuietMod(map[string]string{"STA_22": "off"}); err == nil {
		t.Error("a folder DryDock didn't make was replaced")
	}
}
