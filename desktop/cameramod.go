package main

// Camera mod (owner 2026-12-20: "rotate the camera in-game a full 360 degrees in any direction" and "record in a 3rd
// person view"). Every camera limit is in one game file, GCCAMERAGLOBALS.GLOBAL.MBIN (GcCameraGlobals, layout from
// MBINCompiler's libMBIN of 2026-11-26, template 0xD5FFF8AB73711BCB). Like the quiet parts mod, DryDock copies this
// PC's own file, changes a few numbers and writes it to GAMEDATA\MODS\HarmoniousDryDock_Camera, which the game reads
// when it starts (and shows its mod notice). Only the player's own game changes.
//
// Choices:
//   foot   the third-person cameras on foot (GcCameraFollowSettings Character*Cam) look nearly straight up and down
//   ship   the starship and corvette follow cameras: free look turns all the way round, and up and down
//   photo  photo mode flies 100 km from the traveller (150 m by default) at twice the speed
//   film   the build camera flies 100 km out, a free camera while the game keeps running (the "film mode" trick)
//   follow the on-foot camera sits centred behind the traveller, a little further back, without swinging ahead
//   turn   (owner 2026-12-20: "make the 3rd person camera swing a little slower", turning with the mouse, ship and on
//          foot) scales how fast the third-person cameras turn: each follow camera's HorizRotationAngleMaxPerFrame and
//          VertRotationSpeed, and ShipCamLookInterp (the ship's free look). MouseSensitivity is left alone: it also
//          drives first person and aiming
//   look   (owner 2026-12-23, a player's screenshot: turned 180° the ship's aiming circle comes into view) how far the
//          ship's free look turns, 90-180° (LookStickLimitAngle; 180 when not set)
//   shipDist, corvDist (same player: on his big ship the camera sat on the nose) how far back and up the starship
//          follow cameras sit, 1-2.5 × the game's (BackMin/MaxDistance, UpMin/MaxDistance); corvettes have their own
//          (CorvetteFollowCam), as a corvette can be several times a fighter's size. The game reads them when it starts,
//          so there is no changing them while playing
//   corvDist down to 0.5, corvUp, corvSide (owner 2026-12-26, 4gotAboutDre flies mini corvettes in third person
//          only, and moving parts like the Paragon moved the camera): the corvette camera nearer (× down to 0.5), higher
//          or lower (metres added to UpMin/MaxDistance, -10 to 20) and to a side (metres added to OffsetX, -20 left to
//          20 right). Which way and how far each moves in the game is NOT yet seen
//   dot    (owner 2026-12-23, a player asked for the Nexus "remove the white dot" mod) "hide": the on-foot centre dot
//          (TEXTURES/UI/HUD/CROSSHAIRDOT.DDS, 16 px, named in metadata/ui/hud/playerhud.mbin) see-through
//   ring   "hide" or "pic": the aiming circle (TEXTURES/UI/HUD/CROSSHAIR.DDS, 128 px, named in both playerhud.mbin
//          and shiphud.mbin) see-through, or ringPic (a PNG from the page: a ready-made reticle or the player's own)
//          in its place. Written as uncompressed BGRA DDS like the emote icons, which the game showed; the game's
//          own are BC7. Which on-screen marks these two files are was read from the HUD files, NOT yet seen in the
//          game

import (
	"encoding/binary"
	"encoding/json"
	"errors"
	"image"
	"math"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

const (
	cameraModName     = "HarmoniousDryDock_Camera"
	cameraManifest    = "cameramod.json"
	cameraGlobalsGUID = 0xD5FFF8AB73711BCB
	camData           = 0x20 // MBIN header
	camFollowSize     = 0x110
)

// GcCameraFollowSettings fields used here
const (
	cfBackMaxDistance    = 0x1C
	cfHorizRotMaxFrame   = 0x50
	cfVertRotationSpeed  = 0xFC
	cfBackMinDistance    = 0x20
	cfLookStickLimit     = 0x5C
	cfOffsetX            = 0x7C
	cfVelocityAnticipate = 0xD8
	cfVertRotationMax    = 0xE8
	cfVertRotationMin    = 0xEC
	cfUpMaxDistance      = 0xC4
	cfUpMinDistance      = 0xC8
)

// GcCameraGlobals fields used here
const (
	cgBuildingModeMaxDistance = 0x4D08
	cgPhotoModeMaxDistance    = 0x4F38
	cgPhotoModeMaxDistSpace   = 0x4F44
	cgPhotoModeMoveSpeed      = 0x4F48
	cgShipCamLookInterp       = 0x4FA4
)

// on-foot cameras, 0x1030 (CharacterAbandCam) to 0x3230 (CharacterUnderwaterJetpackCam), one every 0x110
func footCams() []int {
	var out []int
	for p := 0x1030; p <= 0x3230; p += camFollowSize {
		out = append(out, p)
	}
	return out
}

// the ones you walk, run and fight with, for the steady follow camera
var followCams = []int{0x1250, 0x1470, 0x1AD0, 0x2570, 0x2CE0, 0x2DF0} // Airborne, Combat, Indoor, Run, Unarmed, Underground

// AlienShip, Corvette, Dropship, RobotShip, RoyalShip, SailShip, ScienceShip, Shuttle, Spaceship
var shipCams = []int{0x09D0, 0x3340, 0x3450, 0x3BC0, 0x3CD0, 0x3DE0, 0x3EF0, 0x4000, 0x4110}

const corvetteCam = 0x3340

type cameraChoice struct {
	Foot     bool    `json:"foot"`
	Ship     bool    `json:"ship"`
	Photo    bool    `json:"photo"`
	Film     bool    `json:"film"`
	Follow   bool    `json:"follow"`
	Turn     float64 `json:"turn,omitempty"`     // 0.3-1 of the game's speed; 0 or 1 leaves it
	Look     float64 `json:"look,omitempty"`     // ship free look in degrees, 90-180; 0 = 180
	ShipDist float64 `json:"shipDist,omitempty"` // starship cameras' distance, 1-2.5 × the game's; 0 or 1 leaves it
	CorvDist float64 `json:"corvDist,omitempty"` // the corvette camera's, 0.5-2.5 × the game's (mini builds want it nearer)
	CorvUp   float64 `json:"corvUp,omitempty"`   // metres added to the corvette camera's height, -10 to 20
	CorvSide float64 `json:"corvSide,omitempty"` // metres the corvette camera moves sideways (OffsetX), -20 left to 20 right
	Dot      string  `json:"dot,omitempty"`      // "hide"
	Ring     string  `json:"ring,omitempty"`     // "hide" or "pic"
	RingPic  string  `json:"ringPic,omitempty"`  // data:image/png;base64 for "pic"
	RingKey  string  `json:"ringKey,omitempty"`  // which ready-made one, or "own" (for the page)
}

// The HUD pictures, matched by eye to the owner's flight recording (2026-12-23) after a swapped CROSSHAIR.DDS
// changed nothing on the ship: the starship's aiming circle is CROSSHAIRS/SHIP/OUTERCROSSHAIRSMALL (256 px ring)
// with the faint OUTERCROSSHAIRLARGE (512) round it; the white dot in the middle on foot is the Boltcaster's
// dot, which the game uses as the general reticle (Nexus "No Man's Reticle" swaps the same file), plus
// CROSSHAIRDOT. Every one is written at the game's own size, BC7 with two mip levels.
const (
	// lower case: the game finds a replacement picture in MODS only by its lower-case path (owner 2026-12-23: 69
	// pictures written in capitals, at the game's own size and format, changed nothing; the Nexus No Man's
	// Reticle mod, which works, is textures/ui/hud/crosshairs/boltcaster.dot.dds, a 16 px DXT1). .MBIN files in
	// capitals do load (the camera settings, the emote list).
	hudDotFile       = "textures/ui/hud/crosshairdot.dds"
	hudBoltDotFile   = "textures/ui/hud/crosshairs/boltcaster.dot.dds"
	hudRingFile      = "textures/ui/hud/crosshairs/ship/outercrosshairsmall.dds"
	hudRingOuterFile = "textures/ui/hud/crosshairs/ship/outercrosshairlarge.dds"
	hudRingSize      = 256
)

func (c cameraChoice) camera() bool {
	return c.Foot || c.Ship || c.Photo || c.Film || c.Follow || c.turning() || distOf(c.ShipDist) > 1 || c.corvMoved()
}

// hudSwapsWork: swapping the aiming circle did nothing in the game on 7.x (owner 2026-12-23: three numbered test
// packs of 69 HUD pictures, capitals or lower case, BC7 or plain), so the circle choices are kept but never
// written. The mouse dot is the exception: Aresmar's game hides it with the Nexus No Man's Reticle mod (a fully
// see-through 16 px DXT1 at hudBoltDotFile, nothing else), so Dot "hide" writes the same kind of file.
const hudSwapsWork = false

func (c cameraChoice) hud() bool {
	if c.Dot == "hide" {
		return true
	}
	return hudSwapsWork && (c.Ring == "hide" || (c.Ring == "pic" && c.RingPic != ""))
}

// ddsDXT1Clear: a fully see-through s×s DXT1 picture with a plain DDS header and no mipmaps, laid out like the
// Nexus mod's boltcaster.dot.dds (each block: colour0 0, colour1 0xFFFF, every index 3 = transparent black)
func ddsDXT1Clear(s int) []byte {
	blocks := ((s + 3) / 4) * ((s + 3) / 4)
	b := make([]byte, 128, 128+blocks*8)
	le := func(o int, v uint32) { b[o], b[o+1], b[o+2], b[o+3] = byte(v), byte(v>>8), byte(v>>16), byte(v>>24) }
	copy(b, "DDS ")
	le(4, 124)
	le(8, 0x000A1007) // caps, height, width, pixel format, linear size, mipmap count
	le(12, uint32(s))
	le(16, uint32(s))
	le(20, uint32(blocks*8))
	le(24, 1) // depth, as the Nexus file has it
	le(28, 1)
	le(76, 32)
	le(80, 4) // FOURCC
	copy(b[84:], "DXT1")
	le(108, 0x1000)
	for i := 0; i < blocks; i++ {
		b = append(b, 0, 0, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF)
	}
	return b
}

// hudFiles: the HUD pictures the choice replaces, path -> DDS bytes
func (c cameraChoice) hudFiles() (map[string][]byte, error) {
	out := map[string][]byte{}
	clear := func(s int) []byte { return ddsBC7(image.NewNRGBA(image.Rect(0, 0, s, s)), s) }
	if c.Dot == "hide" {
		out[hudBoltDotFile] = ddsDXT1Clear(16)
	}
	if !hudSwapsWork {
		return out, nil
	}
	switch c.Ring {
	case "hide":
		out[hudRingFile] = clear(hudRingSize)
		out[hudRingOuterFile] = clear(512)
	case "pic":
		img, err := decodeDataPNG(c.RingPic)
		if err != nil {
			return nil, errors.New("the reticle picture couldn't be read: " + err.Error())
		}
		out[hudRingFile] = ddsBC7(img, hudRingSize)
		out[hudRingOuterFile] = clear(512) // the faint outer ring belongs to the game's circle
	}
	return out, nil
}

func (c cameraChoice) turning() bool { return c.Turn > 0 && c.Turn < 0.999 }

// corvDistOf: 0 (unset) is the game's own; else 0.5-2.5
func corvDistOf(v float64) float64 {
	if v <= 0 || math.Abs(v-1) < 0.001 {
		return 1
	}
	return math.Max(0.5, math.Min(v, 2.5))
}

func clampTo(v, lo, hi float64) float64 { return math.Max(lo, math.Min(v, hi)) }

// corvMoved: any of the three corvette camera sliders away from the game's spot (owner 2026-12-26, 4gotAboutDre's mini builds)
func (c cameraChoice) corvMoved() bool {
	return corvDistOf(c.CorvDist) != 1 || math.Abs(clampTo(c.CorvUp, -10, 20)) >= 0.05 || math.Abs(clampTo(c.CorvSide, -20, 20)) >= 0.05
}

func distOf(v float64) float64 {
	if v <= 1.001 {
		return 1
	}
	return math.Min(v, 2.5)
}

func (c cameraChoice) lookDeg() float64 {
	if c.Look <= 0 {
		return 180
	}
	return math.Max(90, math.Min(180, c.Look))
}

func (c cameraChoice) any() bool { return c.camera() || c.hud() }

type cameraMod struct {
	By     string            `json:"by"`
	Made   string            `json:"made"`
	Stamp  map[string]string `json:"stamp"`
	Choice cameraChoice      `json:"choice"`
	Files  []string          `json:"files"`
}

func cameraModDir() (string, error) {
	banks := gameBanks()
	if banks == "" {
		return "", errors.New("DryDock couldn't find No Man's Sky on this PC")
	}
	return filepath.Join(filepath.Dir(banks), "MODS", cameraModName), nil
}

func readCameraMod(dir string) (*cameraMod, error) {
	b, err := os.ReadFile(filepath.Join(dir, cameraManifest))
	if err != nil {
		return nil, err
	}
	var m cameraMod
	if err := json.Unmarshal(b, &m); err != nil {
		return nil, err
	}
	return &m, nil
}

// the camera globals' path in the archives
func cameraGlobalsPath() string {
	for _, f := range allGameFiles() {
		if n := normGamePath(f); strings.HasSuffix(n, "gccameraglobals.global.mbin") {
			return n
		}
	}
	return ""
}

type camFile struct{ b []byte }

func (c camFile) f(p int) float64 {
	return float64(math.Float32frombits(binary.LittleEndian.Uint32(c.b[camData+p:])))
}
func (c camFile) set(p int, v float64) {
	binary.LittleEndian.PutUint32(c.b[camData+p:], math.Float32bits(float32(v)))
}

// a number the layout says is a sensible float: anything else means the file isn't laid out as expected
func sane(v float64) bool { return !math.IsNaN(v) && !math.IsInf(v, 0) && math.Abs(v) < 1e7 }

// angles may be stored in degrees or radians: keep the unit the file uses
func camAngle(cur, deg float64) float64 {
	if math.Abs(cur) > 2*math.Pi+0.01 {
		return deg
	}
	return deg * math.Pi / 180
}

// each follow camera starts with its name (NMSString0x10): printable, or empty
func followNameOK(c camFile, p int) bool {
	for _, ch := range c.b[camData+p : camData+p+0x10] {
		if ch == 0 {
			break
		}
		if ch < 0x20 || ch > 0x7E {
			return false
		}
	}
	return true
}

// patchCameraGlobals returns the file with the choices made; an error when it isn't the layout this knows
func patchCameraGlobals(b []byte, ch cameraChoice) ([]byte, error) {
	if _, err := openMbin(b, cameraGlobalsGUID, "The game's camera settings"); err != nil {
		return nil, err
	}
	if len(b) < camData+0x5110 {
		return nil, errors.New("the game's camera settings are shorter than this layout")
	}
	c := camFile{append([]byte(nil), b...)}
	all := append(append(footCams(), shipCams...), followCams...)
	for _, p := range all {
		if !followNameOK(c, p) {
			return nil, errors.New("the game's camera settings aren't laid out as expected")
		}
		for _, f := range []int{cfHorizRotMaxFrame, cfVertRotationSpeed, cfBackMaxDistance, cfBackMinDistance, cfLookStickLimit, cfOffsetX, cfVelocityAnticipate, cfVertRotationMax, cfVertRotationMin, cfUpMaxDistance, cfUpMinDistance} {
			if !sane(c.f(p + f)) {
				return nil, errors.New("the game's camera settings aren't laid out as expected")
			}
		}
	}
	for _, f := range []int{cgBuildingModeMaxDistance, cgPhotoModeMaxDistance, cgPhotoModeMaxDistSpace, cgPhotoModeMoveSpeed, cgShipCamLookInterp} {
		if !sane(c.f(f)) {
			return nil, errors.New("the game's camera settings aren't laid out as expected")
		}
	}
	vert := func(p int) {
		ref := c.f(p + cfVertRotationMax)
		if math.Abs(ref) < 1e-6 {
			ref = c.f(p + cfVertRotationMin)
		}
		c.set(p+cfVertRotationMax, camAngle(ref, 85))
		c.set(p+cfVertRotationMin, camAngle(ref, -85))
	}
	if ch.Foot {
		for _, p := range footCams() {
			vert(p)
		}
	}
	if ch.Ship {
		for _, p := range shipCams {
			vert(p)
			c.set(p+cfLookStickLimit, camAngle(c.f(p+cfLookStickLimit), ch.lookDeg()))
		}
	}
	for _, p := range shipCams {
		k := distOf(ch.ShipDist)
		if p == corvetteCam {
			k = corvDistOf(ch.CorvDist)
		}
		if k != 1 {
			for _, f := range []int{cfBackMinDistance, cfBackMaxDistance, cfUpMinDistance, cfUpMaxDistance} {
				c.set(p+f, c.f(p+f)*k)
			}
		}
		if p == corvetteCam { // height and side after the distance, so each slider does only its own thing
			if up := clampTo(ch.CorvUp, -10, 20); math.Abs(up) >= 0.05 {
				for _, f := range []int{cfUpMinDistance, cfUpMaxDistance} {
					c.set(p+f, c.f(p+f)+up)
				}
			}
			if side := clampTo(ch.CorvSide, -20, 20); math.Abs(side) >= 0.05 {
				c.set(p+cfOffsetX, c.f(p+cfOffsetX)+side)
			}
		}
	}
	if ch.Photo {
		c.set(cgPhotoModeMaxDistance, math.Max(c.f(cgPhotoModeMaxDistance), 100000))
		c.set(cgPhotoModeMaxDistSpace, math.Max(c.f(cgPhotoModeMaxDistSpace), 100000))
		c.set(cgPhotoModeMoveSpeed, c.f(cgPhotoModeMoveSpeed)*2)
	}
	if ch.Film {
		c.set(cgBuildingModeMaxDistance, math.Max(c.f(cgBuildingModeMaxDistance), 100000))
	}
	if ch.Follow {
		for _, p := range followCams {
			c.set(p+cfOffsetX, 0)
			c.set(p+cfBackMinDistance, c.f(p+cfBackMinDistance)*1.4)
			c.set(p+cfBackMaxDistance, c.f(p+cfBackMaxDistance)*1.4)
			c.set(p+cfVelocityAnticipate, 0)
		}
	}
	if ch.turning() {
		k := math.Max(0.3, ch.Turn)
		for _, p := range append(footCams(), shipCams...) {
			c.set(p+cfHorizRotMaxFrame, c.f(p+cfHorizRotMaxFrame)*k)
			c.set(p+cfVertRotationSpeed, c.f(p+cfVertRotationSpeed)*k)
		}
		c.set(cgShipCamLookInterp, c.f(cgShipCamLookInterp)*k)
	}
	return c.b, nil
}

func writeCameraMod(ch cameraChoice) (*cameraMod, string, error) {
	dir, err := cameraModDir()
	if err != nil {
		return nil, "", err
	}
	if _, err := os.Stat(dir); err == nil {
		if _, err := readCameraMod(dir); err != nil {
			return nil, dir, errors.New("the folder " + dir + " exists but wasn't made by DryDock, so it's left alone")
		}
	}
	if !ch.any() {
		return nil, dir, os.RemoveAll(dir)
	}
	files := map[string][]byte{}
	if ch.hud() {
		f, err := ch.hudFiles()
		if err != nil {
			return nil, dir, err
		}
		files = f
	}
	if ch.camera() {
		src := cameraGlobalsPath()
		if src == "" {
			return nil, dir, errors.New("DryDock couldn't find the game's camera settings in its files")
		}
		b, err := gameFile(src)
		if err != nil {
			return nil, dir, err
		}
		out, err := patchCameraGlobals(b, ch)
		if err != nil {
			return nil, dir, err
		}
		files[strings.ToUpper(src)] = out
	}
	tmp := dir + ".new"
	os.RemoveAll(tmp)
	m := &cameraMod{By: "Harmonious DryDock", Made: time.Now().Format(time.RFC3339), Stamp: gameStamp(), Choice: ch}
	for rel, out := range files {
		p := filepath.Join(tmp, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			os.RemoveAll(tmp)
			return nil, dir, err
		}
		if err := os.WriteFile(p, out, 0o644); err != nil {
			os.RemoveAll(tmp)
			return nil, dir, err
		}
		m.Files = append(m.Files, rel)
	}
	sort.Strings(m.Files)
	mb, _ := json.MarshalIndent(m, "", "  ")
	if err := os.WriteFile(filepath.Join(tmp, cameraManifest), mb, 0o644); err != nil {
		os.RemoveAll(tmp)
		return nil, dir, err
	}
	os.RemoveAll(dir)
	if err := os.Rename(tmp, dir); err != nil {
		os.RemoveAll(tmp)
		return nil, dir, err
	}
	return m, dir, nil
}

// GET /api/cameramod: {found, folder, running, on, choice, stale}; POST {foot, ship, photo, film, follow} (all off
// removes it); POST ?reveal=1 opens the folder
func handleCameraMod(w http.ResponseWriter, r *http.Request) {
	dir, err := cameraModDir()
	if r.Method == http.MethodGet {
		out := map[string]any{"found": err == nil, "folder": dir, "running": gameRunning()}
		if err == nil {
			if m, e := readCameraMod(dir); e == nil {
				out["on"], out["choice"] = true, m.Choice
				out["stale"] = !sameStamp(m.Stamp, gameStamp())
			}
		}
		writeJSON(w, out)
		return
	}
	if r.Method != http.MethodPost {
		http.Error(w, "use GET or POST", http.StatusMethodNotAllowed)
		return
	}
	if err != nil {
		http.Error(w, err.Error(), http.StatusNotFound)
		return
	}
	if r.URL.Query().Get("reveal") == "1" {
		p := dir
		if _, e := os.Stat(p); e != nil {
			p = filepath.Dir(dir)
		}
		if e := reveal(p); e != nil {
			http.Error(w, e.Error(), http.StatusInternalServerError)
			return
		}
		writeJSON(w, map[string]any{"ok": true})
		return
	}
	var ch cameraChoice
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 6<<20)).Decode(&ch); err != nil {
		http.Error(w, "bad request", http.StatusBadRequest)
		return
	}
	m, dir, err := writeCameraMod(ch)
	if err != nil {
		http.Error(w, err.Error(), http.StatusUnprocessableEntity)
		return
	}
	writeJSON(w, map[string]any{"ok": true, "on": m != nil, "folder": dir, "running": gameRunning()})
}
