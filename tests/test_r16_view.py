"""R16: 3D 화면 품질. 소프트웨어 렌더러(raster-1.0)·미리보기 PNG·작업대 뷰어(view-2.0) 시험."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
import shapely
import trimesh
from shapely.ops import unary_union

from eqtwin.geom import raster
from eqtwin.geom.raster import Camera, Item, Renderer, feature_edges

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node") or "/opt/node22/bin/node"


def _iou_mask_vs_projection(r: Renderer, mesh: trimesh.Trimesh) -> float:
    """그림의 물체 가림 마스크 vs 같은 카메라로 투영한 삼각형 합집합(화소 중심 표본)."""
    p = r.project(np.asarray(mesh.vertices), r.W, r.H)[:, :2]
    poly = unary_union([shapely.Polygon(p[f]) for f in mesh.faces if shapely.Polygon(p[f]).area > 1e-9])
    ys, xs = np.mgrid[0:r.H, 0:r.W]
    inside = shapely.contains_xy(poly, xs.ravel() + 0.5, ys.ravel() + 0.5).reshape(r.H, r.W)
    inter = np.logical_and(inside, r.mask).sum()
    union = np.logical_or(inside, r.mask).sum()
    return inter / union


@pytest.mark.parametrize("shape", ["box", "cylinder"])
def test_raster_silhouette_matches_projection(shape):
    m = trimesh.creation.box((300, 120, 80)) if shape == "box" else trimesh.creation.cylinder(60, 200, sections=48)
    for view in ("front", "top", "side_right", "iso"):
        cam = Camera.named(view, ortho=view != "iso")
        r = Renderer([Item(np.asarray(m.vertices), np.asarray(m.faces), raster.unit_color(0))], 240, 180, cam,
                     ssaa=1, ground=False, edges=False)
        img = r.render()
        assert img.shape == (180, 240, 3) and img.dtype == np.uint8
        assert r.mask.sum() > 500
        assert _iou_mask_vs_projection(r, m) >= 0.97, (shape, view)


def test_feature_edges_box_and_cylinder():
    box = trimesh.creation.box((1, 2, 3))
    assert len(feature_edges(np.asarray(box.vertices), np.asarray(box.faces))) == 12
    cyl = trimesh.creation.cylinder(1, 2, sections=32)
    e = feature_edges(np.asarray(cyl.vertices), np.asarray(cyl.faces))
    # 옆면의 세로 모서리(이웃 면 11.25도)는 빠지고 위·아래 원 둘레만 남는다
    assert len(e) == 64


def test_opaque_and_highlight_dims_others():
    a = trimesh.creation.box((100, 100, 100))
    b = trimesh.creation.box((100, 100, 100))
    b.apply_translation((200, 0, 0))
    items = [Item(np.asarray(a.vertices), np.asarray(a.faces), raster.unit_color(0), key="A"),
             Item(np.asarray(b.vertices), np.asarray(b.faces), raster.unit_color(1), key="B")]
    r0 = Renderer(items, 200, 120, Camera.named("front", ortho=True), ssaa=1, ground=False, edges=False)
    base = r0.render()
    ca, cb = (np.round(r0.project(np.array([[0, -50, 0], [200, -50, 0]], float), 200, 120)[:, :2]).astype(int))
    items[0].highlight = True
    hl = Renderer(items, 200, 120, Camera.named("front", ortho=True), ssaa=1, ground=False, edges=False).render()
    # A 중심은 강조색 계열(빨강 > 파랑), B는 원래보다 밝다(옅게)
    pa, pb = hl[ca[1], ca[0]].astype(int), hl[cb[1], cb[0]].astype(int)
    assert r0.mask[ca[1], ca[0]] and r0.mask[cb[1], cb[0]]
    assert pa[0] > pa[2] + 60
    assert pb.sum() > base[cb[1], cb[0]].astype(int).sum() + 60


def test_ground_and_edges_drawn():
    m = trimesh.creation.box((300, 200, 100))
    it = [Item(np.asarray(m.vertices), np.asarray(m.faces), raster.unit_color(2))]
    plain = Renderer(it, 300, 220, Camera(), ssaa=1, ground=False, edges=False).render()
    full = Renderer(it, 300, 220, Camera(), ssaa=1).render()
    assert np.abs(full.astype(int) - plain.astype(int)).sum() > 0
    # 모서리 선은 짙다: 물체 안 어두운 화소가 생긴다
    dark = (full.astype(int).sum(axis=2) < 200)
    assert dark.sum() > 50


@pytest.fixture(scope="module")
def wb(tmp_path_factory):
    """mock M3 D0 1묶음을 작업대로 연다(규칙 + 정답 fixture, LLM 없음)."""
    from eqtwin.config import load_config
    from eqtwin.pipeline.session import RunOptions
    from eqtwin.ui.workbench import Workbench
    from mock.build import write_bundle
    root = tmp_path_factory.mktemp("r16")
    b = write_bundle(root, "m3", "d0", 0)
    w = Workbench(load_config(), root / "wb")
    w.open(b, RunOptions(llm="none", fixture=str(b / "labels.json")))
    assert w.res.spec is not None and w.res.spec.units
    return w


def test_preview_png_is_raster(wb, tmp_path):
    """preview.render_assembly(캡처·CLI build PNG)가 불투명 렌더로 그림을 만든다."""
    import matplotlib.image as mpimg

    from eqtwin.geom.preview import render_assembly
    asm = wb._assembly()
    out = render_assembly(asm, tmp_path / "p.png", px=400)
    img = mpimg.imread(out)
    assert img.shape[:2] == (300, 400)
    sel = render_assembly(asm, tmp_path / "s.png", px=400, highlight=[wb.res.spec.units[1].id], title="t")
    assert sel.exists() and sel.stat().st_size > 5000


def test_items_use_spec_unit_order_colors(wb):
    asm = wb._assembly()
    order = {u.id: i for i, u in enumerate(wb.res.spec.units)}
    items = raster.assembly_items(asm)
    assert len(items) == len(asm.order)
    for it in items:
        assert it.color == raster.unit_color(order[asm.nodes[it.key].unit.id])


def test_model_payload_has_color_index(wb):
    m = wb.model()
    order = {u.id: i for i, u in enumerate(wb.res.spec.units)}
    assert m["meshes"]
    for uid, me in m["meshes"].items():
        assert me["color_index"] == order[uid]


def test_capture_uses_raster(wb, tmp_path):
    out = wb.capture(tmp_path / "cap.png", unit=wb.res.spec.units[0].id)
    assert out.exists() and out.stat().st_size > 20000


@pytest.mark.skipif(not Path(NODE).exists(), reason="node 없음")
def test_viewer_js_helpers_and_palette_match():
    """viewer.js 순수 함수(모서리·법선·바닥·맞춤 거리)와 색표가 raster.py와 같다."""
    js = ROOT / "eqtwin" / "ui" / "static" / "viewer.js"
    script = f"""
const m = require({json.dumps(str(js))});
const v=[0,0,0,1,0,0,1,1,0,0,1,0,0,0,1,1,0,1,1,1,1,0,1,1];
const f=[0,2,1,0,3,2,4,5,6,4,6,7,0,1,5,0,5,4,1,2,6,1,6,5,2,3,7,2,7,6,3,0,4,3,4,7];
const g = m.buildGeometry(v, f);
const out = {{n: g.n, edges: g.ne / 2, nrm0: Array.from(g.nrm.slice(0, 3)),
  palette: m.UNIT_PALETTE, views: m.VIEWS, step: m.niceStep(154),
  fit: m.fitDist([0,0,0],[1,1,1], 1.0)}};
console.log(JSON.stringify(out));
"""
    r = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    assert o["n"] == 36 and o["edges"] == 12
    assert o["nrm0"] == [0, 0, -1]
    assert np.allclose(o["palette"], raster.UNIT_PALETTE)
    for k, (y, p) in Camera.VIEWS.items():
        assert abs(o["views"][k][0] - y) < 1e-9 and abs(o["views"][k][1] - p) < 2e-3
    assert o["step"] == 200
    hv = raster.FOV / 2
    assert abs(o["fit"] - 0.5 * math.sqrt(3) * 1.08 / math.sin(hv)) < 1e-9


@pytest.mark.skipif(not Path(NODE).exists(), reason="node 없음")
def test_viewer_js_runs_on_fake_webgl():
    """가짜 WebGL 문맥으로 setModel·시점 4종·강조·관절 갱신·클릭 선택을 끝까지 돌린다."""
    js = ROOT / "eqtwin" / "ui" / "static" / "viewer.js"
    r = subprocess.run([NODE, str(ROOT / "tests" / "js" / "smoke_viewer.js"), str(js)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    assert o["units"] == 2 and o["pick"] == "U02"
    # 한 번 그리기 = 바닥 판 + 격자 + 그림자 2 + 면 2 + 모서리 2
    assert o["total"] - o["draws"] >= 8 * 6
    assert np.allclose(o["colors"], raster.UNIT_PALETTE[:2])
    assert abs(o["yaw"] - Camera.VIEWS["iso"][0]) < 1e-9


def test_glb_render_matches_assembly(wb, tmp_path):
    """내보낸 glb를 다시 읽은 그림 = 조립에서 바로 그린 그림(같은 화소 마스크)."""
    asm = wb._assembly()
    glb = asm.export_glb(tmp_path / "a.glb")
    order = [u.id for u in wb.res.spec.units]
    gi = raster.glb_items(glb, unit_order=order)
    ai = raster.assembly_items(asm)
    assert sorted(i.key for i in gi) == sorted(i.key for i in ai)
    assert {i.key: i.color for i in gi} == {i.key: i.color for i in ai}
    ra = Renderer(ai, 200, 150, Camera(), ssaa=1)
    rg = Renderer(gi, 200, 150, Camera(), ssaa=1)
    a, g = ra.render(), rg.render()
    assert (ra.mask == rg.mask).mean() > 0.995
    assert np.abs(a.astype(int) - g.astype(int)).mean() < 2.0
