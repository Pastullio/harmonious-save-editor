package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// HSE_TEST_BPY=<python with bpy 4.5> go test -run TestAddonInstall: installs the add-on through /api/live/install into
// a stand-in Blender (bpy as a module) with its own home folder, and checks it lands in the user's add-ons, switched on
// and saved in the preferences.
func TestAddonInstall(t *testing.T) {
	py := os.Getenv("HSE_TEST_BPY")
	if py == "" {
		t.Skip("HSE_TEST_BPY not set")
	}
	home := t.TempDir()
	fake := filepath.Join(home, "blender")
	os.WriteFile(fake, []byte("#!/bin/sh\nscript=\"\"; while [ $# -gt 0 ]; do case \"$1\" in --python) script=\"$2\"; shift 2;; --) shift; break;; *) shift;; esac; done\nexec "+py+" -u \"$script\" -- \"$@\"\n"), 0o755)
	t.Setenv("HOME", home)
	t.Setenv("XDG_CONFIG_HOME", filepath.Join(home, ".config"))
	t.Setenv("HSE_BLENDER", fake)
	rec := httptest.NewRecorder()
	handleAddonInstall(rec, httptest.NewRequest(http.MethodPost, "/api/live/install?force=1", nil))
	var a map[string]any
	json.Unmarshal(rec.Body.Bytes(), &a)
	if a["ok"] != true {
		t.Fatalf("not installed: %v", a)
	}
	where, _ := a["where"].(string)
	if !strings.HasPrefix(where, home) || filepath.Base(where) != "harmonious_live_link.py" {
		t.Fatalf("installed outside the user's Blender: %s", where)
	}
	if b, _ := os.ReadFile(where); string(b) != string(liveAddon) {
		t.Fatal("installed file isn't the add-on")
	}
	prefs, _ := filepath.Glob(filepath.Join(home, ".config", "blender", "*", "config", "userpref.blend"))
	if len(prefs) == 0 {
		t.Fatal("preferences weren't saved")
	}
	// a fresh Blender with the same preferences has it switched on (bpy as a module reads them only when asked; Blender does at start)
	out, err := exec.Command(py, "-c", "import bpy; bpy.ops.wm.read_userpref(); print('ON' if 'harmonious_live_link' in bpy.context.preferences.addons else 'OFF')").CombinedOutput()
	if err != nil || !strings.Contains(string(out), "ON") {
		t.Fatalf("not switched on in the saved preferences: %s", out)
	}
	t.Logf("installed at %s, prefs %s", where, prefs[0])
}
