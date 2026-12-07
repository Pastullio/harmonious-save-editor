//go:build !js

package main

import _ "embed"

// the editor page and the guide, served by the app (not in the browser build, which only builds models)

//go:embed index.html
var indexHTML string

//go:embed guide.html
var guideHTML string
