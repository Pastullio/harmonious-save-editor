package main

import (
	"os"
	"path/filepath"
	"runtime"
	"testing"
)

func TestDocumentsDirXDG(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip()
	}
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_CONFIG_HOME", "")
	os.MkdirAll(filepath.Join(home, ".config"), 0o755)
	os.MkdirAll(filepath.Join(home, "Dokumente"), 0o755)
	os.WriteFile(filepath.Join(home, ".config", "user-dirs.dirs"), []byte("# x\nXDG_DESKTOP_DIR=\"$HOME/Schreibtisch\"\nXDG_DOCUMENTS_DIR=\"$HOME/Dokumente\"\n"), 0o644)
	if d := documentsDir(); d != filepath.Join(home, "Dokumente") {
		t.Fatalf("got %q", d)
	}
	appDir = filepath.Join(home, ".config", "HarmoniousSaveEditor")
	old := filepath.Join(appDir, "Harmonious Save Editor", "Exports")
	os.MkdirAll(old, 0o755)
	os.WriteFile(filepath.Join(old, "harmonious_live_link.py"), []byte("x"), 0o644)
	moveToDocuments()
	if !fileExists(filepath.Join(home, "Dokumente", "Harmonious Save Editor", "Exports", "harmonious_live_link.py")) || exportsDir() != filepath.Join(home, "Dokumente", "Harmonious Save Editor", "Exports") {
		t.Fatalf("not moved; exports %s", exportsDir())
	}

	// both folders, DryDock's files already in ~/Documents: it stays there
	home2 := t.TempDir()
	t.Setenv("HOME", home2)
	os.MkdirAll(filepath.Join(home2, ".config"), 0o755)
	os.MkdirAll(filepath.Join(home2, "Dokumente"), 0o755)
	os.MkdirAll(filepath.Join(home2, "Documents", "Harmonious Save Editor", "Dock Yard"), 0o755)
	os.WriteFile(filepath.Join(home2, ".config", "user-dirs.dirs"), []byte("XDG_DOCUMENTS_DIR=\"$HOME/Dokumente\"\n"), 0o644)
	if d := documentsDir(); d != filepath.Join(home2, "Documents") {
		t.Fatalf("existing files: got %q", d)
	}
}
