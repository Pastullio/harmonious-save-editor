package main

import (
	"os"
	"strings"
	"testing"
)

// A fighter's wings without a fin are named by an option with no node (FIGHT_WINGB = _WINGS_B, _ACC_NONE1; the
// scene only has _Acc_A1, the fin): nothing may be drawn for it. HSE_GAME = a folder with the game's ship archive.
func TestFighterNoFin(t *testing.T) {
	if os.Getenv("HSE_GAME") == "" {
		t.Skip("HSE_GAME not set")
	}
	walk := func(groups string) string {
		p := map[string]string{"_groups": groups}
		resolvePickGroups(p)
		out := &meshOut{}
		if err := buildMesh("models/common/spacecraft/fighters/fighter_proc.scene.mbin", p, "0x1", 0, out, identity(), 0); err != nil {
			t.Fatal(err)
		}
		return " " + strings.Join(out.chose, " ") + " "
	}
	if w := walk("FIGHT_COCKAB,FIGHT_ENGIC,FIGHT_WINGB"); strings.Contains(w, " _Acc_") || !strings.Contains(w, " _Wings_B ") {
		t.Errorf("no fin wanted: %s", w)
	}
	if w := walk("FIGHT_COCKAB,FIGHT_ENGIC,FIGHT_WINGB_FI"); !strings.Contains(w, " _Acc_A1 ") {
		t.Errorf("fin wanted: %s", w)
	}
	if w := walk("FIGHT_COCKAB,FIGHT_ENGIC,FIGHT_WINGB"); !strings.Contains(w, " _SubWings_None ") {
		t.Errorf("a real None node is still chosen: %s", w)
	}
}
