package main

// Emotes (owner 2026-12-22: "get access to all of those animations - add them to DryDock - let the user pick and
// choose which they want to add to the game - create a mod"). The player's skeleton carries 537 animations (the anim
// component list), but the Gestures menu offers only the 32 the game's emote list names. DryDock reads the list and
// each animation from this PC's own game (nothing bundled), plays them on the traveller in the page, and writes a
// data-only mod: the game's emote list with the picked animations added as gestures, their names in a LocTable.MXML
// and, when the page sends one, a picture of the pose as the menu icon. Every added emote names an animation the stock
// player rig already has, so other players' games can play it too (not yet seen in the game).
//
// Files and layouts (checked 2026-12-22 on the owner's files from the emote developer zip):
//   - models/common/player/playercharacter/anims/character.animcomponent.data.mbin (template 0x002BFB539E94D205):
//     the Idle animation inline at 0x20, then the Anims list at 0x168; each TkAnimationData is 0x128 bytes, name at
//     0x50 (0x10), file at 0x70 (a variable-length string).
//   - <name>.anim.mbin (template 0xA2744D2D181CDEC5): still rotations (u16, 3 per quaternion) at 0x20, still scales
//     (float4) at 0x30, still translations (float4) at 0x40, frames at 0x50 (0x30 each: rotations, scales,
//     translations, the animated ones), nodes at 0x60 (0x20 each: name as a variable-length string, then rotation,
//     scale and translation indices; an index below the frame's count is animated, else the still list at index minus
//     that count), frame and node counts at 0x70. A quaternion is three 15-bit values ((u & 0x7FFF) - 0x3FFF) /
//     0x3FFF / √2; the top bits of the first two say which component was dropped (the largest, rebuilt from the
//     others), counted from w backwards in x, y, z, w order. Node names are player01_<joint>SHJnt. Checked: the idle's
//     first frame puts the traveller's torso joints within 2 cm of the skeleton's rest pose.
//   - metadata/ui/emotemenu.mbin (GcPlayerEmoteList 0xE491B119DF06F47E): a HashMap at 0x20 {offset, count, log2 of
//     the table size}, the table (zeros between the markers D7D7D7D7 at 0x50 and EBEBEBEB just before the entries,
//     8 bytes a slot; the game fills it in), entries of 0x1C0 (ChatText 0xB0, Title 0xF0, Icon 0x110, AnimationName
//     0x140, EmoteID 0x150, GekAnimationName 0x160, LinkedSpecialID 0x180, LoopAnimUntilMove 0x190, RidingAnimation
//     0x1A0, flags 0x1B8-0x1BD: AvailableUnderwater, ChatUsesPrefix, CloseMenuOnSelect, IsPetCommand, MoveToCancel,
//     NeverShowInMenu), then the strings the entries point at. The table is the smallest power of two above the count.

import (
	"bytes"
	"crypto/sha1"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"html"
	"image"
	"image/draw"
	_ "image/png"
	"math"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"
)

const (
	animComponentFile = "models/common/player/playercharacter/anims/character.animcomponent.data.mbin"
	emoteMenuFile     = "metadata/ui/emotemenu.mbin"
	animComponentGUID = 0x002BFB539E94D205
	animClipGUID      = 0xA2744D2D181CDEC5
	emoteMenuGUID     = 0xE491B119DF06F47E
	emoteModName      = "HarmoniousDryDock_Emotes"
	emoteManifest     = "emotes.json"
	emoteEntrySize    = 0x1C0
	emoteIconSize     = 128
	animFPS           = 30
)

type playerAnim struct {
	Name   string `json:"name"`
	File   string `json:"file"`
	Group  string `json:"group"`
	Frames int    `json:"frames,omitempty"`
}

// parseAnimComponent lists the animations the player's skeleton carries: the idle first, then the rest in the game's order
func parseAnimComponent(raw []byte) ([]playerAnim, error) {
	m, err := openMbin(raw, animComponentGUID, "the player's animation list")
	if err != nil {
		return nil, err
	}
	one := func(e int) (playerAnim, bool) {
		name, file := m.fstr(e+0x50, 0x10), m.vstr(e+0x70)
		if !plainName(name) || !strings.HasSuffix(strings.ToUpper(file), ".ANIM.MBIN") {
			return playerAnim{}, false
		}
		return playerAnim{Name: name, File: normGamePath(file), Group: animGroup(file)}, true
	}
	var out []playerAnim
	if a, ok := one(0x20); ok {
		out = append(out, a)
	}
	a, n := m.list(0x168)
	if n == 0 || n > 5000 || !m.ok(a, n*0x128) {
		return nil, errors.New("the player's animation list has a layout this DryDock doesn't know")
	}
	for i := 0; i < n; i++ {
		if x, ok := one(a + i*0x128); ok {
			out = append(out, x)
		}
	}
	if len(out) < n/2 {
		return nil, errors.New("the player's animation list has a layout this DryDock doesn't know")
	}
	return out, nil
}

// animGroup: the folder under ANIMS/, in words ("Interaction › Sitting › General")
func animGroup(file string) string {
	f := strings.ToLower(strings.ReplaceAll(file, `\`, "/"))
	i := strings.Index(f, "/anims/")
	if i < 0 {
		return "Other"
	}
	parts := strings.Split(f[i+7:], "/")
	if len(parts) < 2 {
		return "Other"
	}
	words := []string{}
	for _, p := range parts[:len(parts)-1] {
		p = strings.ReplaceAll(p, "_", " ")
		if p == "airbourne" {
			p = "airborne"
		}
		if p != "" {
			words = append(words, strings.ToUpper(p[:1])+p[1:])
		}
	}
	return strings.Join(words, " › ")
}

// ------------------------------------------------------------------ one animation

type animTrack struct {
	N string    `json:"n"`
	R []float32 `json:"r"` // 4 numbers (still) or 4 per frame, x y z w
	T []float32 `json:"t"` // 3 numbers (still) or 3 per frame
}

type animClip struct {
	Frames int         `json:"frames"`
	FPS    int         `json:"fps"`
	Nodes  []animTrack `json:"nodes"`
}

var animNodeName = regexp.MustCompile(`^(?:player01_)?(.*?)(?:SHJnt)?$`)

func dequat(a, b, c uint16) [4]float32 {
	drop := int(a>>15)<<1 | int(b>>15)
	v := [3]float64{}
	for i, x := range [3]uint16{a, b, c} {
		v[i] = (float64(x&0x7FFF) - 0x3FFF) / 0x3FFF / math.Sqrt2
	}
	w := math.Sqrt(math.Max(0, 1-v[0]*v[0]-v[1]*v[1]-v[2]*v[2]))
	at := 3 - drop
	var q [4]float32
	k := 0
	for i := 0; i < 4; i++ {
		if i == at {
			q[i] = float32(w)
		} else {
			q[i] = float32(v[k])
			k++
		}
	}
	return q
}

func round4(x float32) float32 { return float32(math.Round(float64(x)*10000) / 10000) }

func parseAnimClip(raw []byte) (*animClip, error) {
	m, err := openMbin(raw, animClipGUID, "an animation")
	if err != nil {
		return nil, err
	}
	sr, nsr := m.list(0x20)
	st, nst := m.list(0x40)
	fr, nf := m.list(0x50)
	nd, nn := m.list(0x60)
	if nf == 0 || nn == 0 || nf > 20000 || nn > 2000 || !m.ok(fr, nf*0x30) || !m.ok(nd, nn*0x20) || !m.ok(sr, nsr*2) || !m.ok(st, nst*16) {
		return nil, errors.New("an animation has a layout this DryDock doesn't know")
	}
	u16 := func(p int) uint16 { return binary.LittleEndian.Uint16(m.d[p:]) }
	type frame struct{ r, t, nr, nt int }
	frames := make([]frame, nf)
	for f := 0; f < nf; f++ {
		e := fr + f*0x30
		ra, rn := m.list(e)
		ta, tn := m.list(e + 0x20)
		if !m.ok(ra, rn*2) || !m.ok(ta, tn*16) {
			return nil, errors.New("an animation frame is damaged")
		}
		frames[f] = frame{ra, ta, rn / 3, tn}
	}
	still := func(n int) bool { return n >= frames[0].nr }
	clip := &animClip{Frames: nf, FPS: animFPS}
	for i := 0; i < nn; i++ {
		e := nd + i*0x20
		name := animNodeName.FindStringSubmatch(m.vstr(e))[1]
		ri, ti := int(m.i32(e+0x10)), int(m.i32(e+0x18))
		tr := animTrack{N: name}
		rot := func(f, idx int) [4]float32 {
			if idx < frames[f].nr {
				p := frames[f].r + idx*6
				return dequat(u16(p), u16(p+2), u16(p+4))
			}
			p := sr + (idx-frames[f].nr)*6
			if !m.ok(p, 6) {
				return [4]float32{0, 0, 0, 1}
			}
			return dequat(u16(p), u16(p+2), u16(p+4))
		}
		pos := func(f, idx int) [3]float32 {
			p := 0
			if idx < frames[f].nt {
				p = frames[f].t + idx*16
			} else {
				p = st + (idx-frames[f].nt)*16
			}
			return [3]float32{m.f32(p), m.f32(p + 4), m.f32(p + 8)}
		}
		if still(ri) {
			q := rot(0, ri)
			tr.R = []float32{round4(q[0]), round4(q[1]), round4(q[2]), round4(q[3])}
		} else {
			tr.R = make([]float32, 0, nf*4)
			for f := 0; f < nf; f++ {
				q := rot(f, ri)
				tr.R = append(tr.R, round4(q[0]), round4(q[1]), round4(q[2]), round4(q[3]))
			}
		}
		if ti >= frames[0].nt {
			p := pos(0, ti)
			tr.T = []float32{round4(p[0]), round4(p[1]), round4(p[2])}
		} else {
			tr.T = make([]float32, 0, nf*3)
			for f := 0; f < nf; f++ {
				p := pos(f, ti)
				tr.T = append(tr.T, round4(p[0]), round4(p[1]), round4(p[2]))
			}
		}
		clip.Nodes = append(clip.Nodes, tr)
	}
	return clip, nil
}

// ------------------------------------------------------------------ the game's emote list

type stockEmote struct {
	ID    string `json:"id"`
	Anim  string `json:"anim"`
	Title string `json:"title"`
}

type emoteMenu struct {
	raw     []byte
	entries int // where the entries start
	count   int
	strEnd  int // end of the entries
}

func parseEmoteMenu(raw []byte) (*emoteMenu, error) {
	m, err := openMbin(raw, emoteMenuGUID, "the game's emote list")
	if err != nil {
		return nil, err
	}
	a, n := m.list(0x20)
	if n == 0 || n > 4000 || !m.ok(a, n*emoteEntrySize) {
		return nil, errors.New("the game's emote list has a layout this DryDock doesn't know")
	}
	return &emoteMenu{raw: raw, entries: a, count: n, strEnd: a + n*emoteEntrySize}, nil
}

func (em *emoteMenu) stock() []stockEmote {
	m := &mbin{em.raw}
	var out []stockEmote
	for i := 0; i < em.count; i++ {
		e := em.entries + i*emoteEntrySize
		out = append(out, stockEmote{ID: m.fstr(e+0x150, 0x10), Anim: m.fstr(e+0x140, 0x10), Title: m.fstr(e+0xF0, 0x20)})
	}
	return out
}

type emotePick struct {
	Anim  string `json:"anim"`
	Title string `json:"title"`
	Loop  bool   `json:"loop"`
	Icon  string `json:"icon,omitempty"` // data:image/png;base64,… (a picture of the pose)
}

// emoteID: a stable ID for an animation (so a quick bind set in the game survives making the mod again)
func emoteID(anim string) string {
	h := sha1.Sum([]byte(strings.ToUpper(anim)))
	return "HDD_" + strings.ToUpper(hex.EncodeToString(h[:]))[:11]
}

// vstrRefs: where an entry points into the strings after the entries (offset fields, relative to themselves)
func vstrRefs(raw []byte, e, strStart int) [][3]int {
	var out [][3]int
	for p := e; p+12 <= e+emoteEntrySize; p += 8 {
		off := int64(binary.LittleEndian.Uint64(raw[p:]))
		n := int(binary.LittleEndian.Uint32(raw[p+8:]))
		t := int64(p) + off
		if off <= 0 || n <= 0 || n > 4096 || t < int64(strStart) || t+int64(n) > int64(len(raw)) {
			continue
		}
		out = append(out, [3]int{p - e, int(t), n})
	}
	return out
}

func putFixed(b []byte, s string) {
	for i := range b {
		b[i] = 0
	}
	copy(b[:len(b)-1], s)
}

// buildEmoteMenu: the game's list with the picks added after its own entries; icons maps an emote ID to its texture path
func buildEmoteMenu(em *emoteMenu, picks []emotePick, anims map[string]bool, icons map[string]string) ([]byte, []string, error) {
	raw := em.raw
	m := &mbin{raw}
	// the template: the stock wave (a one-shot gesture with an icon), else the first entry
	tpl := em.entries
	for i := 0; i < em.count; i++ {
		if e := em.entries + i*emoteEntrySize; m.fstr(e+0x150, 0x10) == "EMOTE_WAVE" {
			tpl = e
			break
		}
	}
	used := map[string]bool{}
	for _, s := range em.stock() {
		used[s.ID] = true
	}
	type ent struct {
		b    []byte
		strs [][]byte // in the order of refs
		refs []int    // field offsets in the entry
	}
	var all []ent
	take := func(e int) ent {
		x := ent{b: append([]byte(nil), raw[e:e+emoteEntrySize]...)}
		for _, r := range vstrRefs(raw, e, em.strEnd) {
			x.refs = append(x.refs, r[0])
			x.strs = append(x.strs, append([]byte(nil), raw[r[1]:r[1]+r[2]]...))
		}
		return x
	}
	for i := 0; i < em.count; i++ {
		all = append(all, take(em.entries+i*emoteEntrySize))
	}
	var ids []string
	for _, p := range picks {
		anim := strings.ToUpper(strings.TrimSpace(p.Anim))
		if !anims[anim] {
			return nil, nil, fmt.Errorf("%s isn't one of the player's animations", p.Anim)
		}
		id := emoteID(anim)
		if used[id] {
			continue
		}
		used[id] = true
		x := take(tpl)
		b := x.b
		putFixed(b[0xB0:0xF0], "")       // no chat line
		putFixed(b[0xF0:0x110], id+"_N") // title, from LocTable.MXML
		putFixed(b[0x140:0x150], anim)   // the animation, already on every player's skeleton
		putFixed(b[0x150:0x160], id)     // emote ID
		putFixed(b[0x160:0x170], "")     // Gek: the same animation
		putFixed(b[0x170:0x180], "")     // Gek loop
		putFixed(b[0x180:0x190], "")     // nothing to unlock
		putFixed(b[0x190:0x1A0], "")     // loop
		putFixed(b[0x1A0:0x1B0], "")     // riding
		if p.Loop {
			putFixed(b[0x190:0x1A0], anim)
		}
		b[0x1B8], b[0x1B9], b[0x1BA], b[0x1BB], b[0x1BC], b[0x1BD] = 0, 0, 0, 0, 1, 0 // move to cancel, like the gestures FF's mod adds
		if path, ok := icons[id]; ok {
			for k, r := range x.refs {
				if r == 0x110 {
					x.strs[k] = append([]byte(path), 0)
				}
			}
		}
		all = append(all, x)
		ids = append(ids, id)
	}
	n := len(all)
	k := 1
	for 1<<k <= n {
		k++
	}
	if k < 6 {
		k = 6
	}
	start := 0x50 + (1<<k)*8 // entries
	var out bytes.Buffer
	out.Write(raw[:0x20])
	hdr := make([]byte, start-0x20)
	binary.LittleEndian.PutUint64(hdr[0:], uint64(start-0x20))
	binary.LittleEndian.PutUint32(hdr[8:], uint32(n))
	binary.LittleEndian.PutUint32(hdr[12:], uint32(k))
	copy(hdr[0x30:], []byte{0xD7, 0xD7, 0xD7, 0xD7})
	copy(hdr[len(hdr)-4:], []byte{0xEB, 0xEB, 0xEB, 0xEB})
	out.Write(hdr)
	body := make([]byte, n*emoteEntrySize)
	for i, x := range all {
		copy(body[i*emoteEntrySize:], x.b)
	}
	strBase := start + len(body)
	var strs bytes.Buffer
	for i, x := range all {
		for j, r := range x.refs {
			p := i*emoteEntrySize + r
			t := strBase + strs.Len()
			binary.LittleEndian.PutUint64(body[p:], uint64(int64(t)-int64(start+p)))
			binary.LittleEndian.PutUint32(body[p+8:], uint32(len(x.strs[j])))
			strs.Write(x.strs[j])
		}
	}
	out.Write(body)
	out.Write(strs.Bytes())
	return out.Bytes(), ids, nil
}

// ------------------------------------------------------------------ icons and names

// ddsRGBA: an uncompressed 32-bit DDS (no mipmaps) of a picture, sized to emoteIconSize square
func ddsRGBA(img image.Image) []byte { return ddsRGBAAt(img, emoteIconSize) }

// ddsRGBAAt: the picture as an s×s uncompressed BGRA DDS, no mipmaps (the game showed the emote icons made this way)
func ddsRGBAAt(img image.Image, s int) []byte {
	dst := fitSquare(img, s)
	return ddsRGBAOf(dst, s)
}

// fitSquare: the picture in an s×s square (as is when it already fits, else nearest, centred)
func fitSquare(img image.Image, s int) *image.NRGBA {
	dst := image.NewNRGBA(image.Rect(0, 0, s, s))
	b := img.Bounds()
	if b.Dx() == s && b.Dy() == s {
		draw.Draw(dst, dst.Bounds(), img, b.Min, draw.Src)
	} else { // nearest, centred
		k := math.Max(float64(b.Dx()), float64(b.Dy())) / float64(s)
		ox, oy := (float64(s)-float64(b.Dx())/k)/2, (float64(s)-float64(b.Dy())/k)/2
		for y := 0; y < s; y++ {
			for x := 0; x < s; x++ {
				sx, sy := int((float64(x)-ox)*k), int((float64(y)-oy)*k)
				if sx >= 0 && sy >= 0 && sx < b.Dx() && sy < b.Dy() {
					dst.Set(x, y, img.At(b.Min.X+sx, b.Min.Y+sy))
				}
			}
		}
	}
	return dst
}

func ddsRGBAOf(dst *image.NRGBA, s int) []byte {
	h := make([]byte, 128)
	copy(h, "DDS ")
	le := binary.LittleEndian
	le.PutUint32(h[4:], 124)
	le.PutUint32(h[8:], 0x100F) // caps, height, width, pitch, pixel format
	le.PutUint32(h[12:], uint32(s))
	le.PutUint32(h[16:], uint32(s))
	le.PutUint32(h[20:], uint32(s*4))
	le.PutUint32(h[76:], 32)
	le.PutUint32(h[80:], 0x41) // RGB + alpha
	le.PutUint32(h[88:], 32)
	le.PutUint32(h[92:], 0x00FF0000)
	le.PutUint32(h[96:], 0x0000FF00)
	le.PutUint32(h[100:], 0x000000FF)
	le.PutUint32(h[104:], 0xFF000000)
	le.PutUint32(h[108:], 0x1000)
	px := make([]byte, s*s*4)
	for i := 0; i < s*s; i++ {
		c := dst.Pix[i*4 : i*4+4]
		px[i*4], px[i*4+1], px[i*4+2], px[i*4+3] = c[2], c[1], c[0], c[3]
	}
	return append(h, px...)
}

func decodeDataPNG(s string) (image.Image, error) {
	const pre = "data:image/png;base64,"
	if !strings.HasPrefix(s, pre) || len(s) > 4<<20 {
		return nil, errors.New("not a PNG picture")
	}
	b, err := base64.StdEncoding.DecodeString(s[len(pre):])
	if err != nil {
		return nil, err
	}
	img, _, err := image.Decode(bytes.NewReader(b))
	return img, err
}

func locTableXML(titles map[string]string) []byte {
	ids := make([]string, 0, len(titles))
	for id := range titles {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	var b strings.Builder
	b.WriteString("<?xml version=\"1.0\" encoding=\"utf-8\"?>\n<Data template=\"cTkLocalisationTable\">\n\t<Property name=\"Table\">\n")
	for _, id := range ids {
		k, v := html.EscapeString(id), html.EscapeString(titles[id])
		fmt.Fprintf(&b, "\t\t<Property name=\"Table\" value=\"TkLocalisationEntry\" _id=\"%s\">\n\t\t\t<Property name=\"Id\" value=\"%s\" />\n\t\t\t<Property name=\"English\" value=\"%s\" />\n\t\t\t<Property name=\"USEnglish\" value=\"%s\" />\n\t\t</Property>\n", k, k, v, v)
	}
	b.WriteString("\t</Property>\n</Data>\n")
	return []byte(b.String())
}

// ------------------------------------------------------------------ the mod

type emoteMod struct {
	By    string            `json:"by"`
	Made  string            `json:"made"`
	Stamp map[string]string `json:"stamp"`
	Picks []emotePick       `json:"picks"` // icons left out
	IDs   []string          `json:"ids"`
	Files []string          `json:"files"`
}

func emoteModDir() (string, error) {
	banks := gameBanks()
	if banks == "" {
		return "", errors.New("DryDock couldn't find No Man's Sky on this PC")
	}
	return filepath.Join(filepath.Dir(banks), "MODS", emoteModName), nil
}

func readEmoteMod(dir string) (*emoteMod, error) {
	b, err := os.ReadFile(filepath.Join(dir, emoteManifest))
	if err != nil {
		return nil, err
	}
	var m emoteMod
	if err := json.Unmarshal(b, &m); err != nil {
		return nil, err
	}
	return &m, nil
}

var emoteMu sync.Mutex

func playerAnimSet() (map[string]bool, error) {
	raw, err := gameFile(animComponentFile)
	if err != nil {
		return nil, errors.New("the player's animation list wasn't found in the game files")
	}
	list, err := parseAnimComponent(raw)
	if err != nil {
		return nil, err
	}
	set := map[string]bool{}
	for _, a := range list {
		set[strings.ToUpper(a.Name)] = true
	}
	return set, nil
}

func writeEmoteMod(picks []emotePick) (*emoteMod, string, error) {
	emoteMu.Lock()
	defer emoteMu.Unlock()
	dir, err := emoteModDir()
	if err != nil {
		return nil, "", err
	}
	if _, err := os.Stat(dir); err == nil {
		if _, err := readEmoteMod(dir); err != nil {
			return nil, dir, errors.New("the folder " + dir + " exists but wasn't made by DryDock, so it's left alone")
		}
	}
	if len(picks) == 0 {
		return nil, dir, os.RemoveAll(dir)
	}
	if len(picks) > 600 {
		return nil, dir, errors.New("that's more emotes than the game's menu can take")
	}
	raw, err := gameFile(emoteMenuFile)
	if err != nil {
		return nil, dir, errors.New("the game's emote list wasn't found in the game files")
	}
	em, err := parseEmoteMenu(raw)
	if err != nil {
		return nil, dir, err
	}
	anims, err := playerAnimSet()
	if err != nil {
		return nil, dir, err
	}
	tmp := dir + ".new"
	os.RemoveAll(tmp)
	write := func(rel string, b []byte) error {
		p := filepath.Join(tmp, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			return err
		}
		return os.WriteFile(p, b, 0o644)
	}
	m := &emoteMod{By: "Harmonious DryDock", Made: time.Now().Format(time.RFC3339), Stamp: gameStamp()}
	icons, titles := map[string]string{}, map[string]string{}
	for i := range picks {
		p := &picks[i]
		p.Anim = strings.ToUpper(strings.TrimSpace(p.Anim))
		id := emoteID(p.Anim)
		t := strings.TrimSpace(p.Title)
		if t == "" {
			t = p.Anim
		}
		if len([]rune(t)) > 40 {
			t = string([]rune(t)[:40])
		}
		titles[id+"_N"] = t
		p.Title = t
		if p.Icon != "" {
			if img, err := decodeDataPNG(p.Icon); err == nil {
				rel := "TEXTURES/UI/FRONTEND/ICONS/HARMONIOUSDRYDOCK/" + id + ".DDS"
				if err := write(rel, ddsRGBA(img)); err != nil {
					os.RemoveAll(tmp)
					return nil, dir, err
				}
				icons[id] = rel
				m.Files = append(m.Files, rel)
			}
		}
	}
	menu, ids, err := buildEmoteMenu(em, picks, anims, icons)
	if err != nil {
		os.RemoveAll(tmp)
		return nil, dir, err
	}
	if err := write("METADATA/UI/EMOTEMENU.MBIN", menu); err != nil {
		os.RemoveAll(tmp)
		return nil, dir, err
	}
	if err := write("LocTable.MXML", locTableXML(titles)); err != nil {
		os.RemoveAll(tmp)
		return nil, dir, err
	}
	m.Files = append(m.Files, "METADATA/UI/EMOTEMENU.MBIN", "LocTable.MXML")
	sort.Strings(m.Files)
	m.IDs = ids
	for _, p := range picks {
		p.Icon = ""
		m.Picks = append(m.Picks, p)
	}
	mb, _ := json.MarshalIndent(m, "", "  ")
	if err := os.WriteFile(filepath.Join(tmp, emoteManifest), mb, 0o644); err != nil {
		os.RemoveAll(tmp)
		return nil, dir, err
	}
	if err := os.RemoveAll(dir); err != nil {
		os.RemoveAll(tmp)
		return nil, dir, err
	}
	if err := os.Rename(tmp, dir); err != nil {
		os.RemoveAll(tmp)
		return nil, dir, err
	}
	return m, dir, nil
}

// ------------------------------------------------------------------ API

var (
	animListMu    sync.Mutex
	animListCache []playerAnim
	animListStamp string
	clipCache     = map[string][]byte{}
	clipOrder     []string
)

func stampKey(s map[string]string) string {
	b, _ := json.Marshal(s)
	return string(b)
}

// GET /api/emotes: the player's animations (with frame counts), the game's own gestures, and the mod as it is
func handleEmotes(w http.ResponseWriter, r *http.Request) {
	if r.Method == http.MethodPost {
		if r.URL.Query().Get("reveal") == "1" {
			if dir, err := emoteModDir(); err == nil {
				os.MkdirAll(dir, 0o755)
				_ = revealFile(dir)
			}
			writeJSON(w, map[string]any{"ok": true})
			return
		}
		var v struct {
			Picks []emotePick `json:"picks"`
		}
		if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 64<<20)).Decode(&v); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		m, dir, err := writeEmoteMod(v.Picks)
		if err != nil {
			http.Error(w, err.Error(), http.StatusConflict)
			return
		}
		writeJSON(w, map[string]any{"on": m != nil, "mod": m, "folder": dir, "running": gameRunning()})
		return
	}
	stamp := gameStamp()
	key := stampKey(stamp)
	animListMu.Lock()
	list := animListCache
	if animListStamp != key || list == nil {
		list = nil
		if raw, err := gameFile(animComponentFile); err == nil {
			if l, err := parseAnimComponent(raw); err == nil {
				for i := range l {
					if b, err := gameFile(l[i].File); err == nil {
						if m, err := openMbin(b, animClipGUID, ""); err == nil {
							if _, n := m.list(0x50); n > 0 {
								l[i].Frames = n
							}
						}
					}
				}
				list = l
			}
		}
		animListCache, animListStamp = list, key
	}
	animListMu.Unlock()
	out := map[string]any{"anims": list, "found": gameBanks() != "", "fps": animFPS}
	if raw, err := gameFile(emoteMenuFile); err == nil {
		if em, err := parseEmoteMenu(raw); err == nil {
			out["stock"] = em.stock()
		}
	}
	if dir, err := emoteModDir(); err == nil {
		out["folder"] = dir
		if m, err := readEmoteMod(dir); err == nil {
			out["mod"] = m
			out["on"] = true
			out["stale"] = !sameStamp(m.Stamp, stamp)
		}
	}
	if list == nil {
		out["error"] = "DryDock couldn't read the player's animations from the game files"
	}
	writeJSON(w, out)
}

// GET /api/emotes/clip?name=: one animation as local rotations and positions per joint
func handleEmoteClip(w http.ResponseWriter, r *http.Request) {
	name := strings.ToUpper(r.URL.Query().Get("name"))
	animListMu.Lock()
	if b, ok := clipCache[name]; ok {
		animListMu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		w.Write(b)
		return
	}
	animListMu.Unlock()
	raw, err := gameFile(animComponentFile)
	if err != nil {
		http.Error(w, "the player's animation list wasn't found", http.StatusNotFound)
		return
	}
	list, err := parseAnimComponent(raw)
	if err != nil {
		http.Error(w, err.Error(), http.StatusConflict)
		return
	}
	file := ""
	for _, a := range list {
		if strings.EqualFold(a.Name, name) {
			file = a.File
			break
		}
	}
	if file == "" {
		http.Error(w, "no such animation", http.StatusNotFound)
		return
	}
	b, err := gameFile(file)
	if err != nil {
		http.Error(w, err.Error(), http.StatusNotFound)
		return
	}
	clip, err := parseAnimClip(b)
	if err != nil {
		http.Error(w, err.Error(), http.StatusConflict)
		return
	}
	js, _ := json.Marshal(clip)
	animListMu.Lock()
	clipCache[name] = js
	clipOrder = append(clipOrder, name)
	for len(clipOrder) > 40 {
		delete(clipCache, clipOrder[0])
		clipOrder = clipOrder[1:]
	}
	animListMu.Unlock()
	w.Header().Set("Content-Type", "application/json")
	w.Write(js)
}
