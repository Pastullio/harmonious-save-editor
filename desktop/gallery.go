package main

// The traveller gallery (owner 2026-12-06; the site is service/gallery): Traveller › Share › Post to the gallery sends
// the share code and DryDock's picture of the traveller through here, so the page needn't reach another site itself.
// The gallery sees the person's own address (rate limits count per person), and DryDock keeps nothing.

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"
)

// where the gallery runs; settings.json "galleryService" or HSE_GALLERY_URL point elsewhere
const defaultGalleryService = "https://harmonious-travellers.netlify.app"

func galleryService() string {
	if u := os.Getenv("HSE_GALLERY_URL"); u != "" {
		return strings.TrimRight(u, "/")
	}
	renderMu.Lock()
	u := settings.Gallery
	renderMu.Unlock()
	if u != "" {
		return strings.TrimRight(u, "/")
	}
	return defaultGalleryService
}

// GET /api/gallery: {site}. POST /api/gallery/post {code, picture?, ok?}: the gallery's answer plus {site}.
func handleGallery(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, map[string]string{"site": galleryService()})
}

func handleGalleryPost(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "POST only", http.StatusMethodNotAllowed)
		return
	}
	var in struct {
		Code    string `json:"code"`
		Picture string `json:"picture,omitempty"`
		OK      bool   `json:"ok,omitempty"`
		By      string `json:"by,omitempty"`
		Name    string `json:"name,omitempty"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 3<<20)).Decode(&in); err != nil || !strings.HasPrefix(in.Code, "HDT") {
		http.Error(w, "send a share code", http.StatusBadRequest)
		return
	}
	body, _ := json.Marshal(map[string]any{"code": in.Code, "picture": in.Picture, "ok": in.OK, "from": "drydock", "by": in.By, "name": in.Name})
	cl := &http.Client{Timeout: 45 * time.Second}
	resp, err := cl.Post(galleryService()+"/api/post", "application/json", bytes.NewReader(body))
	if err != nil {
		http.Error(w, "The gallery couldn't be reached. Check the internet connection and try again.", http.StatusBadGateway)
		return
	}
	defer resp.Body.Close()
	ans := map[string]any{}
	if err := json.NewDecoder(io.LimitReader(resp.Body, 1<<20)).Decode(&ans); err != nil {
		http.Error(w, "The gallery gave an answer DryDock doesn't understand.", http.StatusBadGateway)
		return
	}
	ans["site"] = galleryService()
	w.Header().Set("Content-Type", "application/json")
	if resp.StatusCode >= 400 {
		w.WriteHeader(resp.StatusCode)
	}
	json.NewEncoder(w).Encode(ans)
}

// POST /api/gallery/made {code}: counts a share code made with DryDock in the gallery's "travellers made" (owner
// 2026-12-08: the count only had the website's). The gallery keeps a hash of the code, nothing else. Never fails the page.
func handleGalleryMade(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Code string `json:"code"`
	}
	if r.Method != http.MethodPost || json.NewDecoder(io.LimitReader(r.Body, 64<<10)).Decode(&in) != nil || !strings.HasPrefix(in.Code, "HDT") {
		http.Error(w, "Send a traveller code.", http.StatusBadRequest)
		return
	}
	body, _ := json.Marshal(map[string]any{"code": in.Code})
	cl := &http.Client{Timeout: 8 * time.Second}
	ans := map[string]any{}
	if resp, err := cl.Post(galleryService()+"/api/stats", "application/json", bytes.NewReader(body)); err == nil {
		json.NewDecoder(io.LimitReader(resp.Body, 1<<16)).Decode(&ans)
		resp.Body.Close()
	}
	writeJSON(w, ans)
}

// GET /api/gallery/posts?q=&from=&n=: the gallery's list, for Shared travellers (the answer as the gallery gives it, plus site)
func handleGalleryPosts(w http.ResponseWriter, r *http.Request) {
	q := url.Values{}
	for _, k := range []string{"q", "from", "n"} {
		if v := r.URL.Query().Get(k); v != "" && len(v) <= 60 {
			q.Set(k, v)
		}
	}
	cl := &http.Client{Timeout: 20 * time.Second}
	resp, err := cl.Get(galleryService() + "/api/posts?" + q.Encode())
	if err != nil {
		http.Error(w, "The gallery couldn't be reached. Check the internet connection and try again.", http.StatusBadGateway)
		return
	}
	defer resp.Body.Close()
	ans := map[string]any{}
	if err := json.NewDecoder(io.LimitReader(resp.Body, 8<<20)).Decode(&ans); err != nil || resp.StatusCode != 200 {
		http.Error(w, "The gallery didn't answer properly. Try again in a minute.", http.StatusBadGateway)
		return
	}
	ans["site"] = galleryService()
	writeJSON(w, ans)
}
