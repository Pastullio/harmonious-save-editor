package main

import (
	"encoding/binary"
	"math/rand"
	"time"
)

// A DDS like the traveller's textures after shrinkDDS: 1024x1024 BC7, random blocks (decode cost doesn't depend
// much on content).
func benchDDS(seed int64) []byte {
	w, h := 1024, 1024
	b := make([]byte, 148+(w/4)*(h/4)*16)
	copy(b, "DDS ")
	le := binary.LittleEndian
	le.PutUint32(b[4:], 124)
	le.PutUint32(b[12:], uint32(h))
	le.PutUint32(b[16:], uint32(w))
	copy(b[84:], "DX10")
	le.PutUint32(b[128:], 98)
	r := rand.New(rand.NewSource(seed))
	r.Read(b[148:])
	return b
}

// textureWork: what textureImage does for one texture: decode, then encode for glTF.
func textureWork(n int) time.Duration {
	start := time.Now()
	for i := 0; i < n; i++ {
		img, err := decodeDDS(benchDDS(int64(i)))
		if err != nil {
			panic(err)
		}
		kinds := []string{"diffuse", "masks", "normal"}
		encodeTexture(img, kinds[i%3])
	}
	return time.Since(start)
}

