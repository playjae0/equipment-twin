"""R16 확인 그림: 같은 mock 설비를 '이전(R14 상자 형상 + matplotlib 반투명)'과 '이후(R15 윤곽 형상 + raster 불투명)'로 그린다.

    PYTHONPATH=. python mock/capture_r16.py OUT_DIR

그림은 소프트웨어 렌더러(eqtwin/geom/raster.py)로 만든다. 작업대 화면은 같은 규칙의 WebGL(viewer.js)이 그리며,
브라우저 표시는 사내 점검표(docs/handoff/07)로 확인한다.
"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _open(root: Path, machine: str, diff: str = "d0", seed: int = 0):
    from eqtwin.config import load_config
    from eqtwin.pipeline.session import RunOptions
    from eqtwin.ui.workbench import Workbench
    from mock.build import write_bundle
    b = write_bundle(root, machine, diff, seed)
    wb = Workbench(load_config(), root / f"wb_{machine}")
    wb.open(b, RunOptions(llm="none", fixture=str(b / "labels.json")))
    return wb


def boxed(spec):
    """R14까지의 모습: 윤곽 형상(prism·lathe·hull)을 같은 크기의 상자로 바꾼 명세."""
    from eqtwin.geom.build import shape_mesh_local
    s = copy.deepcopy(spec)
    for u in s.units:
        if u.shape.kind in ("prism", "lathe", "hull"):
            m = shape_mesh_local(u.shape.model_dump())
            ext = (m.bounds[1] - m.bounds[0]).tolist()
            u.shape.kind = "box"
            u.shape.params = {"size": [round(float(x), 3) for x in ext]}
    return s


def old_matplotlib(asm, out: Path, highlight=(), px=1200, title=""):
    """R15까지의 preview.render_assembly(반투명 Poly3DCollection) 그대로."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    hl = set(highlight)
    fig = plt.figure(figsize=(px / 100, px / 100 * 0.75), dpi=100)
    ax = fig.add_subplot(projection="3d")
    for key in asm.order:
        m = asm.world_mesh(key)
        on = key in hl or asm.nodes[key].unit.id in hl
        ax.add_collection3d(Poly3DCollection(m.vertices[m.faces], linewidths=0.05,
                                             facecolor=(0.9, 0.2, 0.2, 0.9) if on else (0.55, 0.65, 0.8, 0.35),
                                             edgecolor=(0.2, 0.2, 0.3, 0.15)))
    lo, hi = asm.bounds()
    span = float((hi - lo).max())
    c = (lo + hi) / 2
    for setter, i in ((ax.set_xlim, 0), (ax.set_ylim, 1), (ax.set_zlim, 2)):
        setter(c[i] - span / 2, c[i] + span / 2)
    ax.set_box_aspect((1, 1, 1))
    ax.view_init(elev=22, azim=-60)
    if title:
        ax.set_title(title, fontsize=9)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)
    return out


def main(out_dir: Path) -> dict:
    from eqtwin import __version__
    from eqtwin.geom.build import Assembly
    from eqtwin.geom.preview import render_assembly
    out_dir.mkdir(parents=True, exist_ok=True)
    log = {"version": __version__, "renderer": "raster-1.0 (numpy z-버퍼, 브라우저 아님)", "images": []}

    def rec(path, what, sec):
        log["images"].append({"file": path.name, "what": what, "sec": round(sec, 1)})

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        wb = _open(td, "m3")
        spec = wb.res.spec
        new = Assembly(spec)
        old = Assembly(boxed(spec))
        # 선택 강조 예: 회전체(모터 등) → 각기둥 → 윤곽 교차 순으로 첫 유닛
        sel = next((u.id for k in ("lathe", "prism", "hull") for u in spec.units if u.shape.kind == k),
                   spec.units[0].id)
        t = time.time()
        rec(old_matplotlib(old, out_dir / "m3_before_box_matplotlib.png", title="이전: 상자 형상 + 반투명"),
            "이전(R14 상자 + matplotlib 반투명)", time.time() - t)
        t = time.time()
        rec(render_assembly(old, out_dir / "m3_box_raster.png", px=1200), "중간(상자 형상 + 새 렌더)", time.time() - t)
        t = time.time()
        rec(render_assembly(new, out_dir / "m3_after_iso.png", px=1200), "이후(윤곽 형상 + 새 렌더) 등각", time.time() - t)
        from eqtwin.geom.raster import glb_items, render_glb_png
        glb = new.export_glb(td / "m3.glb")
        t = time.time()
        rec(render_glb_png(glb, out_dir / "m3_after_glb.png", unit_order=[u.id for u in spec.units]),
            "이후: 내보낸 glb 파일을 다시 읽어 그린 그림", time.time() - t)
        log["m3_glb"] = {"bytes": glb.stat().st_size, "nodes": len(glb_items(glb))}
        t = time.time()
        rec(render_assembly(new, out_dir / "m3_after_select.png", px=1200, highlight=[sel]),
            f"이후: {sel} 선택 강조", time.time() - t)
        for v in ("front", "top", "side_right"):
            t = time.time()
            rec(render_assembly(new, out_dir / f"m3_after_{v}.png", px=900, view=v), f"이후 {v}", time.time() - t)
        t = time.time()
        rec(wb.capture(out_dir / f"workbench_{__version__}.png", unit=sel), "작업대 3분할 캡처(3D 칸 = 새 렌더)",
            time.time() - t)
        log["m3"] = {"units": len(spec.units), "kinds": sorted({u.shape.kind for u in spec.units}),
                     "faces": int(sum(len(new.world_mesh(k).faces) for k in new.order)), "selected": sel}
        for mc in ("m1", "m2"):
            w = _open(td, mc)
            t = time.time()
            rec(render_assembly(Assembly(w.res.spec), out_dir / f"{mc}_after_iso.png", px=1000),
                f"{mc.upper()} 이후 등각", time.time() - t)
    (out_dir / "captures.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    return log


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1] if len(sys.argv) > 1 else "runs/captures_r16")), ensure_ascii=False,
                     indent=1))
