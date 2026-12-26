"""Shape maths for the screenshot notes: dot, line, arrow, box, circle and a text callout.
Plain Python with no window code, so it can be tested anywhere. area_win.py draws with it.

A "shape" is a dict:  {"kind": "arrow", "color": (r, g, b), "p0": (x, y), "p1": (x, y), "text": ""}
"""
import math

# (name, colour) shown as little dots in the toolbar
PALETTE = [
    ("Red", (239, 68, 68)),
    ("Amber", (255, 183, 3)),
    ("Green", (0, 198, 165)),
    ("Blue", (59, 130, 246)),
    ("White", (255, 255, 255)),
]
# (id, label) in toolbar order
TOOLS = [
    ("move", "Move"),
    ("dot", "Dot"),
    ("line", "Line"),
    ("arrow", "Arrow"),
    ("box", "Box"),
    ("circle", "Circle"),
    ("text", "Text"),
]
STROKE = 4          # line width in picture pixels
DOT_R = 8           # radius of the dot
ARROW_HEAD = 20     # length of the arrow head
MIN_DRAG = 6        # a smaller drag than this is a click, not a shape


def norm_rect(p0, p1):
    """Two corners in any order -> (left, top, right, bottom)."""
    return min(p0[0], p1[0]), min(p0[1], p1[1]), max(p0[0], p1[0]), max(p0[1], p1[1])


def clamp_point(p, box):
    l, t, r, b = box
    return max(l, min(r, p[0])), max(t, min(b, p[1]))


def constrain(kind, p0, p1):
    """Shift held while dragging: lines snap to 45 degree steps, boxes and circles stay square."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    if kind in ("line", "arrow"):
        length = math.hypot(dx, dy)
        if length == 0:
            return p1
        step = math.pi / 4
        ang = round(math.atan2(dy, dx) / step) * step
        return p0[0] + math.cos(ang) * length, p0[1] + math.sin(ang) * length
    if kind in ("box", "circle"):
        s = max(abs(dx), abs(dy))
        return p0[0] + (s if dx >= 0 else -s), p0[1] + (s if dy >= 0 else -s)
    return p1


def long_enough(kind, p0, p1):
    """Dots and text notes are placed by a click; the others need a real drag."""
    if kind in ("dot", "text"):
        return True
    return max(abs(p1[0] - p0[0]), abs(p1[1] - p0[1])) >= MIN_DRAG


def arrow_head(p0, p1, head_len=ARROW_HEAD, half_w=None):
    """The three corners of the arrow head at p1, and where the shaft should end."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    length = math.hypot(dx, dy)
    if length == 0:
        return {"tip": p1, "left": p1, "right": p1, "base": p1}
    ux, uy = dx / length, dy / length
    head_len = min(head_len, length)
    half_w = head_len * 0.45 if half_w is None else half_w
    bx, by = p1[0] - ux * head_len, p1[1] - uy * head_len
    nx, ny = -uy, ux
    return {"tip": p1, "left": (bx + nx * half_w, by + ny * half_w),
            "right": (bx - nx * half_w, by - ny * half_w), "base": (bx, by)}


def text_color(rgb):
    """Black or white text, whichever reads better on this colour."""
    r, g, b = rgb
    return (17, 18, 20) if (r * 299 + g * 587 + b * 114) / 1000 > 150 else (255, 255, 255)


def callout_layout(anchor, text_w, text_h, clip, pad_x=10, pad_y=6, gap=14, tail_w=18):
    """Where the text bubble goes. The tail tip is the spot the user clicked. The bubble
    sits above it, or below when there is no room, and stays inside the picture.
    Returns {"rect": (x, y, w, h), "tail": [(x, y), tip, (x, y)], "below": bool}."""
    l, t, r, b = clip
    w, h = text_w + 2 * pad_x, text_h + 2 * pad_y
    ax, ay = anchor
    x = ax - 18
    x = min(x, r - 4 - w)
    x = max(x, l + 4)
    below = ay - gap - h < t + 4
    y = ay + gap if below else ay - gap - h
    y = max(t + 4, min(y, b - 4 - h))
    edge_y = y if below else y + h
    cx = max(x + 14, min(x + w - 14, ax))
    return {"rect": (x, y, w, h),
            "tail": [(cx - tail_w / 2, edge_y), (ax, ay), (cx + tail_w / 2, edge_y)],
            "below": below}


def shape_bounds(s, margin=26):
    """A box around a shape, for repainting only what changed."""
    l, t, r, b = norm_rect(s["p0"], s.get("p1", s["p0"]))
    return int(l - margin), int(t - margin), int(r + margin), int(b + margin)


# ---------------------------------------------------------------------------
# Editing a note after it is placed: pick it, move it, pull its handles, nudge it.
# ---------------------------------------------------------------------------
HIT = 9             # how close (picture pixels) a click must be to a line or an outline
HANDLE_R = 6        # radius of a drag handle


def handles(s):
    """Where the drag handles of a shape are: {name: (x, y)}. Dots and text notes have none
    (they are only moved). Lines and arrows: both ends. Boxes and circles: the four corners."""
    k = s["kind"]
    if k in ("line", "arrow"):
        return {"p0": tuple(s["p0"]), "p1": tuple(s["p1"])}
    if k in ("box", "circle"):
        l, t, r, b = norm_rect(s["p0"], s["p1"])
        return {"nw": (l, t), "ne": (r, t), "sw": (l, b), "se": (r, b)}
    return {}


def handle_at(s, p, radius=HANDLE_R + 4):
    """The handle under point p, or None."""
    best, best_d = None, radius
    for name, (hx, hy) in handles(s).items():
        d = math.hypot(p[0] - hx, p[1] - hy)
        if d <= best_d:
            best, best_d = name, d
    return best


def _seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    n = dx * dx + dy * dy
    t = 0.0 if n == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / n))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def hit_shape(s, p, tol=HIT, text_rect=None, inside=False, bubble=None):
    """True when point p is on the shape. Lines and outlines count when p is within `tol`
    pixels; the inside of a box or circle does not (so another note can be drawn there),
    unless inside=True (the Move tool: grab a box or circle anywhere).
    text_rect = (x, y, w, h) of the speech bubble, which only the window can measure
    (`bubble` is the same thing under its older name)."""
    if text_rect is None:
        text_rect = bubble
    k = s["kind"]
    x0, y0 = s["p0"]
    if k == "dot":
        return math.hypot(p[0] - x0, p[1] - y0) <= DOT_R + tol / 2
    if k in ("line", "arrow"):
        return _seg_dist(p, s["p0"], s["p1"]) <= tol
    if k == "box":
        l, t, r, b = norm_rect(s["p0"], s["p1"])
        if not (l - tol <= p[0] <= r + tol and t - tol <= p[1] <= b + tol):
            return False
        inner = l + tol < p[0] < r - tol and t + tol < p[1] < b - tol
        return inside or not inner
    if k == "circle":
        l, t, r, b = norm_rect(s["p0"], s["p1"])
        a, c = (r - l) / 2.0, (b - t) / 2.0
        cx, cy = l + a, t + c
        if a < 1 or c < 1:
            return abs(p[0] - cx) <= a + tol and abs(p[1] - cy) <= c + tol
        radial = math.hypot((p[0] - cx) / a, (p[1] - cy) / c)
        if inside and radial <= 1.0:
            return True
        return abs(radial - 1.0) * min(a, c) <= tol
    if k == "text":
        if math.hypot(p[0] - x0, p[1] - y0) <= tol:
            return True
        if text_rect:
            x, y, w, h = text_rect
            return x - 3 <= p[0] <= x + w + 3 and y - 3 <= p[1] <= y + h + 3
        return False
    return False


def topmost_hit(shapes, p, tol=HIT, text_rect_of=None, inside=False):
    """Index of the note on top at point p (the last one drawn), or None."""
    for i in range(len(shapes) - 1, -1, -1):
        s = shapes[i]
        tr = text_rect_of(s) if (text_rect_of and s["kind"] == "text") else None
        if hit_shape(s, p, tol, tr, inside):
            return i
    return None


def move_shape(s, dx, dy, box):
    """The shape moved by (dx, dy), pulled back so all of it stays inside box."""
    l, t, r, b = box
    xs = [s["p0"][0]] + ([s["p1"][0]] if "p1" in s else [])
    ys = [s["p0"][1]] + ([s["p1"][1]] if "p1" in s else [])
    dx = max(l - min(xs), min(r - max(xs), dx))
    dy = max(t - min(ys), min(b - max(ys), dy))
    out = dict(s)
    out["p0"] = (s["p0"][0] + dx, s["p0"][1] + dy)
    if "p1" in s:
        out["p1"] = (s["p1"][0] + dx, s["p1"][1] + dy)
    return out


def resize_shape(s, name, p, box, keep_shape=False):
    """Pull one handle of a line, arrow, box or circle to point p (kept inside box).
    keep_shape (Shift): lines snap to 45 degrees, boxes and circles stay square."""
    p = clamp_point(p, box)
    out = dict(s)
    k = s["kind"]
    if k in ("line", "arrow"):
        other = s["p1"] if name == "p0" else s["p0"]
        if keep_shape:
            p = clamp_point(constrain(k, other, p), box)
        out[name] = p
        return out
    l, t, r, b = norm_rect(s["p0"], s["p1"])
    fixed = {"nw": (r, b), "ne": (l, b), "sw": (r, t), "se": (l, t)}[name]
    if keep_shape:
        p = clamp_point(constrain(k, fixed, p), box)
    out["p0"], out["p1"] = fixed, p
    return out


def text_hit_rect(s, text_w, text_h, clip):
    """The bubble rectangle of a text note (what a click on the note has to hit)."""
    return callout_layout(s["p0"], text_w, text_h, clip)["rect"]
