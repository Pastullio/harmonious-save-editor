// Harmonious DryDock — desktop app.
//
// Serves the editor page on 127.0.0.1 and gives it a small, token-protected API that lists, reads and
// writes No Man's Sky save pairs directly on disk, so Chrome's block on AppData folders doesn't apply.
// It opens the page in an Edge/Chrome app window and exits shortly after that window closes.
//
// GPL-3.0 (format knowledge in the page is ported from libNOM.io / libNOM.map).
package main

import (
	"crypto/rand"
	"crypto/subtle"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync/atomic"
	"time"
)

// The app's name (owner 2026-11-13: Harmonious Save Editor became Harmonious DryDock). Folders, the exe and the
// AppUserModelID keep the old name, so settings, the Dock Yard and self-updates carry on; the Edge window is still
// found by its old title while an older page is open.
const appTitle, oldAppTitle = "Harmonious DryDock", "Harmonious Save Editor"

var (
	dataRe   = regexp.MustCompile(`(?i)^save\d*\.hg$`)
	anySave  = regexp.MustCompile(`(?i)^(mf_)?save\d*\.hg$`)
	acctRe   = regexp.MustCompile(`(?i)^(st_\d+|defaultuser)$`)
	acctFile = regexp.MustCompile(`(?i)^(mf_)?accountdata\.hg$`) // the account file: settings and unlocked rewards for every slot
	token    string
	lastPing atomic.Int64 // unix ms of the page's last heartbeat
	byeAt    atomic.Int64 // unix ms the page said goodbye (0 = not)
	appDir   string
	backups  string
	srvRef   *http.Server
	roots    []string
)

// wasmMain is set by the browser build (wasm_js.go)
var wasmMain func()

func main() {
	if wasmMain != nil { // the browser build (WebAssembly): no server, only the functions it hands to the page
		wasmMain()
		return
	}
	rootFlag := flag.String("root", "", "folder to look for saves in (default: the game's save folder)")
	noWindow := flag.Bool("no-window", false, "don't open a window; print the address instead")
	port := flag.Int("port", 47821, "preferred local port")
	flag.Parse()

	appDir = appDataDir()
	backups = filepath.Join(appDir, "backups")
	_ = os.MkdirAll(backups, 0o755)
	if f, err := os.OpenFile(filepath.Join(appDir, "log.txt"), os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o644); err == nil {
		log.SetOutput(io.MultiWriter(f, os.Stderr))
	}

	cleanOldVersion()
	moveToDocuments()
	roots = defaultRoots()
	if *rootFlag != "" {
		roots = []string{*rootFlag}
	}
	token = randHex(24)

	// A fixed port keeps the page's origin stable: the browser keeps settings (light or dark, cover view), saved part
	// picks and cover pictures per origin, so a different port forgets them all. When the port is taken by an editor
	// that is still running (it lingers a few seconds after its window closes), open a window on that one instead;
	// otherwise wait a little for the port before giving up on it (owner, 2026-11-01: light and dark kept swapping).
	pref := fmt.Sprintf("127.0.0.1:%d", *port)
	ln, err := net.Listen("tcp", pref)
	if err != nil && !*noWindow && *rootFlag == "" {
		if handOver("http://" + pref + "/") {
			return
		}
		for i := 0; i < 40 && err != nil; i++ {
			time.Sleep(250 * time.Millisecond)
			ln, err = net.Listen("tcp", pref)
		}
	}
	if err != nil {
		ln, err = net.Listen("tcp", "127.0.0.1:0")
	}
	if err != nil {
		fatal("Could not start the editor: " + err.Error())
	}
	addr := ln.Addr().String()
	if _, p, err := net.SplitHostPort(addr); err == nil {
		appPort = p
		startLive(p)
	}
	url := "http://" + addr + "/"
	log.Printf("listening on %s, roots %v, backups in %s", url, roots, backups)

	mux := http.NewServeMux()
	mux.HandleFunc("/", handleIndex)
	mux.HandleFunc("/guide", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		io.WriteString(w, guideHTML)
	})
	mux.HandleFunc("/hse-hello", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, map[string]string{"app": "harmonious-save-editor", "version": appVersion})
	})
	// a second start of the app asks this one to bring its window to the front
	mux.HandleFunc("/hse-focus", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost || !focusNativeWindow() {
			http.NotFound(w, r)
		}
	})
	mux.HandleFunc("/api/ping", func(w http.ResponseWriter, r *http.Request) { lastPing.Store(nowMs()); byeAt.Store(0) })
	mux.HandleFunc("/api/bye", func(w http.ResponseWriter, r *http.Request) { byeAt.Store(nowMs()) })
	mux.HandleFunc("/api/roots", handleRoots)
	mux.HandleFunc("/api/list", handleList)
	mux.HandleFunc("/api/export", handleExport)
	mux.HandleFunc("/api/exports/pictures", handleExportPictures)
	mux.HandleFunc("/api/exports/file", handleExportFile)
	mux.HandleFunc("/api/live/pose", handleLivePose)
	mux.HandleFunc("/api/live/tool", handleLiveTool)
	mux.HandleFunc("/api/live/starship", handleLiveStarship)
	mux.HandleFunc("/api/live/dock", handleLiveDock)
	mux.HandleFunc("/api/live/starship/send", handleLiveDock)
	mux.HandleFunc("/api/live/starship/ref", handleLiveShipRef)
	mux.HandleFunc("/api/live/starship/paint", handleLiveShipPaint)
	mux.HandleFunc("/api/live/starship/colours", handleLiveShipColours)
	mux.HandleFunc("/api/live/ship", handleLiveShip)
	mux.HandleFunc("/api/exports/ships", handleExportShips)
	mux.HandleFunc("/api/exports/prints", handleExportPrints)
	mux.HandleFunc("/api/exports/print", handleExportPrint)
	mux.HandleFunc("/api/patron", handlePatron)
	mux.HandleFunc("/api/gallery", handleGallery)
	mux.HandleFunc("/api/gallery/post", handleGalleryPost)
	mux.HandleFunc("/api/gallery/posts", handleGalleryPosts)
	mux.HandleFunc("/api/gallery/made", handleGalleryMade)
	mux.HandleFunc("/api/patron/signin", handlePatronSignin)
	mux.HandleFunc("/patron", handlePatronReturn)
	mux.HandleFunc("/api/read", handleRead)
	mux.HandleFunc("/api/write", handleWrite)
	mux.HandleFunc("/api/backups", handleBackups)
	mux.HandleFunc("/api/torchmod", handleTorchMod)
	mux.HandleFunc("/api/backups/file", handleBackupFile)
	mux.HandleFunc("/api/game-running", func(w http.ResponseWriter, r *http.Request) { writeJSON(w, map[string]bool{"running": gameRunning()}) })
	mux.HandleFunc("/api/reveal", handleReveal)
	mux.HandleFunc("/api/places", handlePlaces)
	mux.HandleFunc("/api/changelog", handleChangelog)
	mux.HandleFunc("/api/nicknames", handleNicknames)
	mux.HandleFunc("/api/render-setup", handleRenderSetup)
	mux.HandleFunc("/api/render", handleRender)
	mux.HandleFunc("/api/render-status", handleRenderStatus)
	mux.HandleFunc("/api/cover", handleCover)
	mux.HandleFunc("/api/cover/alias", handleCoverAlias)
	mux.HandleFunc("/api/screenshots", handleScreenshots)
	mux.HandleFunc("/api/screenshot", handleScreenshot)
	mux.HandleFunc("/api/itemdb", handleItemDB)
	mux.HandleFunc("/api/create", handleCreate)
	mux.HandleFunc("/api/profiles", handleProfiles)
	mux.HandleFunc("/api/itemlib", handleItemLib)
	mux.HandleFunc("/api/model/parts", handleModelParts)
	mux.HandleFunc("/api/model/mesh", handleModelMesh)
	mux.HandleFunc("/api/model/glb", handleModelGLB)
	mux.HandleFunc("/api/model/boxes", handleModelBoxes)
	mux.HandleFunc("/api/model/creature", handleCreature)
	mux.HandleFunc("/api/model/creature/sample", handleCreatureSample)
	mux.HandleFunc("/api/model/traveller/sample", handleTravellerSample)
	mux.HandleFunc("/api/model/tool/sample", handleToolSample)
	mux.HandleFunc("/api/model/ship/sample", handleShipSample)
	mux.HandleFunc("/api/model/emote/sample", handleEmoteSample)
	mux.HandleFunc("/api/model/hud/sample", handleHudSample)
	mux.HandleFunc("/api/emotes", handleEmotes)
	mux.HandleFunc("/api/emotes/clip", handleEmoteClip)
	mux.HandleFunc("/api/model/corvette/sample", handleCorvetteSample)
	mux.HandleFunc("/api/model/corvette/sounds", handleCorvetteSounds)
	mux.HandleFunc("/api/quiet", handleQuietMod)
	mux.HandleFunc("/api/cameramod", handleCameraMod)
	mux.HandleFunc("/api/mods", handleMods)
	mux.HandleFunc("/api/model/corvette/weigh", handleCorvetteWeigh)
	mux.HandleFunc("/api/report", handleReport)
	mux.HandleFunc("/api/model/shipbuild", handleShipBuild)
	mux.HandleFunc("/api/model/palettes", handlePalettes)
	mux.HandleFunc("/api/model/staff", handleStaff)
	mux.HandleFunc("/api/model/creature/types", handleCreatureTypes)
	mux.HandleFunc("/api/model/traveller", handleTraveller)
	mux.HandleFunc("/api/model/traveller/glb", handleTravellerGLB)
	mux.HandleFunc("/api/live/traveller", handleLiveTraveller)
	mux.HandleFunc("/api/itemlib/items.json", handleItemLibItems)
	mux.HandleFunc("/api/itemlib/icon", handleItemLibIcon)
	mux.HandleFunc("/api/backup-all", handleBackupAll)
	mux.HandleFunc("/api/ships", handleShips)
	mux.HandleFunc("/api/ships/file", handleShipFile)
	mux.HandleFunc("/api/ships/index", handleShipIndex)
	mux.HandleFunc("/api/ships/folders", handleShipFolders)
	mux.HandleFunc("/api/ships/find", handleShipFind)
	mux.HandleFunc("/api/covers/custom", handleCustomCover)
	mux.HandleFunc("/api/linkmeta", handleLinkMeta)
	mux.HandleFunc("/api/update", handleUpdate)
	mux.HandleFunc("/api/live/arm", handleLiveArm)
	mux.HandleFunc("/api/live/next", handleLiveNext)
	mux.HandleFunc("/api/live/status", handleLiveStatus)
	mux.HandleFunc("/api/live/result", handleLiveResult)
	mux.HandleFunc("/api/live/build", handleLiveBuild)
	mux.HandleFunc("/api/live/addon", handleLiveAddon)
	mux.HandleFunc("/api/live/install", handleAddonInstall)
	mux.HandleFunc("/api/live/files", handleLiveFiles)
	mux.HandleFunc("/api/live/pick", handleLivePick)
	mux.HandleFunc("/api/live/open", handleLiveOpen)
	mux.HandleFunc("/api/live/sent", handleLiveSent)
	mux.HandleFunc("/api/live/traveller/add", handleLiveTravellerAdd)
	mux.HandleFunc("/api/live/update", handleLiveUpdate)
	mux.HandleFunc("/api/blend/read", handleBlendRead)
	mux.HandleFunc("/api/update/install", handleUpdateInstall)
	mux.HandleFunc("/api/update/progress", handleUpdateProgress)
	mux.HandleFunc("/api/itemdb/items.xml", handleItemXML)
	mux.HandleFunc("/api/itemdb/icon", handleItemIcon)

	srv := &http.Server{Handler: guard(addr, mux), ReadHeaderTimeout: 10 * time.Second}
	srvRef = srv
	go func() {
		if err := srv.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) {
			fatal("The editor stopped unexpectedly: " + err.Error())
		}
	}()

	if *noWindow {
		fmt.Println(url)
	} else if nativeWindow(url) { // the editor's own window, until it's closed
		log.Print("window closed, exiting")
		liveShutdown()
		os.Exit(0)
	} else if err := openWindow(url, filepath.Join(appDir, "window")); err != nil {
		fatal("Could not open a window: " + err.Error() + "\n\nOpen this address in your browser instead:\n" + url)
	}
	watchdog(*noWindow)
}

// watchdog exits once the editor page is gone: soon after it says goodbye (unless it reloads),
// or after a long silence (hidden windows may throttle the heartbeat to about once a minute).
func watchdog(noWindow bool) {
	start := nowMs()
	for range time.Tick(2 * time.Second) {
		now, ping, bye := nowMs(), lastPing.Load(), byeAt.Load()
		switch {
		case bye > 0 && now-bye > 8000:
			log.Print("window closed, exiting")
			liveShutdown()
			os.Exit(0)
		case ping > 0 && now-ping > 3*60*1000:
			log.Print("no heartbeat for 3 minutes, exiting")
			liveShutdown()
			os.Exit(0)
		case ping == 0 && !noWindow && now-start > 3*60*1000:
			log.Print("page never connected, exiting")
			liveShutdown()
			os.Exit(0)
		}
	}
}

// guard rejects requests that don't come to our exact host (blocks DNS rebinding) and API calls
// without this run's token (blocks other web pages from talking to the app).
func guard(addr string, next http.Handler) http.Handler {
	_, port, _ := net.SplitHostPort(addr)
	okHosts := map[string]bool{"127.0.0.1:" + port: true, "localhost:" + port: true}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !okHosts[r.Host] {
			http.Error(w, "forbidden", http.StatusForbidden)
			return
		}
		// the Blender add-on has its own token (from live.json) and may only send builds, fetch the traveller and send a 3D pose
		if (r.URL.Path == "/api/live/build" || (r.URL.Path == "/api/live/traveller" && r.Method == http.MethodGet) || ((r.URL.Path == "/api/live/pose" || r.URL.Path == "/api/live/ship") && r.Method == http.MethodPost) || ((r.URL.Path == "/api/live/tool" || r.URL.Path == "/api/live/starship") && r.Method == http.MethodGet) || r.URL.Path == "/api/live/starship/ref" || (r.URL.Path == "/api/live/starship/paint" && r.Method == http.MethodPost) || (r.URL.Path == "/api/live/starship/colours" && r.Method == http.MethodPost)) && liveTokenOK(r) {
			next.ServeHTTP(w, r)
			return
		}
		if strings.HasPrefix(r.URL.Path, "/api/") {
			t := r.Header.Get("X-Token")
			if t == "" {
				t = r.URL.Query().Get("t")
			}
			if subtle.ConstantTimeCompare([]byte(t), []byte(token)) != 1 {
				http.Error(w, "forbidden", http.StatusForbidden)
				return
			}
		}
		w.Header().Set("Cache-Control", "no-store") // /api/cover overrides this once it has an image to send
		w.Header().Set("X-Content-Type-Options", "nosniff")
		next.ServeHTTP(w, r)
	})
}

func handleIndex(w http.ResponseWriter, r *http.Request) {
	if r.URL.Path != "/" {
		http.NotFound(w, r)
		return
	}
	inject := fmt.Sprintf(`<script>window.NMS_APP = {token: %q, version: %q};</script>`, token, appVersion)
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	io.WriteString(w, strings.Replace(indexHTML, "<!--@@APP@@-->", inject, 1))
}

type account struct {
	Name   string `json:"name"`
	Label  string `json:"label"`
	Path   string `json:"path"`
	Saves  int    `json:"saves"`
	Newest int64  `json:"newest"`
}
type root struct {
	Path     string    `json:"path"`
	Exists   bool      `json:"exists"`
	Accounts []account `json:"accounts"`
}

func handleRoots(w http.ResponseWriter, r *http.Request) {
	out := []root{}
	for _, rp := range roots {
		ro := root{Path: rp, Accounts: []account{}}
		if st, err := os.Stat(rp); err == nil && st.IsDir() {
			ro.Exists = true
			if a, ok := scanAccount(rp); ok { // saves directly in the root
				ro.Accounts = append(ro.Accounts, a)
			}
			entries, _ := os.ReadDir(rp)
			for _, e := range entries {
				// st_<id> (Steam) and DefaultUser (GOG), plus any other subfolder holding saves, but not backups
				if e.IsDir() && (acctRe.MatchString(e.Name()) || !strings.HasPrefix(e.Name(), "_")) {
					if a, ok := scanAccount(filepath.Join(rp, e.Name())); ok {
						ro.Accounts = append(ro.Accounts, a)
					}
				}
			}
		}
		sort.Slice(ro.Accounts, func(i, j int) bool { return ro.Accounts[i].Newest > ro.Accounts[j].Newest })
		out = append(out, ro)
	}
	writeJSON(w, map[string]any{"roots": out, "backups": backups})
}

func scanAccount(dir string) (account, bool) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return account{}, false
	}
	a := account{Name: filepath.Base(dir), Path: dir}
	for _, e := range entries {
		if !e.IsDir() && dataRe.MatchString(e.Name()) {
			a.Saves++
			if info, err := e.Info(); err == nil && info.ModTime().UnixMilli() > a.Newest {
				a.Newest = info.ModTime().UnixMilli()
			}
		}
	}
	switch {
	case strings.HasPrefix(strings.ToLower(a.Name), "st_"):
		a.Label = "Steam account " + strings.TrimPrefix(strings.ToLower(a.Name), "st_")
	case strings.EqualFold(a.Name, "DefaultUser"):
		a.Label = "GOG"
	default:
		a.Label = a.Name
	}
	return a, a.Saves > 0
}

type fileInfo struct {
	Name  string `json:"name"`
	Size  int64  `json:"size"`
	Mtime int64  `json:"mtime"`
}

func handleList(w http.ResponseWriter, r *http.Request) {
	dir, err := cleanDir(r.URL.Query().Get("dir"))
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		http.Error(w, err.Error(), http.StatusNotFound)
		return
	}
	out := []fileInfo{}
	for _, e := range entries {
		if e.IsDir() || !(anySave.MatchString(e.Name()) || acctFile.MatchString(e.Name())) {
			continue
		}
		if info, err := e.Info(); err == nil {
			out = append(out, fileInfo{e.Name(), info.Size(), info.ModTime().UnixMilli()})
		}
	}
	writeJSON(w, out)
}

func handleRead(w http.ResponseWriter, r *http.Request) {
	dir, err := cleanDir(r.URL.Query().Get("dir"))
	name := r.URL.Query().Get("name")
	if err != nil || !(anySave.MatchString(name) || acctFile.MatchString(name)) || filepath.Base(name) != name {
		http.Error(w, "only save files can be read", http.StatusBadRequest)
		return
	}
	b, err := os.ReadFile(filepath.Join(dir, name))
	if err != nil {
		http.Error(w, err.Error(), http.StatusNotFound)
		return
	}
	w.Header().Set("Content-Type", "application/octet-stream")
	w.Write(b)
}

// handleWrite backs up the current save pair, then replaces it with the uploaded one.
// Only an existing saveN.hg / mf_saveN.hg pair (or accountdata.hg / mf_accountdata.hg) can be replaced; nothing else is ever written.
func handleWrite(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "POST only", http.StatusMethodNotAllowed)
		return
	}
	if err := r.ParseMultipartForm(256 << 20); err != nil {
		http.Error(w, "bad upload: "+err.Error(), http.StatusBadRequest)
		return
	}
	dir, err := cleanDir(r.FormValue("dir"))
	dataName, metaName := r.FormValue("dataName"), r.FormValue("metaName")
	if err != nil || !(dataRe.MatchString(dataName) || strings.EqualFold(dataName, "accountdata.hg")) || !strings.EqualFold(metaName, "mf_"+dataName) ||
		filepath.Base(dataName) != dataName || filepath.Base(metaName) != metaName {
		http.Error(w, "not a save pair", http.StatusBadRequest)
		return
	}
	data, err1 := formFile(r, "data")
	meta, err2 := formFile(r, "meta")
	if err1 != nil || err2 != nil || len(data) < 16 || len(meta) < 104 {
		http.Error(w, "missing or empty file in upload", http.StatusBadRequest)
		return
	}
	dataPath, metaPath := filepath.Join(dir, dataName), filepath.Join(dir, metaName)
	for _, p := range []string{dataPath, metaPath} {
		if _, err := os.Stat(p); err != nil {
			http.Error(w, "the original "+filepath.Base(p)+" is missing, so it was not replaced", http.StatusConflict)
			return
		}
	}

	// Never put an older copy over a save the game has written since the page read it (owner 2026-11-24: a build from
	// Blender wrote the save DryDock had open from before a play session over the game's newer one). The page says
	// what the file looked like when it read it; if it has changed, nothing is written unless the person chose to.
	if seen := r.FormValue("seenMtime"); seen != "" && r.FormValue("force") != "1" {
		st, err := os.Stat(dataPath)
		wantM, _ := strconv.ParseInt(seen, 10, 64)
		wantS, _ := strconv.ParseInt(r.FormValue("seenSize"), 10, 64)
		if err == nil && (st.ModTime().UnixMilli() != wantM || st.Size() != wantS) {
			http.Error(w, "the game saved "+dataName+" after DryDock opened it, so nothing was written. Open the new save first.", http.StatusConflict)
			return
		}
	}

	stamp := time.Now().Format("20060102-150405")
	bakName := filepath.Join(filepath.Base(dir), stamp+"_"+strings.TrimSuffix(dataName, filepath.Ext(dataName)))
	bakDir := filepath.Join(backups, bakName)
	// two writes in the same second must not share a folder: the second backup would replace the first, which holds
	// the save from before either write
	for n := 2; fileExists(bakDir); n++ {
		bakName = filepath.Join(filepath.Base(dir), stamp+"-"+strconv.Itoa(n)+"_"+strings.TrimSuffix(dataName, filepath.Ext(dataName)))
		bakDir = filepath.Join(backups, bakName)
	}
	if err := os.MkdirAll(bakDir, 0o755); err != nil {
		http.Error(w, "could not create backup folder: "+err.Error(), http.StatusInternalServerError)
		return
	}
	for _, p := range []string{dataPath, metaPath} {
		if err := copyFile(p, filepath.Join(bakDir, filepath.Base(p))); err != nil {
			http.Error(w, "backup failed, nothing was changed: "+err.Error(), http.StatusInternalServerError)
			return
		}
	}
	// meta first, then data (same order as the game and libNOM)
	if err := atomicWrite(metaPath, meta); err != nil {
		http.Error(w, "could not write "+metaName+": "+err.Error(), http.StatusInternalServerError)
		return
	}
	if err := atomicWrite(dataPath, data); err != nil {
		_ = copyFile(filepath.Join(bakDir, filepath.Base(metaPath)), metaPath) // put the old meta back
		http.Error(w, "could not write "+dataName+": "+err.Error(), http.StatusInternalServerError)
		return
	}
	log.Printf("wrote %s (%d bytes) and %s (%d bytes), backup %s", dataPath, len(data), metaPath, len(meta), bakDir)
	out := map[string]any{"backup": bakDir, "backupName": bakName}
	if st, err := os.Stat(dataPath); err == nil { // what the page should expect to find there next time
		out["mtime"], out["size"] = st.ModTime().UnixMilli(), st.Size()
	}
	writeJSON(w, out)
}

func handleReveal(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "POST only", http.StatusMethodNotAllowed)
		return
	}
	if err := reveal(backups); err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
	}
}

// ------------------------------------------------------------------ helpers

func cleanDir(p string) (string, error) {
	if p == "" {
		return "", errors.New("no folder given")
	}
	p = filepath.Clean(p)
	if !filepath.IsAbs(p) {
		return "", errors.New("folder must be a full path")
	}
	st, err := os.Stat(p)
	if err != nil {
		return "", errors.New("folder not found: " + p)
	}
	if !st.IsDir() {
		return "", errors.New("not a folder: " + p)
	}
	return p, nil
}

func formFile(r *http.Request, field string) ([]byte, error) {
	f, _, err := r.FormFile(field)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	return io.ReadAll(f)
}

func atomicWrite(path string, b []byte) error {
	tmp := path + ".hse-tmp"
	f, err := os.OpenFile(tmp, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o644)
	if err != nil {
		return err
	}
	if _, err := f.Write(b); err != nil {
		f.Close()
		os.Remove(tmp)
		return err
	}
	if err := f.Sync(); err != nil {
		f.Close()
		os.Remove(tmp)
		return err
	}
	if err := f.Close(); err != nil {
		os.Remove(tmp)
		return err
	}
	if err := os.Rename(tmp, path); err != nil {
		os.Remove(tmp)
		return err
	}
	return nil
}

func copyFile(src, dst string) error {
	b, err := os.ReadFile(src)
	if err != nil {
		return err
	}
	if err := os.WriteFile(dst, b, 0o644); err != nil {
		return err
	}
	if st, err := os.Stat(src); err == nil {
		_ = os.Chtimes(dst, st.ModTime(), st.ModTime())
	}
	return nil
}

func writeJSON(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(v)
}

func randHex(n int) string {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return hex.EncodeToString(b)
}

func nowMs() int64 { return time.Now().UnixMilli() }

// handOver opens a window on an editor of the same version that is already running at url, and reports whether it did.
func handOver(url string) bool {
	c := http.Client{Timeout: 2 * time.Second}
	r, err := c.Get(url + "hse-hello")
	if err != nil {
		return false
	}
	defer r.Body.Close()
	var hi struct{ App, Version string }
	if json.NewDecoder(r.Body).Decode(&hi) != nil || hi.App != "harmonious-save-editor" || hi.Version != appVersion {
		return false
	}
	log.Printf("an editor is already running at %s; bringing its window up", url)
	allowFocusSteal()
	if r, err := c.Post(url+"hse-focus", "text/plain", nil); err == nil {
		r.Body.Close()
		if r.StatusCode == http.StatusOK {
			return true
		}
	}
	return openWindow(url, filepath.Join(appDir, "window")) == nil
}
