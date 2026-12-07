package main

import (
	"context"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"time"
)

// POST /api/live/install: put the LiveLink add-on into the person's own Blender and switch it on, with no file to find
// (owner 2026-12-06: a player couldn't find the add-on file; Windows had put Documents in OneDrive). Blender runs in
// the background with the user's own preferences (never --factory-startup, which would save factory settings over
// theirs), installs the file as Edit › Preferences › Install from Disk does, enables it and saves the preferences.
// A Blender that is open keeps its own copy of the preferences and writes it back when it closes, so the page asks
// for it to be closed first (?force=1 installs anyway).
const addonInstallScript = `import sys, bpy
src = sys.argv[sys.argv.index("--") + 1]
bpy.ops.preferences.addon_install(overwrite=True, filepath=src)
bpy.ops.preferences.addon_enable(module="harmonious_live_link")
bpy.ops.wm.save_userpref()
import harmonious_live_link as m
print("HSE-INSTALLED", m.__file__, flush=True)
`

var addonInstalledRe = regexp.MustCompile(`HSE-INSTALLED (.+)`)

func handleAddonInstall(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "POST only", http.StatusMethodNotAllowed)
		return
	}
	blender, _ := resolveTools()
	if blender == "" || !fileExists(blender) {
		writeJSON(w, map[string]any{"ok": false, "noBlender": true})
		return
	}
	if r.URL.Query().Get("force") != "1" && blenderRunning() {
		writeJSON(w, map[string]any{"ok": false, "running": true, "blender": blender})
		return
	}
	dir, err := os.MkdirTemp("", "hse-addon")
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}
	defer os.RemoveAll(dir)
	// the add-on in a folder of its own: Python looks beside the script first and would load it from there
	os.MkdirAll(filepath.Join(dir, "src"), 0o755)
	py, script := filepath.Join(dir, "src", "harmonious_live_link.py"), filepath.Join(dir, "install.py")
	if os.WriteFile(py, liveAddon, 0o644) != nil || os.WriteFile(script, []byte(addonInstallScript), 0o644) != nil {
		http.Error(w, "couldn't write the add-on", http.StatusInternalServerError)
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	cmd := exec.CommandContext(ctx, blender, "-b", "--python", script, "--", py)
	hideWindow(cmd)
	out, _ := cmd.CombinedOutput()
	m := addonInstalledRe.FindSubmatch(out)
	if m == nil {
		tail := strings.TrimSpace(string(out))
		if len(tail) > 800 {
			tail = tail[len(tail)-800:]
		}
		writeJSON(w, map[string]any{"ok": false, "blender": blender, "error": "Blender couldn't install it", "log": tail})
		return
	}
	writeJSON(w, map[string]any{"ok": true, "blender": blender, "where": strings.TrimSpace(string(m[1])), "version": addonVersion})
}

// blenderRunning: is a Blender open on this computer?
func blenderRunning() bool {
	switch runtime.GOOS {
	case "windows":
		cmd := exec.Command("tasklist", "/FI", "IMAGENAME eq blender.exe", "/NH")
		hideWindow(cmd)
		out, err := cmd.Output()
		return err == nil && strings.Contains(strings.ToLower(string(out)), "blender.exe")
	case "darwin":
		return exec.Command("pgrep", "-f", "Blender.app/Contents/MacOS").Run() == nil
	default:
		return exec.Command("pgrep", "-x", "blender").Run() == nil
	}
}
