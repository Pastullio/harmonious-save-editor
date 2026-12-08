package main

// Finding ships and multi-tools that other editors saved on this PC (owner 2026-12-08: his Goatfungus exports were in
// OneDrive\Desktop\Images WIP Art\Artworks\NMS\exported). Goatfungus writes a ship as .sh0 and a multi-tool as .wp0.
// Only run when the person agrees (the page asks first); it looks at file names, reads nothing and changes nothing.
// GET /api/ships/find lists the folders holding them; GET /api/ships/find?path= gives one found .wp0 or .sh0 file.

import (
	"context"
	"io"
	"io/fs"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

type foundFolder struct {
	Dir    string   `json:"dir"`
	Ships  int      `json:"ships"`
	Tools  int      `json:"tools"`
	Linked bool     `json:"linked"`
	Tool   []string `json:"toolFiles,omitempty"` // the .wp0 files, full paths (at most 60 per folder)
	Newest int64    `json:"newest"`
}

var foundExts = map[string]string{".sh0": "ship", ".wp0": "tool"}

// exportSearchRoots: where people keep their own files, then the folder of the Goatfungus editor if DryDock knows it,
// then other drives (shallow).
func exportSearchRoots() []struct {
	dir   string
	depth int
} {
	type root = struct {
		dir   string
		depth int
	}
	var out []root
	home, _ := os.UserHomeDir()
	if home != "" {
		for _, d := range []string{"Desktop", "Documents", "Downloads", "Pictures", "OneDrive", "Dropbox", "Google Drive"} {
			out = append(out, root{filepath.Join(home, d), 7})
		}
		out = append(out, root{home, 3})
	}
	if docs := documentsDir(); docs != "" {
		out = append(out, root{docs, 7})
	}
	renderMu.Lock()
	jar := settings.ItemDB
	renderMu.Unlock()
	if jar != "" {
		out = append(out, root{filepath.Dir(jar), 4})
	}
	for _, d := range []string{`C:\Games`, `D:\`, `E:\`, `F:\`} {
		if fileExists(d) {
			out = append(out, root{d, 3})
		}
	}
	return out
}

func findExports(ctx context.Context) []foundFolder {
	byDir := map[string]*foundFolder{}
	seen := map[string]bool{}
	for _, rt := range exportSearchRoots() {
		if ctx.Err() != nil {
			break
		}
		if !fileExists(rt.dir) {
			continue
		}
		base := strings.Count(filepath.Clean(rt.dir), string(filepath.Separator))
		_ = filepath.WalkDir(rt.dir, func(p string, d fs.DirEntry, err error) error {
			if ctx.Err() != nil {
				return filepath.SkipAll
			}
			if err != nil {
				if d != nil && d.IsDir() {
					return filepath.SkipDir
				}
				return nil
			}
			if d.IsDir() {
				key := strings.ToLower(filepath.Clean(p))
				if p != rt.dir && (seen[key] || skipDirs[strings.ToLower(d.Name())] || strings.HasPrefix(d.Name(), ".") ||
					strings.Count(p, string(filepath.Separator))-base >= rt.depth) {
					return filepath.SkipDir
				}
				if p == rt.dir && seen[key] && rt.depth <= 3 {
					return filepath.SkipDir
				}
				seen[key] = true
				return nil
			}
			kind := foundExts[strings.ToLower(filepath.Ext(p))]
			if kind == "" {
				return nil
			}
			info, err := d.Info()
			if err != nil || info.Size() > 16<<20 {
				return nil
			}
			dir := filepath.Dir(p)
			f := byDir[strings.ToLower(dir)]
			if f == nil {
				f = &foundFolder{Dir: dir}
				byDir[strings.ToLower(dir)] = f
			}
			if kind == "ship" {
				f.Ships++
			} else {
				f.Tools++
				if len(f.Tool) < 60 {
					f.Tool = append(f.Tool, p)
				}
			}
			if t := info.ModTime().UnixMilli(); t > f.Newest {
				f.Newest = t
			}
			return nil
		})
	}
	linked := map[string]bool{}
	for _, l := range shipFolders() {
		linked[strings.ToLower(filepath.Clean(l))] = true
	}
	out := make([]foundFolder, 0, len(byDir))
	for _, f := range byDir {
		f.Linked = linked[strings.ToLower(filepath.Clean(f.Dir))]
		sort.Strings(f.Tool)
		out = append(out, *f)
	}
	sort.Slice(out, func(i, j int) bool {
		a, b := out[i].Ships+out[i].Tools, out[j].Ships+out[j].Tools
		if a != b {
			return a > b
		}
		return out[i].Dir < out[j].Dir
	})
	return out
}

func handleShipFind(w http.ResponseWriter, r *http.Request) {
	if p := r.URL.Query().Get("path"); p != "" {
		kind := foundExts[strings.ToLower(filepath.Ext(p))]
		if kind == "" || !filepath.IsAbs(p) {
			http.Error(w, "only .sh0 and .wp0 files", http.StatusBadRequest)
			return
		}
		f, err := os.Open(p)
		if err != nil {
			http.Error(w, err.Error(), http.StatusNotFound)
			return
		}
		defer f.Close()
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.Copy(w, io.LimitReader(f, 16<<20))
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 20*time.Second)
	defer cancel()
	start := time.Now()
	folders := findExports(ctx)
	writeJSON(w, map[string]any{"folders": folders, "ms": time.Since(start).Milliseconds(), "cut": ctx.Err() != nil})
}
