"""
Layout safety - where the PROTECTED things are at every moment, and keep text/graphics off them.

Protected = the speaker's face wherever it is on screen:
  - full frame: faceTrack (facemap.py), moved by any active punch-in/push-in zoom
  - split layout: face inside the speaker panel;  pip/screen layout: the speaker bubble
  - b-roll: faces detected inside the b-roll clip (brollFaces, written by render.py)
Plus Instagram UI zones (top bar, bottom caption/username area, right-side buttons).

  place(plan) -> (plan with pageY + face-aimed zooms, warnings[])
"""
import numpy as np

UI_TOP, UI_BOTTOM, UI_RIGHT = 0.08, 0.80, 0.88
CAP_MIN, CAP_MAX = 0.15, 0.78
W, H = 1080, 1920


def _track_at(track, t, tol=0.5):
    if not track:
        return None
    ts = np.array([r[0] for r in track])
    i = int(np.argmin(np.abs(ts - t)))
    return track[i] if abs(ts[i] - t) <= tol else None


def _zoom_at(zooms, t):
    """mirror of Reel.tsx zoomAt (scale + origin) for snap/linear/smooth"""
    s, x, y = 1.0, 0.5, 0.5
    for z in zooms or []:
        if z["start"] <= t <= z["end"]:
            x, y = z.get("x", 0.5), z.get("y", 0.5)
            fr, to = z.get("from", 1.0), z["to"]
            e = z.get("ease", "snap")
            if e == "snap":
                s = to
            elif e == "linear":
                s = fr + (to - fr) * (t - z["start"]) / max(1e-6, z["end"] - z["start"])
            else:
                s = fr + (to - fr) * min(1.0, (t - z["start"]) / 0.35)
    return s, x, y


def _box(cx, cy, w, h, pad):
    return (cy - h * (0.5 + pad), cy + h * (0.5 + pad), cx - w * (0.5 + pad), cx + w * (0.5 + pad))


def protected_at(plan, t, pad=0.2):
    """list of (top, bottom, left, right) boxes, normalised, that nothing may cover at time t"""
    for l in plan.get("layouts", []):
        if l["start"] <= t < l["end"]:
            if l["type"] == "split":
                r = l.get("ratio", 0.5)
                top = 0.0 if l.get("side", "bottom") == "top" else 1 - r
                fh = 0.34 * r                       # SpeakerFramed faceFrac=0.34 of panel height
                cy = top + 0.36 * r                 # fy=0.36
                return [_box(0.5, cy, fh * H / W * 0.8, fh, pad)]
            if l["type"] in ("pip", "screen") and l.get("speaker", True):
                size = l.get("size", 0.34)
                sh = size * W / H
                corner = l.get("corner", "br")
                left = 64 / W if "l" in corner else 1 - size - 64 / W   # same margin as Graphics.tsx bubble
                top = 140 / H if "t" in corner else 0.74 - sh
                return [(top - 0.01, top + sh + 0.01, left - 0.01, left + size + 0.01)]
            return []
    for b in plan.get("broll", []):
        if b["start"] <= t < b["end"]:
            tr = (plan.get("brollFaces") or {}).get(b["src"])
            f = _track_at(tr, t - b["start"]) if tr else None
            return [_box(f[1], f[2], f[3], f[4], pad)] if f else []
    f = _track_at(plan.get("faceTrack"), t)
    if not f:
        return []
    s, ox, oy = _zoom_at(plan.get("zooms"), t)
    cx, cy = ox + (f[1] - ox) * s, oy + (f[2] - oy) * s
    return [_box(cx, cy, f[3] * s, f[4] * s, pad)]


def _hits(box, prot):
    return any(not (box[1] < p[0] or box[0] > p[1] or box[3] < p[2] or box[2] > p[3]) for p in prot)


def _protected_span(plan, a, b, pad=0.2):
    out = []
    for t in np.arange(a, b + 0.01, 0.15):
        out += protected_at(plan, float(t), pad)
    return out


def graphic_box(g, n_items=0):
    """approximate screen box of a motion graphic (normalised)"""
    y = g.get("y")
    if g["type"] == "lowerThird":
        y = 0.7 if y is None else y
        return (y, y + 0.075, 0.055, 0.62)
    if g["type"] == "list":
        y = 0.22 if y is None else y
        rows = n_items + (1 if g.get("title") else 0)
        return (y, y + rows * 0.052 + 0.01, 0.08, 0.92)
    if g["type"] == "callout":
        w = g.get("w", 0.16); h = g.get("h", w) * W / H
        x, yy = g.get("x", 0.5), g.get("y", 0.5)
        return (yy - h / 2 - 0.01, yy + h / 2 + (0.05 if g.get("title") else 0.01), x - w / 2 - 0.01, x + w / 2 + 0.01)
    if g["type"] == "counter":
        y = 0.3 if y is None else y
        h = g.get("size", 150) * 1.2 / H
        return (y - h / 2, y + h / 2, 0.12, 0.88)
    return None


def place(plan):
    warns = []
    words = plan.get("words") or []
    st = plan.get("captions") or {}

    # ---- zooms without a focus point: aim at the face
    for z in plan.get("zooms", []):
        if z.get("focus") == "face" or ("x" not in z and plan.get("faceTrack")):
            f = _track_at(plan.get("faceTrack"), z["start"] + 0.1)
            if f:
                z["x"], z["y"] = round(min(0.85, max(0.15, f[1])), 3), round(min(0.85, max(0.15, f[2])), 3)

    # ---- graphics: keep off protected areas + UI (computed first so captions avoid them too)
    gboxes = []
    for g in plan.get("graphics", []):
        box = graphic_box(g, len(g.get("items", [])))
        if not box:
            continue
        gboxes.append((g["start"], g["end"], box))
        if _hits(box, _protected_span(plan, g["start"], g["end"], pad=0.05)):
            warns.append(f"{g['start']:.2f}s {g['type']} '{g.get('title', '')}' overlaps the face/speaker")
        if box[0] < UI_TOP or box[1] > UI_BOTTOM or box[3] > UI_RIGHT + 0.06:
            warns.append(f"{g['start']:.2f}s {g['type']} '{g.get('title', '')}' sits in Instagram UI area")

    # ---- captions: one y per line, never on a face/bubble/graphic, stable when possible
    if plan.get("captions") is not None and words and plan.get("pages"):
        base = st.get("y", 0.68)
        hh = st.get("size", 78) * 1.3 / H
        ys, pills, prev = [], [], base
        for i, j in plan["pages"]:
            a, b = words[i]["start"], words[j - 1]["end"]
            prot = _protected_span(plan, a, b) + [gb for s0, e0, gb in gboxes if s0 < b and e0 > a]
            band = lambda y: (y - hh / 2, y + hh / 2, 0.06, 0.94)
            cands = [prev, base, 0.72, 0.62, 0.55, 0.78, 0.45, 0.3, 0.22]
            for p in prot:  # just below / just above each protected box
                cands += [p[1] + hh / 2 + 0.02, p[0] - hh / 2 - 0.02]
            ok = [c for c in cands if CAP_MIN <= c and c + hh / 2 <= UI_BOTTOM - 0.005 and not _hits(band(c), prot)]
            y = ok[0] if ok else base
            if not ok:
                warns.append(f"{a:.2f}s caption '{' '.join(w['word'] for w in words[i:j])}': no clean spot (face/graphics fill the frame)")
            ys.append(round(y, 3))
            # busy/bright background under the caption (layout media or b-roll) -> dark backing pill for contrast
            mid = (a + b) / 2
            busy = any(l_["start"] <= mid < l_["end"] and (l_["type"] != "split" or y < 1 - l_.get("ratio", 0.5))
                       for l_ in plan.get("layouts", [])) or any(b_["start"] <= mid < b_["end"] for b_ in plan.get("broll", []))
            pills.append(bool(busy))
            prev = y
        plan["pageY"] = ys
        plan["pagePill"] = pills

    # ---- texts / images
    for kind, items in (("text", plan.get("texts", [])), ("image", plan.get("images", []))):
        for it in items:
            x, y = it.get("x", 0.5), it.get("y", 0.3 if kind == "text" else 0.35)
            if kind == "text":
                lines = it["text"].count("\n") + 1
                w = min(0.86, max(len(l) for l in it["text"].split("\n")) * it.get("size", 64) * 0.58 / W + 0.06)
                h = lines * it.get("size", 64) * 1.3 / H + 0.03
                name = it["text"][:24]
            else:
                w = it.get("w", 0.6); h = w * 9 / 16 * W / H; name = it["src"]
            box = (y - h / 2, y + h / 2, x - w / 2, x + w / 2)
            if _hits(box, _protected_span(plan, it["start"], it["end"], pad=0.05)):
                warns.append(f"{it['start']:.2f}s {kind} '{name}' overlaps the face/speaker")
            if box[1] > UI_BOTTOM or box[0] < UI_TOP or box[3] > UI_RIGHT + 0.06:
                warns.append(f"{it['start']:.2f}s {kind} '{name}' sits in Instagram UI area")
    return plan, warns
