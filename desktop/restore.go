package main

// Backups of one save slot, for the page's Backups window (owner 2026-12-29: "Restore a backup inside DryDock").
// Every write through /api/write copies the pair it replaces to backups\<account folder>\<date-time>_<save>, so this
// only lists those folders and serves their files; putting one back is done by the page, which opens the backup and
// writes it through /api/write like any edit (so the current files are backed up first and both files of the slot
// get it).
//
//   GET /api/backups?dir=<account folder>&name=<saveN.hg>   the slot's backups, newest first, each with its meta bytes
//   GET /api/backups/file?dir=&folder=&name=                 one save file from one backup folder

import (
	"bytes"
	"encoding/base64"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

var (
	backupFolderRe = regexp.MustCompile(`^(\d{8}-\d{6})(?:-\d+)?_(save\d*)$`)
	saveNumRe      = regexp.MustCompile(`(?i)^(?:mf_)?save(\d*)\.hg$`)
)

// saveNum: save.hg is 1, saveN.hg is N; 0 for anything else
func saveNum(name string) int {
	m := saveNumRe.FindStringSubmatch(name)
	if m == nil {
		return 0
	}
	if m[1] == "" {
		return 1
	}
	n, _ := strconv.Atoi(m[1])
	return n
}

// slotPair: the slot a save file belongs to (save.hg and save2.hg are slot 1, save3/save4 slot 2…)
func slotPair(n int) int { return (n + 1) / 2 }

type backupEntry struct {
	Folder   string `json:"folder"`
	Name     string `json:"name"`     // the data file in it
	Replaced int64  `json:"replaced"` // when DryDock replaced it (the folder's stamp), ms
	Saved    int64  `json:"saved"`    // when that version was written (the file's own time, kept by copyFile), ms
	Size     int64  `json:"size"`
	Meta     string `json:"meta,omitempty"` // base64 of the mf_ file, for the page to read the save's name and play time
}

func accountBackups(dir string) (string, error) {
	d, err := cleanDir(dir)
	if err != nil {
		return "", err
	}
	return filepath.Join(backups, filepath.Base(d)), nil
}

func listSlotBackups(root string, slot int) []backupEntry {
	out := []backupEntry{}
	entries, err := os.ReadDir(root)
	if err != nil {
		return out
	}
	for _, e := range entries {
		m := backupFolderRe.FindStringSubmatch(e.Name())
		if !e.IsDir() || m == nil {
			continue
		}
		name := m[2] + ".hg"
		if slotPair(saveNum(name)) != slot {
			continue
		}
		folder := filepath.Join(root, e.Name())
		data := findCase(folder, name)
		if data == "" {
			continue
		}
		st, err := os.Stat(filepath.Join(folder, data))
		if err != nil {
			continue
		}
		be := backupEntry{Folder: e.Name(), Name: data, Saved: st.ModTime().UnixMilli(), Size: st.Size()}
		if t, err := time.ParseInLocation("20060102-150405", m[1], time.Local); err == nil {
			be.Replaced = t.UnixMilli()
		}
		if mf := findCase(folder, "mf_"+name); mf != "" {
			if b, err := os.ReadFile(filepath.Join(folder, mf)); err == nil && len(b) <= 4096 {
				be.Meta = base64.StdEncoding.EncodeToString(b)
			}
		}
		out = append(out, be)
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].Saved != out[j].Saved {
			return out[i].Saved > out[j].Saved
		}
		return out[i].Folder > out[j].Folder
	})
	return dropTwinCopies(root, out)
}

// dropTwinCopies: one Save to game writes both files of the slot, so it leaves two backup folders a moment apart; when
// they hold the same save (both files written by an earlier Save to game) only the newer is listed.
func dropTwinCopies(root string, in []backupEntry) []backupEntry {
	out := []backupEntry{}
	for _, b := range in {
		dup := false
		for _, k := range out {
			if k.Size == b.Size && k.Name != b.Name && abs64(k.Replaced-b.Replaced) <= 10000 && sameFile(filepath.Join(root, k.Folder, k.Name), filepath.Join(root, b.Folder, b.Name)) {
				dup = true
				break
			}
		}
		if !dup {
			out = append(out, b)
		}
	}
	return out
}

func abs64(v int64) int64 {
	if v < 0 {
		return -v
	}
	return v
}

func sameFile(a, b string) bool {
	x, err1 := os.ReadFile(a)
	y, err2 := os.ReadFile(b)
	return err1 == nil && err2 == nil && bytes.Equal(x, y)
}

// findCase: the file in folder whose name matches name ignoring case, or ""
func findCase(folder, name string) string {
	entries, err := os.ReadDir(folder)
	if err != nil {
		return ""
	}
	for _, e := range entries {
		if strings.EqualFold(e.Name(), name) {
			return e.Name()
		}
	}
	return ""
}

func handleBackups(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	root, err := accountBackups(q.Get("dir"))
	n := saveNum(q.Get("name"))
	if err != nil || n == 0 {
		http.Error(w, "give the account folder and a save file", http.StatusBadRequest)
		return
	}
	writeJSON(w, map[string]any{"backups": listSlotBackups(root, slotPair(n)), "folder": root})
}

func handleBackupFile(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	root, err := accountBackups(q.Get("dir"))
	folder, name := q.Get("folder"), q.Get("name")
	if err != nil || !backupFolderRe.MatchString(folder) || !anySave.MatchString(name) || filepath.Base(name) != name {
		http.Error(w, "only save files in a backup folder can be read", http.StatusBadRequest)
		return
	}
	b, err := os.ReadFile(filepath.Join(root, folder, name))
	if err != nil {
		http.Error(w, err.Error(), http.StatusNotFound)
		return
	}
	w.Header().Set("Content-Type", "application/octet-stream")
	w.Write(b)
}
