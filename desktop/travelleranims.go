package main

// The traveller's own animations (owner, 2026-12-17: "can you not pull the games animations and use those?"), for
// Animate in the Blender add-on. This first part only collects them: one zip with the player's .anim.mbin files, what
// names and plays them (.entity.mbin), the skeleton, and this traveller's model without textures, so the reader can be
// made against real files. Nothing of it is ever committed or sent anywhere by the app.

import (
	"archive/zip"
	"bytes"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

// animZipMax keeps the zip small enough to attach to a chat.
const animZipMax = 24 << 20

// the moves Animate needs come first, when not everything fits
var animFirst = regexp.MustCompile(`walk|run|jog|sprint|idle|stand|turn|start|stop|jump|land|jet|wave|greet|emote|gesture|sit|enter|exit|cockpit|aim|shoot|fire|holster|crouch`)

// animSampleOrder: a file's place in the zip (0 first), or -1 to leave it out.
func animSampleOrder(n string) int {
	n = normGamePath(n)
	dir, base := strings.HasPrefix(n, "models/common/player/"), filepath.Base(n)
	switch {
	case n == normGamePath(travellerScene), dir && strings.HasPrefix(base, "playercharacter.geometry.mbin"):
		return 0
	case dir && strings.HasSuffix(n, ".entity.mbin"):
		return 0
	case dir && strings.HasSuffix(n, ".anim.mbin"):
		if animFirst.MatchString(strings.TrimSuffix(base, ".anim.mbin")) {
			return 1
		}
		return 2
	}
	return -1
}

// animInfo says what an animation file holds, from its first bytes (TkAnimMetadata, libMBIN): its layout stamp, how
// many frames and how many joints.
func animInfo(b []byte) string {
	if len(b) < 0x7C {
		return "too short"
	}
	fps := ""
	if b[0x78] == 1 {
		fps = ", 30 a second"
	}
	return fmt.Sprintf("layout %016X, %d frames, %d joints%s", binary.LittleEndian.Uint64(b[0x10:]),
		binary.LittleEndian.Uint32(b[0x70:]), binary.LittleEndian.Uint32(b[0x74:]), fps)
}

// animZip packs files (by name, read with get) in order until max bytes; everything else is only named in about.txt.
func animZip(all []string, get func(string) ([]byte, error), extra map[string][]byte, max int) (zipped []byte, kept, left int) {
	type item struct {
		name  string
		order int
		data  []byte
	}
	var items []item
	var others []string
	report := []string{"Editor version: " + appVersion, "For: the traveller's own animations in Blender", ""}
	for _, n := range all {
		o := animSampleOrder(n)
		if o < 0 {
			if strings.HasSuffix(n, ".anim.mbin") {
				others = append(others, n)
			}
			continue
		}
		b, err := get(n)
		if err != nil {
			report = append(report, n+": "+err.Error())
			continue
		}
		items = append(items, item{n, o, b})
	}
	sort.SliceStable(items, func(i, j int) bool {
		if items[i].order != items[j].order {
			return items[i].order < items[j].order
		}
		return len(items[i].data) < len(items[j].data)
	})
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	last := 0 // the newest file reaches buf only when the next one starts: count it whole until then
	add := func(n string, b []byte) {
		if f, err := zw.Create(n); err == nil {
			zw.Flush()
			f.Write(b)
			last = len(b)
		}
	}
	names := make([]string, 0, len(extra))
	for n := range extra {
		names = append(names, n)
	}
	sort.Strings(names)
	for _, n := range names {
		add(n, extra[n])
	}
	for _, it := range items {
		line := it.name
		if strings.HasSuffix(it.name, ".anim.mbin") {
			line += ": " + animInfo(it.data)
		}
		// at worst a file doesn't pack at all
		if it.order > 0 && buf.Len()+last+len(it.data) > max {
			left++
			report = append(report, "LEFT OUT (the zip would be too big) "+line)
			continue
		}
		add(it.name, it.data)
		kept++
		report = append(report, line)
	}
	report = append(report, "", "Every other animation in the game:")
	report = append(report, others...)
	add("about.txt", []byte(strings.Join(report, "\r\n")))
	zw.Close()
	return buf.Bytes(), kept, left
}

// POST /api/model/traveller/anims {groups, name}
func handleTravellerAnims(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "POST only", http.StatusMethodNotAllowed)
		return
	}
	if _, err := openGamePaks(); err != nil {
		http.Error(w, err.Error(), http.StatusNotFound)
		return
	}
	var v struct {
		Groups []string `json:"groups"`
		Name   string   `json:"name"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 1<<20)).Decode(&v); err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	extra := map[string][]byte{}
	names, _, err := travellerNames(v.Groups)
	if err == nil {
		var glb []byte
		if glb, err = travellerGLB(names, "Traveller", false, nil); err == nil {
			extra["traveller.glb"] = glb
		}
	}
	if err != nil { // the animations are still worth having
		extra["traveller not built.txt"] = []byte(err.Error())
	}
	data, kept, left := animZip(allGameFiles(), gameFile, extra, animZipMax)
	dir := exportsDir()
	if err := os.MkdirAll(dir, 0o755); err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}
	stem := filepath.Join(dir, "Traveller animations for the developer "+time.Now().Format("2006-01-02 1504"))
	p := stem + ".zip"
	for n := 2; fileExists(p); n++ {
		p = stem + " (" + strconv.Itoa(n) + ").zip"
	}
	if err := atomicWrite(p, data); err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}
	_ = revealFile(p)
	writeJSON(w, map[string]any{"path": p, "files": kept, "left": left, "size": len(data)})
}
