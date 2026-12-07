//go:build js

package main

// The browser build (WebAssembly; owner 2026-12-06: "options if they don't want to use DryDock"): the same model
// builder, reading the game's archives from files the person picks on the website, with nothing uploaded. The page
// calls the functions below; each returns a Promise, as reading a File in the browser can't block the page.

import (
	"errors"
	"fmt"
	"io"
	"strings"
	"syscall/js"
	"time"
)

// jsFile reads a browser File (the person's own game archive) by slices
type jsFile struct {
	f    js.Value
	size int64
	pos  int64
}

func await(p js.Value) (js.Value, error) {
	ok, bad := make(chan js.Value, 1), make(chan js.Value, 1)
	then := js.FuncOf(func(this js.Value, a []js.Value) any { ok <- a[0]; return nil })
	catch := js.FuncOf(func(this js.Value, a []js.Value) any { bad <- a[0]; return nil })
	defer then.Release()
	defer catch.Release()
	p.Call("then", then).Call("catch", catch)
	select {
	case v := <-ok:
		return v, nil
	case e := <-bad:
		return js.Undefined(), errors.New(e.Call("toString").String())
	}
}

func (j *jsFile) ReadAt(b []byte, off int64) (int, error) {
	if off >= j.size {
		return 0, io.EOF
	}
	end := off + int64(len(b))
	if end > j.size {
		end = j.size
	}
	buf, err := await(j.f.Call("slice", off, end).Call("arrayBuffer"))
	if err != nil {
		return 0, err
	}
	n := js.CopyBytesToGo(b, js.Global().Get("Uint8Array").New(buf))
	if n < len(b) {
		return n, io.EOF
	}
	return n, nil
}

func (j *jsFile) Read(b []byte) (int, error) {
	n, err := j.ReadAt(b, j.pos)
	j.pos += int64(n)
	return n, err
}

func (j *jsFile) Close() error { return nil }

// promise runs fn off the page's thread and settles a Promise with its answer
func promise(fn func() (any, error)) js.Value {
	return js.Global().Get("Promise").New(js.FuncOf(func(this js.Value, a []js.Value) any {
		resolve, reject := a[0], a[1]
		go func() {
			v, err := fn()
			if err != nil {
				reject.Invoke(js.Global().Get("Error").New(err.Error()))
				return
			}
			resolve.Invoke(v)
		}()
		return nil
	}))
}

func bytesToJS(b []byte) js.Value {
	u := js.Global().Get("Uint8Array").New(len(b))
	js.CopyBytesToJS(u, b)
	return u
}

func init() {
	wasmMain = func() { select {} }
	g := js.Global()
	// hseOpenPaks(files): the game's .pak files the person picked -> {paks, files, ms}
	g.Set("hseOpenPaks", js.FuncOf(func(this js.Value, a []js.Value) any {
		list := a[0]
		return promise(func() (any, error) {
			start := time.Now()
			var paks []*hgpak
			total := 0
			for i := 0; i < list.Length(); i++ {
				f := list.Index(i)
				if !strings.HasSuffix(strings.ToLower(f.Get("name").String()), ".pak") {
					continue
				}
				p, err := openPakReader(&jsFile{f: f, size: int64(f.Get("size").Float())}, f.Get("name").String())
				if err != nil {
					continue
				}
				paks = append(paks, p)
				total += len(p.files)
			}
			if len(paks) == 0 {
				return nil, errors.New("none of those files is one of the game's archives (.pak)")
			}
			gameMu.Lock()
			browserPaks = paks
			gameMu.Unlock()
			return map[string]any{"paks": len(paks), "files": total, "ms": time.Since(start).Milliseconds()}, nil
		})
	}))
	// hseRead(path): one game file's bytes (for checking)
	g.Set("hseRead", js.FuncOf(func(this js.Value, a []js.Value) any {
		p := a[0].String()
		return promise(func() (any, error) {
			b, err := gameFile(p)
			if err != nil {
				return nil, err
			}
			return bytesToJS(b), nil
		})
	}))
	// hseScene(path): how many nodes a scene has (for checking the scene reader)
	g.Set("hseScene", js.FuncOf(func(this js.Value, a []js.Value) any {
		p := a[0].String()
		return promise(func() (any, error) {
			root, err := loadScene(p)
			if err != nil {
				return nil, err
			}
			n := 0
			var walk func(*sceneNode)
			walk = func(s *sceneNode) {
				n++
				for _, c := range s.Kids {
					walk(c)
				}
			}
			walk(root)
			return n, nil
		})
	}))
	// hseTraveller(groups, name, look, textures): the traveller as a rigged .glb, as DryDock's Export for Blender
	g.Set("hseTraveller", js.FuncOf(func(this js.Value, a []js.Value) any {
		groups := strings.Split(a[0].String(), ",")
		name, look, textures := a[1].String(), a[2].String(), a[3].Bool()
		return promise(func() (any, error) {
			names, missing, err := travellerNames(groups)
			if err != nil {
				return nil, err
			}
			if len(missing) > 0 {
				fmt.Println("parts not found:", missing)
			}
			glb, err := travellerGLB(names, name, textures, parseLook(look))
			if err != nil {
				return nil, err
			}
			return bytesToJS(glb), nil
		})
	}))
	// hseBench(n): the texture work timing
	g.Set("hseBench", js.FuncOf(func(this js.Value, a []js.Value) any {
		return textureWork(a[0].Int()).Seconds() * 1000
	}))
}
