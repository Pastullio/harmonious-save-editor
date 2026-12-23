import cairocffi as cairo, math
S = 512  # drawn at 512, the game picture will be shrunk to its own size
def surface():
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, S, S); c = cairo.Context(s); c.translate(S/2, S/2); return s, c
def stroke2(c, path, w, col, outline=(0, 0, 0, .55)):
    # dark rim under the line so it reads on bright sky and snow
    for width, rgba in ((w + 6, outline), (w, col)):
        c.new_path(); path(c); c.set_line_width(width); c.set_line_cap(cairo.LINE_CAP_ROUND); c.set_line_join(cairo.LINE_JOIN_ROUND)
        c.set_source_rgba(*rgba); c.stroke()
def fill2(c, path, col, outline=(0, 0, 0, .55)):
    c.new_path(); path(c); c.set_source_rgba(*outline); c.set_line_width(6); c.stroke_preserve(); c.set_source_rgba(*col); c.fill()

def harmonious(col, name):
    s, c = surface(); R = 150
    # the split ring: gaps top and bottom where the spire passes
    for a0, a1 in ((-math.pi/2 + .30, math.pi/2 - .30), (math.pi/2 + .30, 3*math.pi/2 - .30)):
        stroke2(c, lambda c, a0=a0, a1=a1: c.arc(0, 0, R, a0, a1), 9, col)
    # the spire: a long thin four-point star, open in the middle so the aim point stays clear
    def spire(c, sx, sy, gap):
        for d in (1, -1):  # top and bottom blades
            c.move_to(0, d*gap); c.curve_to(sx*.26, d*(gap+40), sx*.10, d*sy*.7, 0, d*sy); c.curve_to(-sx*.14, d*sy*.7, -sx*.26, d*(gap+40), 0, d*gap); c.close_path()
    fill2(c, lambda c: spire(c, 42, 215, 26), col)
    def side(c):
        for d in (1, -1):
            c.move_to(d*24, 0); c.curve_to(d*45, -11, d*70, -5, d*96, 0); c.curve_to(d*70, 5, d*45, 11, d*24, 0); c.close_path()
    fill2(c, side, col)
    # the two orbs
    for x, y in ((-62, -95), (62, 95)):
        fill2(c, lambda c, x=x, y=y: c.arc(x, y, 13, 0, 2*math.pi), col)
    # aim point
    fill2(c, lambda c: c.arc(0, 0, 5, 0, 2*math.pi), col)
    s.write_to_png(name)

def aresmar(col, accent, name):
    s, c = surface(); R = 165
    stroke2(c, lambda c: c.arc(0, 0, R, 0, 2*math.pi), 8, col)
    # the A as an open chevron, its peak just above the aim point
    def chevron(c):
        c.move_to(-78, 118); c.line_to(0, -112); c.line_to(78, 118)
    stroke2(c, chevron, 12, col)
    # three wing lines each side, shorter towards the bottom
    def wings(c):
        for y, l in ((-14, 100), (16, 80), (46, 60)):
            leg = 78*(y + 112)/230 + 20; end = min(leg + l, math.sqrt(R*R - y*y) - 22)
            for d in (1, -1):
                c.move_to(d*leg, y); c.line_to(d*end, y)
    stroke2(c, wings, 9, accent)
    fill2(c, lambda c: c.arc(0, 0, 6, 0, 2*math.pi), accent)
    s.write_to_png(name)

def aresmar_badge(name):
    # Aresmar's own logo (owner 2026-12-23: "just like the one pictured"): orange disc with a dark rim,
    # a solid white A and three white wing bars each side, shorter towards the bottom
    s, c = surface(); R = 236; u = R
    c.arc(0, 0, R, 0, 2*math.pi); c.set_source_rgba(.07, .06, .05, .95); c.fill()
    c.arc(0, 0, R*.94, 0, 2*math.pi); c.set_source_rgba(.93, .45, .11, .93); c.fill()
    white = cairo.LinearGradient(0, -u*.7, 0, u*.7); white.add_color_stop_rgba(0, 1, 1, 1, 1); white.add_color_stop_rgba(1, .84, .85, .87, 1)
    # wing bars: parallelograms, the outer end slanted, running in under the A's legs
    # the A: outer triangle with flat feet, a triangular window above the crossbar, open below it
    top, foot, half, leg = -.72, .64, .56, .23
    def xat(y, k):  # x of the outer edge at height y, k = 1 right
        return k*half*(y - top)/(foot - top)
    c.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
    c.move_to(0, top*u); c.line_to(half*u, foot*u); c.line_to((half - leg)*u, foot*u)
    cb = .22  # bottom of the crossbar
    c.line_to((xat(cb, 1) - leg)*u, cb*u); c.line_to((-xat(cb, 1) + leg)*u, cb*u)
    c.line_to((-half + leg)*u, foot*u); c.line_to(-half*u, foot*u); c.close_path()
    # window above the crossbar
    wt, wb = -.36, .10
    c.move_to(0, wt*u); c.line_to((xat(wb, 1) - leg*1.05)*u, wb*u); c.line_to((-xat(wb, 1) + leg*1.05)*u, wb*u); c.close_path()
    c.set_source(white); c.fill()
    c.set_fill_rule(cairo.FILL_RULE_WINDING)
    for y, x0 in ((-.14, -.80), (.06, -.72), (.26, -.60)):
        h = .11
        for d in (1, -1):
            e1, e2 = xat(y - h/2, 1) + .03, xat(y + h/2, 1) + .03  # a thin gap before the A's leg
            c.move_to(-d*-x0*u, (y - h/2)*u); c.line_to(-d*e1*u, (y - h/2)*u); c.line_to(-d*e2*u, (y + h/2)*u); c.line_to(-d*(-x0 - .07)*u, (y + h/2)*u); c.close_path()
    c.set_source(white); c.fill()
    s.write_to_png(name)

# writes the 512 px reticles to /root/ret; src/assets/reticles/*.png are these at 128 px
W = (1, 1, 1, .95); O = (1, .55, .12, .97)
harmonious(W, '/root/ret/Harmonious reticle.png')
harmonious((.25, .85, 1, .95), '/root/ret/Harmonious reticle cyan.png')
aresmar(W, W, '/root/ret/Aresmar reticle.png')
aresmar(W, O, '/root/ret/Aresmar reticle orange.png')
aresmar_badge('/root/ret/Aresmar badge.png')
