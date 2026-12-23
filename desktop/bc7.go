package main

// A small BC7 encoder (mode 6 only: one colour line per 4×4 block, 7-bit RGBA endpoints with a shared low bit each,
// 4-bit indices), so the HUD pictures Harmonious Lens swaps in are written the way the game's own are: DX10 header,
// DXGI 98 (BC7_UNORM), two mip levels. Owner 2026-12-23: the uncompressed swap didn't show in the game.

import (
	"encoding/binary"
	"image"
	"math"
)

var bc7Weights4 = [16]int{0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64}

type bc7Bits struct {
	b   [16]byte
	pos int
}

func (w *bc7Bits) put(v uint32, n int) {
	for i := 0; i < n; i++ {
		if v>>uint(i)&1 == 1 {
			w.b[w.pos>>3] |= 1 << uint(w.pos&7)
		}
		w.pos++
	}
}

// lineEnds: the two ends of the pixels' colours along their main direction, over channels ch, each pixel weighted
func lineEnds(px *[16][4]byte, ch []int, wt *[16]float64) (e0, e1 [4]float64) {
	var mean [4]float64
	tw := 0.0
	for i, p := range px {
		for _, c := range ch {
			mean[c] += float64(p[c]) * wt[i]
		}
		tw += wt[i]
	}
	if tw == 0 {
		return
	}
	for _, c := range ch {
		mean[c] /= tw
	}
	// main direction by power iteration on the weighted covariance
	var cov [4][4]float64
	for i, p := range px {
		for _, a := range ch {
			for _, b := range ch {
				cov[a][b] += wt[i] * (float64(p[a]) - mean[a]) * (float64(p[b]) - mean[b])
			}
		}
	}
	d := [4]float64{1, 1, 1, 1}
	for it := 0; it < 12; it++ {
		var n [4]float64
		l := 0.0
		for _, a := range ch {
			for _, b := range ch {
				n[a] += cov[a][b] * d[b]
			}
			l += n[a] * n[a]
		}
		if l == 0 {
			return mean, mean
		}
		l = math.Sqrt(l)
		for _, a := range ch {
			d[a] = n[a] / l
		}
	}
	tmin, tmax := math.Inf(1), math.Inf(-1)
	for i, p := range px {
		if wt[i] == 0 {
			continue
		}
		t := 0.0
		for _, c := range ch {
			t += (float64(p[c]) - mean[c]) * d[c]
		}
		tmin, tmax = math.Min(tmin, t), math.Max(tmax, t)
	}
	for _, c := range ch {
		e0[c] = mean[c] + tmin*d[c]
		e1[c] = mean[c] + tmax*d[c]
	}
	return
}

// pixErr: how far a decoded pixel is from the picture; colour counts by how see-through it is
func pixErr(p [4]byte, q [4]int) float64 {
	a := math.Max(float64(p[3]), float64(q[3])) / 255
	e := 0.0
	for c := 0; c < 3; c++ {
		k := float64(int(p[c]) - q[c])
		e += k * k * a
	}
	k := float64(int(p[3]) - q[3])
	return e + k*k
}

func clamp255(v float64) float64 { return math.Max(0, math.Min(255, v)) }

// mode 6: one RGBA line, 7-bit endpoints with a shared low bit each, 4-bit indices
func bc7Mode6(px *[16][4]byte) ([16]byte, float64) {
	var wt [16]float64
	for i := range wt {
		wt[i] = 1
	}
	e0, e1 := lineEnds(px, []int{0, 1, 2, 3}, &wt)
	q := func(e [4]float64) (c7 [4]uint32, p uint32) {
		best := math.Inf(1)
		for pb := uint32(0); pb < 2; pb++ {
			var t [4]uint32
			err := 0.0
			for c := 0; c < 4; c++ {
				v := math.Max(0, math.Min(127, math.Round((clamp255(e[c])-float64(pb))/2)))
				t[c] = uint32(v)
				diff := float64(t[c]<<1|pb) - e[c]
				err += diff * diff
			}
			if err < best {
				best, c7, p = err, t, pb
			}
		}
		return
	}
	a7, ap := q(e0)
	b7, bp := q(e1)
	var pal [16][4]int
	for i, w := range bc7Weights4 {
		for c := 0; c < 4; c++ {
			pal[i][c] = ((64-w)*int(a7[c]<<1|ap) + w*int(b7[c]<<1|bp) + 32) >> 6
		}
	}
	var idx [16]uint32
	total := 0.0
	for i, p := range px {
		best := math.Inf(1)
		for j := range pal {
			if e := pixErr(p, pal[j]); e < best {
				best, idx[i] = e, uint32(j)
			}
		}
		total += best
	}
	if idx[0] >= 8 { // the first index has no top bit: swap the ends
		a7, b7 = b7, a7
		ap, bp = bp, ap
		for i := range idx {
			idx[i] = 15 - idx[i]
		}
	}
	var w bc7Bits
	w.put(1<<6, 7)
	for c := 0; c < 4; c++ {
		w.put(a7[c], 7)
		w.put(b7[c], 7)
	}
	w.put(ap, 1)
	w.put(bp, 1)
	w.put(idx[0], 3)
	for i := 1; i < 16; i++ {
		w.put(idx[i], 4)
	}
	return w.b, total
}

var bc7Weights2 = [4]int{0, 21, 43, 64}

// mode 5: an RGB line (7-bit ends, 2-bit indices) and a separate alpha line (8-bit ends, 2-bit indices), which suits
// white shapes with a soft dark rim on a clear background, whose colours don't lie on one RGBA line
func bc7Mode5(px *[16][4]byte) ([16]byte, float64) {
	var wt [16]float64
	for i, p := range px {
		wt[i] = float64(p[3]) / 255
	}
	c0, c1 := lineEnds(px, []int{0, 1, 2}, &wt)
	var ones [16]float64
	for i := range ones {
		ones[i] = 1
	}
	a0, a1 := lineEnds(px, []int{3}, &ones)
	var ca, cb [3]uint32
	for c := 0; c < 3; c++ {
		ca[c] = uint32(math.Max(0, math.Min(127, math.Round(clamp255(c0[c])/2))))
		cb[c] = uint32(math.Max(0, math.Min(127, math.Round(clamp255(c1[c])/2))))
	}
	aa, ab := uint32(math.Round(clamp255(a0[3]))), uint32(math.Round(clamp255(a1[3])))
	exp := func(v uint32) int { return int(v<<1 | v>>6) }
	var cpal [4][3]int
	var apal [4]int
	for i, w := range bc7Weights2 {
		for c := 0; c < 3; c++ {
			cpal[i][c] = ((64-w)*exp(ca[c]) + w*exp(cb[c]) + 32) >> 6
		}
		apal[i] = ((64-w)*int(aa) + w*int(ab) + 32) >> 6
	}
	var ci, ai [16]uint32
	total := 0.0
	for i, p := range px {
		bestA := math.Inf(1)
		for j := range apal {
			k := float64(int(p[3]) - apal[j])
			if k*k < bestA {
				bestA, ai[i] = k*k, uint32(j)
			}
		}
		qa := apal[ai[i]]
		bestC := math.Inf(1)
		for j := range cpal {
			if e := pixErr(p, [4]int{cpal[j][0], cpal[j][1], cpal[j][2], qa}); e < bestC {
				bestC, ci[i] = e, uint32(j)
			}
		}
		total += bestC
	}
	if ci[0] >= 2 {
		ca, cb = cb, ca
		for i := range ci {
			ci[i] = 3 - ci[i]
		}
	}
	if ai[0] >= 2 {
		aa, ab = ab, aa
		for i := range ai {
			ai[i] = 3 - ai[i]
		}
	}
	var w bc7Bits
	w.put(1<<5, 6) // mode 5
	w.put(0, 2)    // no channel rotation
	for c := 0; c < 3; c++ {
		w.put(ca[c], 7)
		w.put(cb[c], 7)
	}
	w.put(aa, 8)
	w.put(ab, 8)
	w.put(ci[0], 1)
	for i := 1; i < 16; i++ {
		w.put(ci[i], 2)
	}
	w.put(ai[0], 1)
	for i := 1; i < 16; i++ {
		w.put(ai[i], 2)
	}
	return w.b, total
}

// encodeBC7Block: px is 16 RGBA pixels in row order; whichever mode comes closer
func encodeBC7Block(px *[16][4]byte) [16]byte {
	b6, e6 := bc7Mode6(px)
	b5, e5 := bc7Mode5(px)
	if e5 < e6 {
		return b5
	}
	return b6
}

func bc7Level(img *image.NRGBA) []byte {
	s := img.Bounds().Dx()
	out := make([]byte, 0, s*s)
	for by := 0; by < s; by += 4 {
		for bx := 0; bx < s; bx += 4 {
			var px [16][4]byte
			for y := 0; y < 4; y++ {
				for x := 0; x < 4; x++ {
					if bx+x < s && by+y < s {
						o := img.PixOffset(bx+x, by+y)
						copy(px[y*4+x][:], img.Pix[o:o+4])
					}
				}
			}
			b := encodeBC7Block(&px)
			out = append(out, b[:]...)
		}
	}
	return out
}

// mipHalf: the next mip level, a 2×2 average weighted by alpha so clear pixels don't darken the edges
func mipHalf(img *image.NRGBA) *image.NRGBA {
	s := img.Bounds().Dx() / 2
	out := image.NewNRGBA(image.Rect(0, 0, s, s))
	for y := 0; y < s; y++ {
		for x := 0; x < s; x++ {
			var sum [4]float64
			for _, o := range [][2]int{{0, 0}, {1, 0}, {0, 1}, {1, 1}} {
				p := img.Pix[img.PixOffset(x*2+o[0], y*2+o[1]):]
				a := float64(p[3])
				for c := 0; c < 3; c++ {
					sum[c] += float64(p[c]) * a
				}
				sum[3] += a
			}
			q := out.Pix[out.PixOffset(x, y):]
			if sum[3] > 0 {
				for c := 0; c < 3; c++ {
					q[c] = uint8(math.Round(sum[c] / sum[3]))
				}
			}
			q[3] = uint8(math.Round(sum[3] / 4))
		}
	}
	return out
}

// ddsBC7: an s×s picture as the game's own HUD pictures are stored (BC7, DX10 header, two mip levels)
func ddsBC7(img image.Image, s int) []byte {
	src := fitSquare(img, s)
	h := make([]byte, 148)
	copy(h, "DDS ")
	le := binary.LittleEndian
	le.PutUint32(h[4:], 124)
	le.PutUint32(h[8:], 0x21007) // caps, height, width, pixel format, mip count
	le.PutUint32(h[12:], uint32(s))
	le.PutUint32(h[16:], uint32(s))
	le.PutUint32(h[28:], 2)
	// the reserved words as the game's own files have them (the texture tool's marks)
	copy(h[52:], []byte{1, 0, 0, 0, 0xff, 0xff, 0xff, 0xff, 'U', 'V', 'E', 'R', 0, 0, 0, 0, 'N', 'V', 'T', 'T', 0, 1, 2, 0})
	le.PutUint32(h[76:], 32)
	le.PutUint32(h[80:], 4) // four-cc
	copy(h[84:], "DX10")
	le.PutUint32(h[108:], 0x401008) // complex, texture, mipmap
	le.PutUint32(h[128:], 98)       // BC7_UNORM
	le.PutUint32(h[132:], 3)        // 2D
	le.PutUint32(h[140:], 1)        // array size
	out := append(h, bc7Level(src)...)
	return append(out, bc7Level(mipHalf(src))...)
}
