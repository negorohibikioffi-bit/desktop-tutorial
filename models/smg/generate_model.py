#!/usr/bin/env python3
"""
generate_model.py  --  オリジナル制作の SMG モデルを Blockbench(.bbmodel / Free Model) で生成する。
参考画像のシルエット・配色・ディテールを観察して一から組み立てたもので、ゲームデータの抽出は一切していない。
個人鑑賞・3Dモデリング学習用。

  python3 generate_model.py          ->  model.bbmodel / texture.png

座標系: Blockbench 準拠 (Y上, 銃口は -Z 方向 = North, ストックが +Z, 参考画像の見える側面が -X)
"""
import base64, io, json, math, os, random, uuid
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
RES, CELL, SCALE_PX = 2048, 512, 6.0          # テクスチャ解像度 / 1素材あたりのセル / 1unit=6px
NS = uuid.UUID("a31a0000-0000-4000-8000-00000000a1a1")
def U(name): return str(uuid.uuid5(NS, name))

# ---------------------------------------------------------------- materials (texture atlas cells 4x4)
MAT = dict(tan=0, dark=1, steel=2, rubber=3, red=4, amber=5, black=6, mag=7,
           brass=8, glass=9, emblem=10, knurl=11, chevron=12, white=13, polymer=14, grey=15)

# ---------------------------------------------------------------- 参考画像(919x556)のピクセル座標 -> ユニット
K, Y0 = 0.108, 10.0
def P(px, py): return ((px - 470) * K, (395 - py) * K + Y0)        # -> (z, y)
def PL(pts): return [P(*p) for p in pts]

# ---------------------------------------------------------------- geometry helpers
def tri(poly):
    n = len(poly); idx = list(range(n)); out = []
    cr = lambda o, a, b: (a[0]-o[0])*(b[1]-o[1]) - (a[1]-o[1])*(b[0]-o[0])
    def inside(p, a, b, c): return cr(a, b, p) >= -1e-9 and cr(b, c, p) >= -1e-9 and cr(c, a, p) >= -1e-9
    guard = 0
    while len(idx) > 3 and guard < 5000:
        guard += 1; found = False
        for k in range(len(idx)):
            i0, i1, i2 = idx[k-1], idx[k], idx[(k+1) % len(idx)]
            a, b, c = poly[i0], poly[i1], poly[i2]
            if cr(a, b, c) <= 1e-12: continue
            if any(inside(poly[j], a, b, c) for j in idx if j not in (i0, i1, i2)): continue
            out.append((i0, i1, i2)); idx.pop(k); found = True; break
        if not found:
            out.append((idx[-1], idx[0], idx[1])); idx.pop(0)
    out.append(tuple(idx)); return out

def inset(poly, c):
    n = len(poly); res = []
    def nrm(a, b):
        dx, dy = b[0]-a[0], b[1]-a[1]; L = math.hypot(dx, dy) or 1
        return (-dy/L, dx/L)
    for i in range(n):
        p0, p1, p2 = poly[i-1], poly[i], poly[(i+1) % n]
        n1, n2 = nrm(p0, p1), nrm(p1, p2)
        k = c / max(1 + n1[0]*n2[0] + n1[1]*n2[1], 0.35)
        res.append((p1[0] + k*(n1[0]+n2[0]), p1[1] + k*(n1[1]+n2[1])))
    return res

def area(poly): return 0.5*sum(poly[i][0]*poly[(i+1)%len(poly)][1] - poly[(i+1)%len(poly)][0]*poly[i][1] for i in range(len(poly)))

ELEMS = []        # list of dict(name, group, verts, faces[(idx..., mat)])
CUR = {"g": "gun_root"}
def group(name): CUR["g"] = name

SIDE = (np.zeros(3), np.array([0, 0, 1.]), np.array([0, 1., 0]), np.array([1., 0, 0]))   # a->z b->y t->x

def extrude(name, prof, frame, t0, t1, mat, c=0.0):
    O, Uv, Vv, Wv = frame
    pr = []
    for p in prof:
        if not pr or abs(p[0]-pr[-1][0]) + abs(p[1]-pr[-1][1]) > 1e-6: pr.append(tuple(p))
    if len(pr) > 1 and abs(pr[0][0]-pr[-1][0]) + abs(pr[0][1]-pr[-1][1]) < 1e-6: pr.pop()
    if area(pr) < 0: pr.reverse()
    c = min(c, 0.45*(t1-t0))
    if c > 1e-4:
        ins = inset(pr, c); rings = [(ins, t0), (pr, t0+c), (pr, t1-c), (ins, t1)]
    else: rings = [(pr, t0), (pr, t1)]
    n = len(pr); verts = []
    for poly, t in rings:
        for a, b in poly: verts.append((O + a*Uv + b*Vv + t*Wv).tolist())
    faces = []
    for tr in tri(rings[0][0]): faces.append([tr[2], tr[1], tr[0]])
    top = (len(rings)-1)*n
    for tr in tri(rings[-1][0]): faces.append([top+tr[0], top+tr[1], top+tr[2]])
    for r in range(len(rings)-1):
        for i in range(n):
            j = (i+1) % n
            faces.append([r*n+i, r*n+j, (r+1)*n+j, (r+1)*n+i])
    if np.dot(np.cross(Uv, Vv), Wv) < 0: faces = [f[::-1] for f in faces]
    ELEMS.append(dict(name=name, group=CUR["g"], verts=verts, faces=[(f, mat) for f in faces]))

def side(name, pts_px, x0, x1, mat, c=0.3): extrude(name, PL(pts_px), SIDE, x0, x1, mat, c)
def pbox(name, px0, py0, px1, py1, x0, x1, mat, c=0.12):
    (za, ya), (zb, yb) = P(px0, py0), P(px1, py1)
    extrude(name, [(za, yb), (zb, yb), (zb, ya), (za, ya)], SIDE, x0, x1, mat, c)
def wbox(name, x0, x1, y0, y1, z0, z1, mat, c=0.1):
    extrude(name, [(z0, y0), (z1, y0), (z1, y1), (z0, y1)], SIDE, x0, x1, mat, c)
def cyl(name, ctr, axis, r, length, mat, seg=20, c=0.08):
    fr = {"z": ([1., 0, 0], [0, 1., 0], [0, 0, 1.]), "x": ([0, 1., 0], [0, 0, 1.], [1., 0, 0]),
          "y": ([0, 0, 1.], [1., 0, 0], [0, 1., 0])}[axis]
    frame = (np.array(ctr, float),) + tuple(np.array(v) for v in fr)
    prof = [(r*math.cos(2*math.pi*i/seg), r*math.sin(2*math.pi*i/seg)) for i in range(seg)]
    extrude(name, prof, frame, -length/2, length/2, mat, c)
def bar(p0, p1, th):
    (x0, y0), (x1, y1) = p0, p1; dx, dy = x1-x0, y1-y0; L = math.hypot(dx, dy); nx, ny = -dy/L*th/2, dx/L*th/2
    return [(x0-nx, y0-ny), (x1-nx, y1-ny), (x1+nx, y1+ny), (x0+nx, y0+ny)]
def screw(name, px, py, xs, mat=MAT["steel"], r=0.42):
    z, y = P(px, py)
    for s in xs: cyl(f"{name}_{'L' if s < 0 else 'R'}", (s, y, z), "x", r, 0.26, mat, 10, 0.05)

# =========================================================================================== MODEL
def build_model():
    T, D, S, R, RD, AM, BK, MG, BR, GL, EM, KN, CH, WH, PO, GR = (MAT[k] for k in
        "tan dark steel rubber red amber black mag brass glass emblem knurl chevron white polymer grey".split())
    ZP = lambda px: P(px, 0)[0]; YP = lambda py: P(0, py)[1]

    # ------------------------------------------------------------------ body (レシーバー)
    group("body")
    side("receiver_tan", [(335,190),(430,184),(545,180),(600,186),(645,194),(668,204),(668,246),(600,252),(560,252),
         (520,258),(485,262),(480,300),(400,322),(378,318),(345,300),(335,260)], -3.6, 3.6, T, 0.5)
    pbox("rail_base", 170,178,560,188, -1.8,1.8, D, 0.1)
    for i in range(27): pbox(f"rail_tooth_{i:02d}", 200+i*12.5,170,207+i*12.5,178, -1.8,1.8, D, 0.05)
    pbox("ejection_panel_L", 470,206,545,231, -3.8,-3.5, D, 0.12)
    pbox("ejection_panel_R", 470,206,545,231, 3.5,3.8, D, 0.12)
    pbox("ejection_brass_R", 480,216,520,224, 3.78,3.9, BR, 0.05)
    pbox("slot_groove_L", 420,255,484,262, -3.7,-3.5, BK, 0.05)
    pbox("slot_groove_R", 420,255,484,262, 3.5,3.7, BK, 0.05)
    pbox("steel_plate_L", 385,280,458,290, -3.9,-3.5, S, 0.1)
    pbox("steel_plate_R", 385,280,458,290, 3.5,3.9, S, 0.1)
    side("latch_plate_L", [(582,206),(612,206),(618,214),(612,232),(584,232)], -3.82,-3.5, S, 0.08)
    side("latch_plate_R", [(582,206),(612,206),(618,214),(612,232),(584,232)], 3.5,3.82, S, 0.08)
    pbox("magwell_lip", 394,314,484,326, -3.3,3.3, D, 0.25)
    pbox("rear_collar", 655,194,680,244, -3.4,3.4, D, 0.3)
    zc = (ZP(668)+ZP(745))/2
    cyl("stock_sleeve", (0, YP(214), zc), "z", 2.45, (745-668)*K, D, 24, 0.2)
    # エンブレム(オリジナルの意匠: 二重リング+六角)
    ez, ey = P(380, 265)
    cyl("emblem_ring", (-3.72, ey, ez), "x", 1.9, 0.3, EM, 28, 0.05)
    cyl("emblem_disc", (-3.78, ey, ez), "x", 1.45, 0.34, D, 28, 0.04)
    cyl("emblem_hex", (-3.82, ey, ez), "x", 0.85, 0.36, EM, 6, 0.04)
    cyl("emblem_ring_R", (3.72, ey, ez), "x", 1.9, 0.3, EM, 28, 0.05)
    for n, (px, py) in enumerate([(345,198),(352,288),(392,200),(522,196),(650,228),(560,246),(440,196)]):
        screw(f"body_screw{n}", px, py, (-3.72, 3.72))
    # トリガーガード
    side("trigger_guard", [(478,298),(540,294),(588,282),(590,288),(542,302),(480,306)], -0.9,0.9, D, 0.2)
    # グリップ
    group("grip")
    side("pistol_grip", [(556,248),(600,252),(640,300),(678,345),(698,372),(690,395),(660,408),(640,400),(600,340),(570,300),(548,270)], -2.6,2.6, BK, 0.55)
    gp = [(578,300),(602,296),(662,365),(670,386),(650,394),(624,383),(590,332)]
    side("grip_panel_L", gp, -2.78,-2.4, KN, 0.15)
    side("grip_panel_R", gp, 2.4,2.78, KN, 0.15)
    pbox("grip_cap", 640,398,690,410, -2.4,2.4, D, 0.3)
    for i in range(5):
        side(f"backstrap_rib{i}", [(668+i*6,338+i*9),(676+i*6,336+i*9),(680+i*6,341+i*9),(672+i*6,343+i*9)], -1.6,1.6, D, 0.05)

    # ------------------------------------------------------------------ handguard
    group("handguard")
    side("handguard_dark", [(132,214),(335,200),(356,250),(380,322),(332,314),(146,308),(122,296),(128,262)], -4.0,4.0, D, 0.55)
    pbox("handguard_plate_L", 150,208,335,248, -4.12,-3.9, D, 0.08)
    pbox("handguard_plate_R", 150,208,335,248, 3.9,4.12, D, 0.08)
    for i in range(7):
        pbox(f"rib_L{i}", 165+i*23,212,174+i*23,244, -4.28,-4.08, BK, 0.04)
        pbox(f"rib_R{i}", 165+i*23,212,174+i*23,244, 4.08,4.28, BK, 0.04)
    for i in range(3):
        pbox(f"vent_L{i}", 245+i*28,272,262+i*28,296, -4.12,-3.95, BK, 0.05)
        pbox(f"vent_R{i}", 245+i*28,272,262+i*28,296, 3.95,4.12, BK, 0.05)
    pbox("under_rail", 150,304,330,316, -2.2,2.2, D, 0.1)
    for i in range(10): pbox(f"under_tooth{i}", 156+i*17,312,164+i*17,320, -2.2,2.2, D, 0.04)
    for n, (px, py) in enumerate([(140,232),(330,212),(335,296),(152,305)]):
        screw(f"hg_screw{n}", px, py, (-4.15, 4.15))
    pbox("bracket", 214,290,286,302, -3.2,3.2, D, 0.3)
    # muzzle
    group("muzzle")
    pbox("muzzle_mount", 88,206,140,262, -2.6,2.6, D, 0.4)
    pbox("warning_sticker_L", 100,210,114,224, -2.72,-2.55, AM, 0.02)
    pbox("warning_sticker_R", 100,210,114,224, 2.55,2.72, AM, 0.02)
    ymz = YP(238); zm = (ZP(52)+ZP(95))/2
    cyl("flash_hider", (0, ymz, zm), "z", 1.35, (95-52)*K, D, 20, 0.12)
    for i, px in enumerate((58, 70, 82)): cyl(f"muzzle_ring{i}", (0, ymz, ZP(px)), "z", 1.52, 0.5, S, 20, 0.08)
    for i, px in enumerate((64, 76)):
        wbox(f"muzzle_slot_L{i}", -1.5,-1.2, ymz-0.4,ymz+0.4, ZP(px)-0.7,ZP(px)+0.7, BK, 0.02)
        wbox(f"muzzle_slot_R{i}", 1.2,1.5, ymz-0.4,ymz+0.4, ZP(px)-0.7,ZP(px)+0.7, BK, 0.02)
    cyl("muzzle_bore", (0, ymz, ZP(51.5)), "z", 0.7, 0.2, BK, 16, 0.0)
    # flashlight
    group("flashlight")
    ly = YP(276)
    cyl("light_body", (0, ly, (ZP(92)+ZP(132))/2), "z", 1.2, (132-92)*K, D, 20, 0.12)
    cyl("light_lens", (0, ly, ZP(91)), "z", 0.95, 0.2, GL, 20, 0.02)
    cyl("light_ring", (0, ly, ZP(96)), "z", 1.32, 0.5, S, 20, 0.06)
    pbox("light_bracket", 100,262,130,270, -1.5,1.5, D, 0.15)
    # foregrip
    group("foregrip")
    side("foregrip_body", [(230,296),(270,296),(279,326),(269,354),(250,368),(230,358),(222,326)], -2.2,2.2, R, 0.5)
    for i in range(4):
        pbox(f"fg_groove_L{i}", 226,318+i*10,274,321+i*10, -2.4,-2.1, BK, 0.02)
        pbox(f"fg_groove_R{i}", 226,318+i*10,274,321+i*10, 2.1,2.4, BK, 0.02)
    hz, hy = P(250, 298)
    cyl("fg_hinge", (0, hy, hz), "x", 0.95, 5.2, S, 16, 0.08)

    # ------------------------------------------------------------------ sights
    group("front_sight")
    arch = [(130,205),(130,152),(140,145),(185,145),(194,156),(194,205),(176,205),(176,162),(146,162),(146,205)]
    side("fs_plate_L", arch, -2.6,-1.95, D, 0.1)
    side("fs_plate_R", arch, 1.95,2.6, D, 0.1)
    pbox("fs_top_bar", 136,143,190,153, -2.6,2.6, D, 0.2)
    pbox("fs_base", 126,198,202,212, -2.7,2.7, D, 0.2)
    pbox("fs_lens", 160,163,162.6,200, -1.95,1.95, GL, 0.0)
    pbox("fs_post", 131,150,139,205, -2.2,2.2, D, 0.15)
    group("rear_sight")
    side("rs_housing", [(545,186),(548,152),(558,143),(582,141),(592,152),(594,186)], -1.7,1.7, D, 0.3)
    pbox("rs_aperture", 566,150,574,176, -1.75,1.75, BK, 0.02)
    pbox("rs_red_block", 604,168,640,190, -1.5,1.5, RD, 0.2)
    pbox("rs_white_line_L", 612,176,636,180, -1.62,-1.45, WH, 0.02)
    pbox("rs_white_line_R", 612,176,636,180, 1.45,1.62, WH, 0.02)
    pbox("rs_mount", 596,184,646,194, -2.0,2.0, D, 0.12)

    # ------------------------------------------------------------------ charging handle
    group("charging_handle")
    side("ch_lever", [(428,232),(446,224),(458,228),(464,252),(472,284),(454,290),(434,264)], -4.75,-3.5, D, 0.3)
    pbox("ch_grip_bar", 430,220,468,230, -5.3,-4.3, S, 0.2)
    screw("ch_screw", 452, 270, (-4.9,))

    # ------------------------------------------------------------------ trigger
    group("trigger")
    side("trigger_blade", [(538,260),(548,260),(554,278),(548,290),(540,286),(543,270)], -0.6,0.6, S, 0.12)

    # ------------------------------------------------------------------ magazine
    group("magazine")
    TL, TR, BL, BR_ = (398,322), (465,298), (487,488), (552,440)
    def mp(s, t):
        a = [(1-s)*TL[i]+s*TR[i] for i in (0,1)]; b = [(1-s)*BL[i]+s*BR_[i] for i in (0,1)]
        return ((1-t)*a[0]+t*b[0], (1-t)*a[1]+t*b[1])
    side("mag_body", [(398,322),(465,298),(552,438),(552,452),(490,490),(480,488)], -3.0,3.0, D, 0.45)
    panel = [mp(0.16,0.10), mp(0.84,0.10), mp(0.84,0.78), mp(0.16,0.78)]
    side("mag_panel_L", panel, -3.14,-2.85, MG, 0.08)
    side("mag_panel_R", panel, 2.85,3.14, MG, 0.08)
    edge = [mp(0.0,0.05), mp(0.06,0.05), mp(0.06,0.86), mp(0.0,0.86)]
    side("mag_edge_front_L", edge, -3.1,-2.85, S, 0.05)
    side("mag_edge_front_R", edge, 2.85,3.1, S, 0.05)
    base = [mp(-0.02,0.86), mp(1.04,0.86), mp(1.04,1.0), mp(-0.02,1.0)]
    side("mag_base_pad", base, -3.25,3.25, BK, 0.35)
    for i, (a, b) in enumerate([((524,474),(556,452)), ((556,452),(562,466)), ((562,466),(540,490)), ((540,490),(524,486))]):
        pass
    loop = [bar((526,470),(556,450),7), bar((556,450),(562,468),7), bar((562,468),(540,491),7), bar((540,491),(522,487),7)]
    for i, poly in enumerate(loop): side(f"mag_loop{i}", poly, -1.0,1.0, D, 0.12)
    pbox("mag_label", 506,452,534,468, -3.3,-3.05, WH, 0.02)

    # ------------------------------------------------------------------ stock
    group("stock")
    sy = YP(214)
    cyl("stock_tube", (0, sy, (ZP(700)+ZP(832))/2), "z", 1.75, (832-700)*K, S, 24, 0.12)
    for i, px in enumerate((716, 780)): cyl(f"stock_tube_ring{i}", (0, sy, ZP(px)), "z", 1.95, 0.6, D, 24, 0.1)
    cyl("stock_clamp", (0, sy, ZP(824)), "z", 2.2, 0.9, D, 24, 0.15)
    side("buttpad", [(822,196),(866,192),(884,200),(888,285),(876,304),(850,296),(826,275),(822,250)], -3.0,3.0, PO, 0.6)
    chev = [(838,214),(872,208),(880,262),(868,284),(846,262)]
    side("buttpad_chevron_L", chev, -3.14,-2.85, CH, 0.1)
    side("buttpad_chevron_R", chev, 2.85,3.14, CH, 0.1)
    pbox("buttpad_cheek", 830,194,860,200, -2.0,2.0, D, 0.08)

# =========================================================================================== GROUP TREE
def pivot(px, py, x=0.0): z, y = P(px, py); return [x, round(y, 4), round(z, 4)]
TREE = {   # name: (parent, pivot)
    "gun_root": (None, pivot(620, 330)),
    "body": ("gun_root", pivot(470, 250)),
    "grip": ("body", pivot(600, 300)),
    "handguard": ("body", pivot(250, 270)),
    "muzzle": ("handguard", pivot(100, 238)),
    "flashlight": ("handguard", pivot(110, 276)),
    "foregrip": ("handguard", pivot(250, 298)),
    "front_sight": ("body", pivot(160, 200)),
    "rear_sight": ("body", pivot(580, 186)),
    "charging_handle": ("body", pivot(450, 258)),
    "trigger": ("body", pivot(543, 262)),
    "magazine": ("body", pivot(432, 310)),
    "stock": ("body", pivot(700, 214)),
}
GUID = {k: U("grp:"+k) for k in TREE}

# =========================================================================================== UV
def assign_uv(el, rng):
    verts = np.array(el["verts"]); faces = el["faces"]; groups = {}
    info = []
    for f, mat in faces:
        pts = verts[f]; n = np.zeros(3)
        for i in range(len(f)): n += np.cross(pts[i], pts[(i+1) % len(f)])
        ax = int(np.argmax(np.abs(n))); key = (ax, n[ax] > 0)
        if ax == 0: proj = [(p[2], -p[1]) for p in pts]
        elif ax == 1: proj = [(p[0], p[2]) for p in pts]
        else: proj = [(p[0], -p[1]) for p in pts]
        info.append((key, np.array(proj)*SCALE_PX)); groups.setdefault(key, []).append(info[-1][1])
    place = {}
    for key, lst in groups.items():
        allp = np.vstack(lst); mn, mx = allp.min(0), allp.max(0); span = mx-mn
        sc = min(1.0, 488/max(span.max(), 1e-6)); span *= sc
        place[key] = (mn, sc, rng.random(), rng.random(), span)
    mat0 = faces[0][1]; cx, cy = (mat0 % 4)*CELL, (mat0//4)*CELL
    out = []
    for (f, mat), (key, proj) in zip(faces, info):
        mn, sc, r1, r2, span = place[key]
        ox = cx + 12 + r1*max(0, CELL-24-span[0]); oy = cy + 12 + r2*max(0, CELL-24-span[1])
        out.append([[float(ox + (p[0]-mn[0])*sc), float(oy + (p[1]-mn[1])*sc)] for p in proj])
    return out

# =========================================================================================== TEXTURE
def fbm(rng, h, w, ny=4, nx=4, octs=5, gain=0.5):
    out = np.zeros((h, w)); amp, tot = 1.0, 0.0
    for o in range(octs):
        a, b = ny*2**o, nx*2**o
        g = rng.random((a+2, b+2))
        ys = np.linspace(0, a, h, endpoint=False); xs = np.linspace(0, b, w, endpoint=False)
        y0, x0 = ys.astype(int), xs.astype(int); fy, fx = ys-y0, xs-x0
        fy, fx = fy*fy*(3-2*fy), fx*fx*(3-2*fx)
        v = (g[np.ix_(y0, x0)]*(1-fy)[:, None]*(1-fx)[None, :] + g[np.ix_(y0+1, x0)]*fy[:, None]*(1-fx)[None, :] +
             g[np.ix_(y0, x0+1)]*(1-fy)[:, None]*fx[None, :] + g[np.ix_(y0+1, x0+1)]*fy[:, None]*fx[None, :])
        out += v*amp; tot += amp; amp *= gain
    return out/tot

def scratches(rng, n, length=(20, 160), width=1, h=CELL, w=CELL, ang=None):
    im = Image.new("L", (w, h), 0); d = ImageDraw.Draw(im)
    for _ in range(n):
        x, y = rng.random()*w, rng.random()*h; L = rng.uniform(*length)
        a = (rng.uniform(-0.3, 0.3) if ang is not None else rng.uniform(0, math.pi*2)) + (ang or 0)
        d.line([x, y, x+L*math.cos(a), y+L*math.sin(a)], fill=int(rng.uniform(90, 255)), width=width)
    return np.asarray(im.filter(ImageFilter.GaussianBlur(0.5)), float)/255

def blur(a, r): return np.asarray(Image.fromarray((np.clip(a, 0, 1)*255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(r)), float)/255
def mix(a, b, m): return a*(1-m[..., None]) + b*m[..., None]
def C(*v): return np.array(v, float)

def paint_cell(name, rng):
    h = w = CELL; yy, xx = np.mgrid[0:h, 0:w].astype(float)
    grain = (rng.random((h, w))-0.5)
    if name == "tan":
        base = C(0.86, 0.78, 0.58); lo = fbm(rng, h, w, 3, 3, 4); mid = fbm(rng, h, w, 9, 9, 4)
        col = base*(0.86+0.28*lo)[..., None]*(0.96+0.08*mid)[..., None]
        col = mix(col, C(0.63, 0.67, 0.53), np.clip((fbm(rng, h, w, 2, 2, 3)-0.55)*3, 0, 1)*0.7)   # 緑がかった褪色
        streak = fbm(rng, h, w, 2, 40, 3); col = mix(col, C(0.38, 0.31, 0.2), np.clip((streak-0.55)*2.5, 0, 1)*0.5)
        chip = fbm(rng, h, w, 14, 14, 4); m = (chip > 0.71).astype(float); m = blur(m, 0.8)
        rim = np.clip(blur(m, 3) - m, 0, 1)*3
        col = mix(col, C(0.36, 0.37, 0.4)*(0.8+0.4*fbm(rng, h, w, 20, 20, 2))[..., None], np.clip(m*1.5, 0, 1))
        col = mix(col, C(0.93, 0.88, 0.72), np.clip(rim, 0, 1)*0.5)
        sc = scratches(rng, 140, (15, 110)); col = mix(col, C(0.95, 0.9, 0.78), sc*0.45)
        sd = scratches(rng, 60, (10, 70)); col = mix(col, C(0.25, 0.2, 0.12), sd*0.5)
        col += grain[..., None]*0.05
    elif name == "dark":
        base = C(0.30, 0.32, 0.37); br = fbm(rng, h, w, 30, 3, 4)
        col = base*(0.75+0.5*br)[..., None]; col += grain[..., None]*0.03
        wear = (fbm(rng, h, w, 10, 10, 4) > 0.68).astype(float); wear = blur(wear, 1.0)
        col = mix(col, C(0.62, 0.64, 0.67), wear*0.5)
        col = mix(col, C(0.7, 0.72, 0.75), scratches(rng, 120, (10, 120))*0.5)
        col = mix(col, C(0.12, 0.12, 0.14), np.clip((fbm(rng, h, w, 3, 3, 3)-0.6)*2.5, 0, 1)*0.4)
    elif name == "steel":
        br = fbm(rng, h, w, 80, 2, 3); col = C(0.62, 0.63, 0.65)*(0.7+0.5*br)[..., None]
        col = mix(col, C(0.3, 0.3, 0.32), np.clip((fbm(rng, h, w, 5, 5, 4)-0.58)*3, 0, 1)*0.6)
        col = mix(col, C(0.95, 0.96, 0.97), scratches(rng, 160, (20, 200), ang=0.0)*0.6)
        col = mix(col, C(0.25, 0.25, 0.27), scratches(rng, 90, (10, 120))*0.5); col += grain[..., None]*0.03
    elif name == "rubber":
        col = C(0.30, 0.36, 0.30)*(0.7+0.6*fbm(rng, h, w, 40, 40, 3))[..., None]
        col = mix(col, C(0.38, 0.42, 0.36), np.clip((fbm(rng, h, w, 6, 6, 4)-0.66)*3, 0, 1)*0.5)
        col = mix(col, C(0.1, 0.12, 0.1), scratches(rng, 80, (8, 70))*0.5); col += grain[..., None]*0.05
    elif name == "red":
        col = C(0.62, 0.07, 0.07)*(0.8+0.4*fbm(rng, h, w, 6, 6, 4))[..., None]
        col = mix(col, C(0.9, 0.85, 0.8), np.clip((fbm(rng, h, w, 14, 14, 4)-0.7)*4, 0, 1)*0.7)
        col = mix(col, C(0.2, 0.2, 0.22), scratches(rng, 40, (8, 60))*0.4)
    elif name == "amber":
        col = C(0.95, 0.68, 0.08)*(0.85+0.3*fbm(rng, h, w, 6, 6, 3))[..., None]
        stripe = ((xx+yy)//28 % 2 == 0).astype(float)*0.0
        col = mix(col, C(0.08, 0.07, 0.05), ((xx+yy)//40 % 2 == 0).astype(float)*0.0)
        col = mix(col, C(0.4, 0.3, 0.1), scratches(rng, 40, (8, 60))*0.4)
    elif name == "black":
        col = C(0.13, 0.13, 0.15)*(0.7+0.7*fbm(rng, h, w, 30, 30, 3))[..., None]; col += grain[..., None]*0.03
        col = mix(col, C(0.3, 0.3, 0.32), scratches(rng, 70, (8, 80))*0.4)
    elif name == "mag":
        col = C(0.27, 0.29, 0.33)*(0.8+0.4*fbm(rng, h, w, 8, 8, 4))[..., None]
        pitch = 24.0
        row = np.floor(yy/(pitch*0.866)); ox = (row % 2)*pitch/2
        cxm = (np.floor((xx-ox)/pitch)+0.5)*pitch+ox; cym = (row+0.5)*pitch*0.866
        d = np.hypot(xx-cxm, yy-cym)
        hole = np.clip((8.5-d)/1.5, 0, 1); ring = np.clip((d-7.5)/1.0, 0, 1)*np.clip((11-d)/1.5, 0, 1)
        col = mix(col, C(0.01, 0.01, 0.015), hole); col = mix(col, C(0.38, 0.4, 0.44), ring*0.5)
        col = mix(col, C(0.6, 0.62, 0.65), scratches(rng, 80, (10, 100))*0.35)
        col = mix(col, C(0.05, 0.045, 0.04), np.clip((fbm(rng, h, w, 3, 3, 3)-0.55)*2.5, 0, 1)*0.5)
    elif name == "brass":
        col = C(0.72, 0.53, 0.22)*(0.7+0.5*fbm(rng, h, w, 20, 4, 3))[..., None]
    elif name == "glass":
        gr = (yy/h)[..., None]; col = C(0.03, 0.09, 0.16)*(1-gr) + C(0.1, 0.22, 0.3)*gr
        col = col*(0.85+0.3*fbm(rng, h, w, 4, 4, 3))[..., None]
        col = mix(col, C(0.7, 0.85, 0.95), np.clip(1-np.hypot(xx-h*0.3, yy-w*0.25)/60, 0, 1)*0.3)
    elif name == "emblem":
        col = C(0.66, 0.67, 0.69)*(0.8+0.4*fbm(rng, h, w, 20, 20, 3))[..., None]
        col = mix(col, C(0.15, 0.15, 0.17), scratches(rng, 60, (8, 60))*0.4)
    elif name == "knurl":
        col = C(0.32, 0.38, 0.32)
        u = (xx+yy)/7.0; v = (xx-yy)/7.0
        pat = (np.abs(np.sin(u*math.pi))*np.abs(np.sin(v*math.pi)))
        col = col*(0.55+0.7*pat)[..., None]*(0.8+0.4*fbm(rng, h, w, 10, 10, 3))[..., None]
        col = mix(col, C(0.4, 0.44, 0.38), np.clip((fbm(rng, h, w, 5, 5, 4)-0.68)*3, 0, 1)*0.4)
        col += grain[..., None]*0.04
    elif name == "chevron":
        col = C(0.30, 0.36, 0.31)*(0.8+0.4*fbm(rng, h, w, 8, 8, 4))[..., None]
        band = np.abs(((xx*0.5 + np.abs(yy-h/2))*0.5) % 22 - 11)       # chevron 溝
        col = col*(0.25+0.85*np.clip(band/3, 0, 1))[..., None]
        col = mix(col, C(0.42, 0.46, 0.4), scratches(rng, 60, (8, 60))*0.35)
    elif name == "white":
        col = C(0.86, 0.86, 0.82)*(0.85+0.3*fbm(rng, h, w, 6, 6, 3))[..., None]
        col = mix(col, C(0.3, 0.3, 0.3), scratches(rng, 50, (8, 50))*0.4)
    elif name == "polymer":
        col = C(0.26, 0.31, 0.28)*(0.7+0.6*fbm(rng, h, w, 22, 22, 4))[..., None]; col += grain[..., None]*0.04
        col = mix(col, C(0.44, 0.48, 0.44), np.clip((fbm(rng, h, w, 7, 7, 4)-0.66)*3, 0, 1)*0.5)
        col = mix(col, C(0.7, 0.72, 0.7), scratches(rng, 70, (8, 70))*0.35)
    else:   # grey
        col = C(0.5, 0.5, 0.52)*(0.8+0.4*fbm(rng, h, w, 10, 10, 4))[..., None]
    return np.clip(col, 0, 1)

def make_texture():
    rng = np.random.default_rng(7); atlas = np.zeros((RES, RES, 3))
    for name, idx in MAT.items():
        atlas[(idx//4)*CELL:(idx//4+1)*CELL, (idx % 4)*CELL:(idx % 4+1)*CELL] = paint_cell(name, rng)
    # 8bit (ごく軽い量子化でPNGを軽量化)
    arr = (np.clip(atlas, 0, 1)*255).astype(np.uint8)
    return Image.fromarray(arr, "RGB")

# =========================================================================================== ANIMATIONS
def kf(ch, t, v, interp="catmullrom"):
    return {"channel": ch, "data_points": [{"x": v[0], "y": v[1], "z": v[2]}], "uuid": U(f"kf{ch}{t}{v}{random.random()}"),
            "time": t, "color": -1, "interpolation": interp}

def anim(name, length, loop, tracks):
    animators = {}
    for g, frames in tracks.items():
        animators[GUID[g]] = {"name": g, "type": "bone", "keyframes": [kf(ch, t, v, i) for (ch, t, v, i) in frames]}
    return {"uuid": U("anim:"+name), "name": name, "loop": loop, "override": False, "length": length, "snapping": 24,
            "selected": False, "anim_time_update": "", "blend_weight": "", "start_delay": "", "loop_delay": "", "animators": animators}

def animations():
    L, C_ = "linear", "catmullrom"
    R = lambda t, v, i=C_: ("rotation", t, v, i)
    Pz = lambda t, v, i=C_: ("position", t, v, i)
    mag_dir = np.array([0.0, -0.88, 0.47])          # マガジン軸 (y, z 成分; 下方向へ抜ける)
    def md(d): return [0, round(float(mag_dir[1]*d), 3), round(float(mag_dir[2]*d), 3)]
    A = []
    A.append(anim("idle", 4.0, "loop", {"gun_root": [R(0,[0,0,0]), R(1,[0.6,0.5,0.4]), R(2,[0,0,0]), R(3,[-0.6,-0.5,-0.4]), R(4,[0,0,0]),
                                                    Pz(0,[0,0,0]), Pz(2,[0,0.35,0]), Pz(4,[0,0,0])]}))
    A.append(anim("fire", 0.2, "once", {
        "gun_root": [Pz(0,[0,0,0],L), Pz(0.04,[0,0.2,1.6],L), Pz(0.2,[0,0,0]), R(0,[0,0,0],L), R(0.04,[4.5,0.4,0],L), R(0.2,[0,0,0])],
        "trigger": [R(0,[0,0,0],L), R(0.03,[-22,0,0],L), R(0.15,[0,0,0])],
        "magazine": [Pz(0,[0,0,0],L), Pz(0.05,[0,-0.25,0.15],L), Pz(0.2,[0,0,0])],
        "charging_handle": [Pz(0,[0,0,0],L), Pz(0.04,[0,0,2.2],L), Pz(0.12,[0,0,0])],
        "stock": [Pz(0,[0,0,0],L), Pz(0.05,[0,0,0.3],L), Pz(0.2,[0,0,0])]}))
    A.append(anim("reload", 3.2, "once", {
        "gun_root": [R(0,[0,0,0]), R(0.5,[0,-8,14]), R(2.0,[0,-8,14]), R(2.6,[0,0,0]), R(3.2,[0,0,0])],
        "magazine": [Pz(0,[0,0,0]), Pz(0.6,[0,0,0]), Pz(0.9,md(5)), Pz(1.25,md(34)), Pz(1.5,md(34)), Pz(1.75,md(34)),
                     Pz(2.3,md(4)), Pz(2.45,md(0)), Pz(2.55,md(-0.4)), Pz(2.7,md(0)),
                     R(0,[0,0,0]), R(0.9,[0,0,0]), R(1.25,[0,0,35]), R(1.75,[0,0,35]), R(2.2,[0,0,0])],
        "charging_handle": [Pz(0,[0,0,0]), Pz(2.7,[0,0,0]), Pz(2.85,[0,0,2.6]), Pz(3.1,[0,0,0])],
        "trigger": [R(0,[0,0,0]), R(0.7,[0,0,0]), R(0.8,[-18,0,0]), R(1.0,[0,0,0])]}))
    A.append(anim("stock_toggle", 3.0, "loop", {
        "stock": [Pz(0,[0,0,0]), Pz(0.5,[0,0,0]), Pz(1.0,[0,0,-10]), Pz(2.0,[0,0,-10]), Pz(2.5,[0,0,0]), Pz(3.0,[0,0,0])]}))
    A.append(anim("foregrip_fold", 3.0, "loop", {
        "foregrip": [R(0,[0,0,0]), R(0.5,[0,0,0]), R(1.0,[90,0,0]), R(2.0,[90,0,0]), R(2.5,[0,0,0]), R(3.0,[0,0,0])]}))
    A.append(anim("inspect", 5.0, "once", {
        "gun_root": [R(0,[0,0,0]), R(0.8,[-6,-40,12]), R(2.0,[-8,-170,-10]), R(3.0,[10,-300,6]), R(4.0,[0,-360,0]), R(5.0,[0,-360,0]),
                     Pz(0,[0,0,0]), Pz(2.5,[0,2,0]), Pz(5,[0,0,0])],
        "charging_handle": [Pz(0,[0,0,0]), Pz(1.0,[0,0,0]), Pz(1.2,[0,0,2.6]), Pz(1.6,[0,0,0])],
        "magazine": [Pz(0,[0,0,0]), Pz(3.2,[0,0,0]), Pz(3.4,md(2.0)), Pz(3.6,md(0))]}))
    return A

# =========================================================================================== BUILD
def build():
    build_model()
    rng = np.random.default_rng(3)
    img = make_texture()
    img.save(os.path.join(HERE, "texture.png"), optimize=True)
    buf = io.BytesIO(); img.save(buf, "PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode()

    elements, children = [], {g: [] for g in TREE}
    for e in ELEMS:
        vk = {}; vdict = {}
        for i, v in enumerate(e["verts"]):
            key = f"v{i:03x}"; vk[i] = key; vdict[key] = [round(c, 4) for c in v]
        uvs = assign_uv(e, rng); faces = {}
        for fi, ((f, mat), uv) in enumerate(zip(e["faces"], uvs)):
            faces[f"f{fi}"] = {"uv": {vk[i]: [round(u[0], 3), round(u[1], 3)] for i, u in zip(f, uv)},
                               "vertices": [vk[i] for i in f], "texture": 0}
        uid = U("el:"+e["name"]+str(len(elements)))
        elements.append({"name": e["name"], "type": "mesh", "uuid": uid, "color": 0, "origin": [0, 0, 0], "rotation": [0, 0, 0],
                         "export": True, "visibility": True, "locked": False, "vertices": vdict, "faces": faces})
        children[e["group"]].append(uid)

    def node(g):
        return {"name": g, "origin": TREE[g][1], "rotation": [0, 0, 0], "color": 0, "uuid": GUID[g], "export": True,
                "isOpen": g in ("gun_root", "body"), "locked": False, "visibility": True, "autouv": 0,
                "children": [node(c) for c, (p, _) in TREE.items() if p == g] + children[g]}
    model = {
        "meta": {"format_version": "4.10", "model_format": "free", "box_uv": False},
        "name": "AXIA_SMG", "model_identifier": "axia_smg", "visible_box": [4, 4, 0], "variable_placeholders": "",
        "variable_placeholder_buttons": [], "timeline_setups": [], "unhandled_root_fields": {},
        "resolution": {"width": RES, "height": RES}, "elements": elements, "outliner": [node("gun_root")],
        "textures": [{"path": "", "name": "texture.png", "folder": "", "namespace": "", "id": "0", "width": RES, "height": RES,
                      "uv_width": RES, "uv_height": RES, "particle": False, "use_as_default": True, "layers_enabled": False,
                      "sync_to_project": "", "render_mode": "default", "render_sides": "auto", "frame_time": 1,
                      "frame_order_type": "loop", "frame_order": "", "frame_interpolate": False, "visible": True,
                      "internal": True, "saved": True, "uuid": U("tex0"), "source": "data:image/png;base64," + b64}],
        "animations": animations(),
    }
    with open(os.path.join(HERE, "model.bbmodel"), "w") as fp: json.dump(model, fp, separators=(",", ":"))
    nf = sum(len(e["faces"]) for e in ELEMS)
    print(f"elements={len(elements)} faces={nf} groups={len(TREE)} anims={len(model['animations'])} "
          f"texture={RES}x{RES} bbmodel={os.path.getsize(os.path.join(HERE,'model.bbmodel'))/1e6:.1f}MB")

if __name__ == "__main__":
    build()
