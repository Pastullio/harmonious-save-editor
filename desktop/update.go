package main

// Updates: the page asks /api/update whether a newer build is published, and /api/update/install
// downloads it, checks its size and SHA-256 against version.json, swaps it in for the running exe
// (Windows lets a running exe be renamed, not overwritten) and starts it. The old exe is left as
// "<name>.old" and removed on the next start.

import (
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"time"
)

// set at build time: -ldflags "-X main.appVersion=2026.10.30.1215"
var appVersion = "dev"

// where the published version.json lives; HSE_UPDATE_URL overrides it (tests, or another host)
const defaultUpdateURL = "https://raw.githubusercontent.com/Pastullio/harmonious-save-editor/main/dist/version.json"

type releaseInfo struct {
	Version string `json:"version"`
	URL     string `json:"url"`
	Mirror  string `json:"mirror"` // tried when url fails (the release is made by a GitHub Action a minute after the push)
	Size    int64  `json:"size"`
	SHA256  string `json:"sha256"`
	Notes   string `json:"notes"`
	Date    string `json:"date"`
}

// where an update is, for the page's updating screen: stage is downloading, checking, installing or restarting
var updateProgress = struct {
	sync.Mutex
	Stage   string `json:"stage"`
	Done    int64  `json:"done"`
	Size    int64  `json:"size"`
	Version string `json:"version"`
}{}

func setUpdateStage(stage string) {
	updateProgress.Lock()
	updateProgress.Stage = stage
	updateProgress.Unlock()
}

// GET: {stage, done, size, version}
func handleUpdateProgress(w http.ResponseWriter, r *http.Request) {
	updateProgress.Lock()
	defer updateProgress.Unlock()
	writeJSON(w, map[string]any{"stage": updateProgress.Stage, "done": updateProgress.Done, "size": updateProgress.Size, "version": updateProgress.Version})
}

// counts the bytes as they arrive
type progressWriter struct{}

func (progressWriter) Write(p []byte) (int, error) {
	updateProgress.Lock()
	updateProgress.Done += int64(len(p))
	updateProgress.Unlock()
	return len(p), nil
}

// releaseVersionURL: the newest release's own copy of version.json (a release asset since 2026-12-08). The raw
// GitHub copy (defaultUpdateURL) can be served old for a long while by GitHub's file servers, which ignore a
// cache-busting query (owner 2026-12-08: an hour after two releases his DryDock still said it was up to date).
const releaseVersionURL = "https://github.com/Pastullio/harmonious-save-editor/releases/latest/download/version.json"

// updateURLs: where to read version.json, newest answer wins. HSE_UPDATE_URL (tests) replaces both.
func updateURLs() []string {
	if u := os.Getenv("HSE_UPDATE_URL"); u != "" {
		return []string{u}
	}
	return []string{releaseVersionURL, defaultUpdateURL}
}

func fetchRelease(c *http.Client, u string) (*releaseInfo, error) {
	res, err := c.Get(u)
	if err != nil {
		return nil, err
	}
	defer res.Body.Close()
	if res.StatusCode != 200 {
		return nil, fmt.Errorf("the update address answered %s", res.Status)
	}
	var r releaseInfo
	if err := json.NewDecoder(io.LimitReader(res.Body, 64<<10)).Decode(&r); err != nil {
		return nil, err
	}
	if r.Version == "" || r.URL == "" {
		return nil, errors.New("version.json is missing its version or download address")
	}
	return &r, nil
}

func latestRelease() (*releaseInfo, error) { return latestReleaseFrom(updateURLs()) }

// latestReleaseFrom asks every address and keeps the newest version any of them gives
func latestReleaseFrom(urls []string) (*releaseInfo, error) {
	c := &http.Client{Timeout: 10 * time.Second}
	var best *releaseInfo
	var firstErr error
	for _, u := range urls {
		r, err := fetchRelease(c, u)
		if err != nil {
			if firstErr == nil {
				firstErr = err
			}
			continue
		}
		if best == nil || newerVersion(r.Version, best.Version) {
			best = r
		}
	}
	if best == nil {
		return nil, firstErr
	}
	return best, nil
}

// versions are dates with dots (2026.10.30.1215): compare them number by number
func newerVersion(a, b string) bool {
	pa, pb := strings.Split(a, "."), strings.Split(b, ".")
	for i := 0; i < len(pa) || i < len(pb); i++ {
		// strconv, not fmt.Sscan: Sscan reads "08" as a broken octal number and gave 0, so on the 8th and 9th of a month
		// (and at times like 0858) a newer build looked older and nobody was offered it (owner 2026-12-08)
		var x, y int
		if i < len(pa) {
			x, _ = strconv.Atoi(pa[i])
		}
		if i < len(pb) {
			y, _ = strconv.Atoi(pb[i])
		}
		if x != y {
			return x > y
		}
	}
	return false
}

func handleUpdate(w http.ResponseWriter, r *http.Request) {
	out := map[string]any{"current": appVersion}
	if strings.HasPrefix(appVersion, "dev") && os.Getenv("HSE_UPDATE_URL") == "" { // dev and test builds (dev-webview-1…) never update themselves
		out["dev"] = true
		writeJSON(w, out)
		return
	}
	rel, err := latestRelease()
	if err != nil {
		out["error"] = err.Error()
		writeJSON(w, out)
		return
	}
	out["latest"] = rel.Version
	out["notes"] = rel.Notes
	out["date"] = rel.Date
	out["newer"] = newerVersion(rel.Version, appVersion)
	if runtime.GOOS != "windows" { // only the Windows exe swaps itself; elsewhere the new build is a download
		out["manual"] = manualDownload()
	}
	writeJSON(w, out)
}

const releasesURL = "https://github.com/Pastullio/harmonious-save-editor/releases/latest"

// manualDownload: where a build that can't swap itself gets the newest one (the Mac's zip is a release asset)
func manualDownload() string {
	if runtime.GOOS == "darwin" {
		return releasesURL + "/download/" + macZipName
	}
	if runtime.GOOS == "linux" {
		return releasesURL + "/download/" + linuxTarName
	}
	return releasesURL
}

const macZipName = "HarmoniousDryDock-Mac.zip"
const linuxTarName = "HarmoniousDryDock-Linux.tar.gz"

func handleUpdateInstall(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "POST only", http.StatusMethodNotAllowed)
		return
	}
	if runtime.GOOS != "windows" { // the release's exe must never replace a Mac or Linux program
		http.Error(w, "this build doesn't update itself; download the new one from "+manualDownload(), http.StatusNotImplemented)
		return
	}
	rel, err := latestRelease()
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	updateProgress.Lock()
	updateProgress.Stage, updateProgress.Done, updateProgress.Size, updateProgress.Version = "downloading", 0, rel.Size, rel.Version
	updateProgress.Unlock()
	defer func() { // a failed update leaves no stage behind
		updateProgress.Lock()
		if updateProgress.Stage != "restarting" {
			updateProgress.Stage = ""
		}
		updateProgress.Unlock()
	}()
	exe, err := os.Executable()
	if err == nil {
		exe, err = filepath.EvalSymlinks(exe)
	}
	if err != nil {
		http.Error(w, "could not find the running program: "+err.Error(), http.StatusInternalServerError)
		return
	}
	newPath, oldPath := exe+".new", exe+".old"
	if err := download(rel, newPath); err != nil {
		os.Remove(newPath)
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	setUpdateStage("installing")
	os.Remove(oldPath)
	if err := os.Rename(exe, oldPath); err != nil {
		os.Remove(newPath)
		http.Error(w, "could not move the old version aside: "+err.Error(), http.StatusInternalServerError)
		return
	}
	if err := os.Rename(newPath, exe); err != nil {
		os.Rename(oldPath, exe) // put the old one back
		http.Error(w, "could not put the new version in place: "+err.Error(), http.StatusInternalServerError)
		return
	}
	log.Printf("updated %s -> %s", appVersion, rel.Version)
	setUpdateStage("restarting")
	writeJSON(w, map[string]string{"version": rel.Version})
	if f, ok := w.(http.Flusher); ok {
		f.Flush()
	}
	// let the answer reach the page, free the port, then start the new version and leave
	go func() {
		time.Sleep(700 * time.Millisecond)
		if srvRef != nil {
			srvRef.Close()
		}
		cmd := exec.Command(exe, os.Args[1:]...)
		if err := cmd.Start(); err != nil {
			log.Printf("could not start the new version: %v", err)
		}
		liveShutdown()
		os.Exit(0)
	}()
}

func download(rel *releaseInfo, dest string) error {
	err := downloadFrom(rel, rel.URL, dest)
	if err != nil && rel.Mirror != "" && rel.Mirror != rel.URL {
		log.Printf("update download failed (%v), trying the mirror", err)
		setUpdateStage("downloading")
		err = downloadFrom(rel, rel.Mirror, dest)
	}
	return err
}

func downloadFrom(rel *releaseInfo, url, dest string) error {
	c := &http.Client{Timeout: 5 * time.Minute}
	res, err := c.Get(url)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode != 200 {
		return fmt.Errorf("the download answered %s", res.Status)
	}
	f, err := os.Create(dest)
	if err != nil {
		return err
	}
	h := sha256.New()
	n, err := io.Copy(io.MultiWriter(f, h, progressWriter{}), io.LimitReader(res.Body, 512<<20))
	if cerr := f.Close(); err == nil {
		err = cerr
	}
	if err != nil {
		return err
	}
	setUpdateStage("checking")
	if rel.Size > 0 && n != rel.Size {
		return fmt.Errorf("the download was %d bytes, expected %d", n, rel.Size)
	}
	if rel.SHA256 != "" && !strings.EqualFold(hex.EncodeToString(h.Sum(nil)), rel.SHA256) {
		return errors.New("the download doesn't match its checksum, so it wasn't installed")
	}
	if n < 1<<20 {
		return errors.New("the download is too small to be the editor")
	}
	return os.Chmod(dest, 0o755)
}

// removes the previous version left behind by an update
func cleanOldVersion() {
	if exe, err := os.Executable(); err == nil {
		os.Remove(exe + ".old")
	}
}

// What's new: every release's notes (build-desktop.sh adds each one), shown by the page once after an update
//
//go:embed changelog.json
var changelog []byte

func handleChangelog(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	w.Write(changelog)
}
