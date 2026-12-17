package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestCorvetteSampleWants(t *testing.T) {
	want := corvetteSampleWants(map[string]bool{"models/space/corvette/parts": true})
	for n, ok := range map[string]bool{
		"MODELS/SPACE/CORVETTE/PARTS/ENGINE_A.SCENE.MBIN":           true,
		"models/space/corvette/parts/entities/engine_a.entity.mbin": true,
		"models/space/corvette/parts/engine_a.geometry.mbin.pc":     false,
		"models/space/other/x.scene.mbin":                           false,
		objectsTableFile:                                            true,
		"metadata/audio/audiotable.mbin":                            true,
	} {
		if want(n) != ok {
			t.Errorf("%s: got %v", n, !ok)
		}
	}
}

// HSE_GAME = a folder with the game's ship archive: a starship scene stands in for a corvette part, so the sound
// check follows its scene to the entity files it names.
func TestSoundCheck(t *testing.T) {
	if os.Getenv("HSE_GAME") == "" {
		t.Skip("HSE_GAME not set")
	}
	f := filepath.Join(t.TempDir(), "parts.json")
	os.WriteFile(f, []byte(`{"B_TEST_A":"models/common/spacecraft/fighters/fighter_proc.scene.mbin"}`), 0o644)
	t.Setenv("HSE_TEST_PARTSCENES", f)
	partTable.scenes = nil
	dirs, scenes := corvetteSceneDirs()
	if len(scenes) != 1 || !dirs["models/common/spacecraft/fighters"] {
		t.Fatalf("scenes %v dirs %v", scenes, dirs)
	}
	walked := map[string]bool{}
	out := strings.Join(soundCheck(scenes, walked), "\n")
	if !walked["models/common/spacecraft/fighters/fighter_proc.scene.mbin"] || len(walked) < 3 {
		t.Errorf("walked %v", walked)
	}
	if !corvetteSampleWants(map[string]bool{}, walked)("models/common/spacecraft/fighters/fighter_proc.scene.mbin") {
		t.Error("a walked file isn't taken")
	}
	t.Log(out)
	if !strings.Contains(out, "B_TEST_A") || !strings.Contains(out, ".entity.mbin") {
		t.Errorf("no entity files listed:\n%s", out)
	}
}

// Parts on the save's corvettes that aren't corvette parts (station and base parts) are taken too, and only those.
func TestCorvetteSceneDirsUsed(t *testing.T) {
	f := filepath.Join(t.TempDir(), "parts.json")
	os.WriteFile(f, []byte(`{"B_TEST_A":"models/a/a.scene.mbin","S_ANTENNA1":"models/s/ant.scene.mbin","SERVERSTACK":"models/x/srv.scene.mbin"}`), 0o644)
	t.Setenv("HSE_TEST_PARTSCENES", f)
	partTable.scenes = nil
	defer func() { partTable.scenes = nil }()
	dirs, scenes := corvetteSceneDirs("^S_ANTENNA1")
	if len(scenes) != 2 || scenes["S_ANTENNA1"] == "" || !dirs["models/s"] || dirs["models/x"] {
		t.Fatalf("scenes %v dirs %v", scenes, dirs)
	}
}
