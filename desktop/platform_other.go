//go:build !windows

package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
)

func defaultRoots() []string {
	home, _ := os.UserHomeDir()
	if runtime.GOOS == "darwin" {
		// Steam's copy of the game keeps saves in the user's Library; a copy from the Mac App Store is sandboxed, so
		// its Library sits inside its own container
		roots := []string{filepath.Join(home, "Library", "Application Support", "HelloGames", "NMS")}
		boxed, _ := filepath.Glob(filepath.Join(home, "Library", "Containers", "*", "Data", "Library", "Application Support", "HelloGames", "NMS"))
		return append(roots, boxed...)
	}
	return linuxSaveRoots(home)
}

// linuxSaveRoots (owner 2026-12-06, a Linux player asked): the game is Windows-only and runs under Proton or Wine,
// so its saves sit in the Windows profile of a prefix. Steam keeps a prefix per game in the library the game is
// installed in (compatdata/275850), whichever Steam it is (native, Flatpak, Snap, Steam Deck); GOG copies run
// through Heroic, Lutris or Bottles each keep their own. Folders that exist come first; with none, Steam's usual
// place is still listed so the no-saves message names it.
func linuxSaveRoots(home string) []string {
	var found []string
	seen := map[string]bool{}
	add := func(p string) {
		if st, err := os.Stat(p); err != nil || !st.IsDir() {
			return
		}
		key := p
		if r, err := filepath.EvalSymlinks(p); err == nil {
			key = r
		}
		if !seen[key] {
			seen[key] = true
			found = append(found, p)
		}
	}
	profile := func(prefix string) {
		for _, user := range []string{"steamuser", "*"} {
			for _, roam := range []string{filepath.Join("AppData", "Roaming"), "Application Data"} {
				ms, _ := filepath.Glob(filepath.Join(prefix, "drive_c", "users", user, roam, "HelloGames", "NMS"))
				for _, m := range ms {
					add(m)
				}
			}
		}
	}
	for _, lib := range steamLibraries() {
		profile(filepath.Join(lib, "steamapps", "compatdata", "275850", "pfx"))
	}
	for _, pat := range []string{
		filepath.Join(home, "Games", "Heroic", "Prefixes", "*"), filepath.Join(home, "Games", "Heroic", "Prefixes", "*", "*"),
		filepath.Join(home, "Games", "*"), filepath.Join(home, ".wine"),
		filepath.Join(home, ".local", "share", "bottles", "bottles", "*"),
		filepath.Join(home, ".var", "app", "com.usebottles.bottles", "data", "bottles", "bottles", "*"),
		filepath.Join(home, ".var", "app", "com.heroicgameslauncher.hgl", "config", "heroic", "Prefixes", "*"),
	} {
		ms, _ := filepath.Glob(pat)
		for _, m := range ms {
			profile(m)
		}
	}
	if len(found) == 0 {
		found = []string{filepath.Join(home, ".local", "share", "Steam", "steamapps", "compatdata", "275850", "pfx",
			"drive_c", "users", "steamuser", "AppData", "Roaming", "HelloGames", "NMS")}
	}
	return found
}

func appDataDir() string {
	base, err := os.UserConfigDir()
	if err != nil {
		base = os.TempDir()
	}
	return filepath.Join(base, "HarmoniousSaveEditor")
}

// macApps finds an app's program in the usual Applications folders.
func macApps(names ...string) []string {
	home, _ := os.UserHomeDir()
	var out []string
	for _, n := range names {
		for _, dir := range []string{"/Applications", filepath.Join(home, "Applications")} {
			out = append(out, filepath.Join(dir, n+".app", "Contents", "MacOS", n))
		}
	}
	return out
}

func macBrowsers() []string {
	return macApps("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium")
}

func openWindow(url, profile string) error {
	exes := []string{"microsoft-edge", "microsoft-edge-stable", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser", "brave", "vivaldi", "vivaldi-stable"}
	if runtime.GOOS == "darwin" {
		// a Chrome-family browser gives the editor a window of its own; without one the default browser opens it
		exes = macBrowsers()
	}
	for _, exe := range exes {
		if p, err := exec.LookPath(exe); err == nil {
			if exec.Command(p, "--app="+url, "--user-data-dir="+profile, "--window-size=1440,920", "--no-first-run").Start() == nil {
				return nil
			}
		}
	}
	if runtime.GOOS == "darwin" {
		return exec.Command("open", url).Start()
	}
	return exec.Command("xdg-open", url).Start()
}

func hideWindow(cmd *exec.Cmd) {}

func blenderConfigDirs() []string {
	home, _ := os.UserHomeDir()
	if runtime.GOOS == "darwin" {
		return []string{filepath.Join(home, "Library", "Application Support", "Blender")}
	}
	return []string{filepath.Join(home, ".config", "blender"), filepath.Join(home, ".var", "app", "org.blender.Blender", "config", "blender")}
}

func findBlender() string {
	if p := os.Getenv("HSE_BLENDER"); p != "" {
		return p
	}
	cands := []string{"blender", "/snap/bin/blender"}
	if runtime.GOOS == "darwin" {
		cands = append(macApps("Blender"), "blender")
		home, _ := os.UserHomeDir()
		for _, dir := range []string{"/Applications", filepath.Join(home, "Applications")} { // "Blender 4.5.app" and the like, newest name first
			more, _ := filepath.Glob(filepath.Join(dir, "Blender*.app", "Contents", "MacOS", "Blender"))
			for i := len(more) - 1; i >= 0; i-- {
				cands = append(cands, more[i])
			}
		}
		for _, lib := range steamLibraries() {
			cands = append(cands, filepath.Join(lib, "steamapps", "common", "Blender", "Blender.app", "Contents", "MacOS", "Blender"))
		}
	}
	if runtime.GOOS == "linux" {
		// the official download unpacked somewhere (newest name last in a glob, so walk it backwards), Steam's copy,
		// then Flatpak's launchers (sandboxed: last, as its /tmp is its own)
		home, _ := os.UserHomeDir()
		for _, pat := range []string{"/opt/blender*/blender", filepath.Join(home, "blender*", "blender"), filepath.Join(home, "Applications", "blender*", "blender"),
			filepath.Join(home, "Downloads", "blender*", "blender"), filepath.Join(home, ".local", "share", "blender*", "blender")} {
			more, _ := filepath.Glob(pat)
			for i := len(more) - 1; i >= 0; i-- {
				cands = append(cands, more[i])
			}
		}
		for _, lib := range steamLibraries() {
			cands = append(cands, filepath.Join(lib, "steamapps", "common", "Blender", "blender"))
		}
		cands = append(cands, filepath.Join(home, ".local", "share", "flatpak", "exports", "bin", "org.blender.Blender"), "/var/lib/flatpak/exports/bin/org.blender.Blender")
	}
	for _, c := range cands {
		if p, err := exec.LookPath(c); err == nil {
			return p
		}
	}
	return ""
}

func steamRoots() []string {
	if p := os.Getenv("HSE_STEAM"); p != "" {
		return []string{p}
	}
	home, _ := os.UserHomeDir()
	if runtime.GOOS == "darwin" {
		return []string{filepath.Join(home, "Library", "Application Support", "Steam")}
	}
	// native Steam (~/.steam/steam is usually a link to ~/.local/share/Steam), Flatpak's and Snap's
	var out []string
	seen := map[string]bool{}
	for _, p := range []string{filepath.Join(home, ".local", "share", "Steam"), filepath.Join(home, ".steam", "steam"), filepath.Join(home, ".steam", "root"),
		filepath.Join(home, ".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam"), filepath.Join(home, ".var", "app", "com.valvesoftware.Steam", "data", "Steam"),
		filepath.Join(home, "snap", "steam", "common", ".local", "share", "Steam")} {
		key := p
		if r, err := filepath.EvalSymlinks(p); err == nil {
			key = r
		}
		if !seen[key] {
			seen[key] = true
			out = append(out, p)
		}
	}
	return out
}

func gameRunning() bool {
	if runtime.GOOS == "darwin" {
		return exec.Command("pgrep", "-f", "No Man's Sky.app/Contents/MacOS").Run() == nil
	}
	return exec.Command("pgrep", "-f", "NMS.exe").Run() == nil
}

// extraGameFolders: places beside the Steam libraries where the game may be. On a Mac the App Store's copy (and a
// copy dragged out of Steam's folder) is an app in an Applications folder.
func extraGameFolders() []string {
	home, _ := os.UserHomeDir()
	if runtime.GOOS != "darwin" { // GOG's copy through Heroic, Lutris or by hand
		out := []string{filepath.Join(home, "Games", "Heroic", "No Man's Sky"), filepath.Join(home, "GOG Games", "No Man's Sky")}
		more, _ := filepath.Glob(filepath.Join(home, "Games", "*[Nn]o*[Mm]an*"))
		return append(out, more...)
	}
	return []string{"/Applications/No Man's Sky.app", filepath.Join(home, "Applications", "No Man's Sky.app"), "/Applications", filepath.Join(home, "Applications")}
}

func reveal(path string) error {
	_ = os.MkdirAll(path, 0o755)
	if runtime.GOOS == "darwin" {
		return exec.Command("open", path).Start()
	}
	return exec.Command("xdg-open", path).Start()
}

func fatal(msg string) { fmt.Fprintln(os.Stderr, msg); os.Exit(1) }

func revealFile(path string) error {
	if runtime.GOOS == "darwin" {
		return exec.Command("open", "-R", path).Start() // shows the file selected in Finder
	}
	return reveal(filepath.Dir(path))
}

// macChoose shows Finder's own chooser through AppleScript and returns the POSIX path, or "" when cancelled.
func macChoose(what, title, startDir string, types []string) (string, error) {
	q := func(s string) string { return `"` + strings.NewReplacer(`\`, `\\`, `"`, `\"`).Replace(s) + `"` }
	script := "choose " + what + " with prompt " + q(title)
	if len(types) > 0 {
		for i := range types {
			types[i] = q(types[i])
		}
		script += " of type {" + strings.Join(types, ", ") + "}"
	}
	if st, err := os.Stat(startDir); err == nil && st.IsDir() {
		script += " default location (POSIX file " + q(startDir) + ")"
	}
	out, err := exec.Command("osascript", "-e", "POSIX path of ("+script+")").CombinedOutput()
	if err != nil {
		if strings.Contains(string(out), "-128") || strings.Contains(strings.ToLower(string(out)), "cancel") {
			return "", nil
		}
		return "", fmt.Errorf("the chooser couldn't be opened: %s", strings.TrimSpace(string(out)))
	}
	return strings.TrimRight(strings.TrimSpace(string(out)), "/"), nil
}

var pickExtRe = regexp.MustCompile(`\*\.([A-Za-z0-9]+)`)

// pickFile: tests set HSE_PICK_FILE to the answer; elsewhere it needs the Windows app
func pickFile(title, filter, startDir string) (string, error) {
	if f, ok := os.LookupEnv("HSE_PICK_FILE"); ok {
		return f, nil
	}
	if runtime.GOOS == "darwin" {
		var types []string // the Windows filter "Blender files (*.blend)|*.blend" names the extensions
		if i := strings.LastIndex(filter, "|"); i >= 0 {
			for _, m := range pickExtRe.FindAllStringSubmatch(filter[i+1:], -1) {
				types = append(types, m[1])
			}
		}
		return macChoose("file", title, startDir, types)
	}
	return linuxChoose(false, title, filter, startDir)
}

func pickFolder(title string) (string, error) {
	if runtime.GOOS == "darwin" {
		return macChoose("folder", title, "", nil)
	}
	return linuxChoose(true, title, "", "")
}

// linuxChoose shows the desktop's own chooser: zenity (GNOME and most others) or kdialog (KDE). Cancelling gives "".
func linuxChoose(folder bool, title, filter, startDir string) (string, error) {
	var exts []string
	if i := strings.LastIndex(filter, "|"); i >= 0 {
		for _, m := range pickExtRe.FindAllStringSubmatch(filter[i+1:], -1) {
			exts = append(exts, "*."+m[1])
		}
	}
	label := "Files"
	if i := strings.Index(filter, "|"); i > 0 {
		label = strings.TrimSpace(strings.SplitN(filter[:i], "(", 2)[0])
	}
	start := startDir
	if st, err := os.Stat(start); err != nil || !st.IsDir() {
		start, _ = os.UserHomeDir()
	}
	var cmd *exec.Cmd
	kde := strings.Contains(strings.ToUpper(os.Getenv("XDG_CURRENT_DESKTOP")), "KDE")
	zen, zerr := exec.LookPath("zenity")
	kd, kerr := exec.LookPath("kdialog")
	switch {
	case kerr == nil && (kde || zerr != nil):
		if folder {
			cmd = exec.Command(kd, "--title", title, "--getexistingdirectory", start)
		} else {
			f := ""
			if len(exts) > 0 {
				f = strings.Join(exts, " ") + "|" + label
			}
			cmd = exec.Command(kd, "--title", title, "--getopenfilename", start, f)
		}
	case zerr == nil:
		args := []string{"--file-selection", "--title=" + title, "--filename=" + start + "/"}
		if folder {
			args = append(args, "--directory")
		} else if len(exts) > 0 {
			args = append(args, "--file-filter="+label+" | "+strings.Join(exts, " "), "--file-filter=All files | *")
		}
		cmd = exec.Command(zen, args...)
	default:
		return "", fmt.Errorf("no file chooser was found (install zenity or kdialog), so type the path instead")
	}
	out, err := cmd.Output()
	if err != nil {
		if ee, ok := err.(*exec.ExitError); ok && ee.ExitCode() == 1 { // both say 1 for Cancel
			return "", nil
		}
		return "", fmt.Errorf("the chooser couldn't be opened: %v", err)
	}
	return strings.TrimRight(strings.TrimSpace(string(out)), "/"), nil
}

// the editor's own window is Windows only for now; elsewhere the browser window is used
func nativeWindow(url string) bool { return false }
func focusNativeWindow() bool      { return false }
func allowFocusSteal()             {}

// openBrowser opens a web page in the default browser (HSE_OPEN_LOG: tests write the address there instead)
func openBrowser(url string) error {
	if f := os.Getenv("HSE_OPEN_LOG"); f != "" {
		return os.WriteFile(f, []byte(url), 0o644)
	}
	if runtime.GOOS == "darwin" {
		return exec.Command("open", url).Start()
	}
	return exec.Command("xdg-open", url).Start()
}
