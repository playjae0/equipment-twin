"""디지털 트윈 장면(R30): assembly.glb(설비 → 유닛 → 부품 노드) → 화면 뷰어 자료, 태그 연결표, 상태 신호.

선택 정보(태그 CSV·신호)가 없거나 맞지 않아도 장면은 끝까지 뜬다. 경고만 남긴다(원칙 8).
- 태그 CSV: node_id,tag[,label,warn,alarm]. 같은 노드에 태그 여러 개면 첫 줄. 없는 노드의 태그 → tag_no_node,
  태그 없는 노드 → node_no_tag, 숫자가 아닌 기준값 → bad_threshold(기준 없이 표시).
- 신호: 가짜 신호(태그마다 정해진 주기·위상의 사인 + 가끔 튀는 값, 시각 t로 재현) 또는 스냅숏 CSV(tag,value).
- 상태: value ≥ alarm → alarm, ≥ warn → warn, 그 밖 normal, 값 없음 → no_value, 태그 없음 → none.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

STATE_COLORS = {"normal": [0.20, 0.66, 0.33], "warn": [0.98, 0.70, 0.10], "alarm": [0.86, 0.20, 0.18],
                "no_value": [0.62, 0.62, 0.66], "none": None}
MM = 1000.0          # glb m → 화면 mm


def find_glb(path: Path) -> Path:
    p = Path(path)
    if p.is_dir():
        for c in (p / "assembly.glb", p / "twin.glb", p / "photo.glb", p / "assembly" / "assembly.glb"):
            if c.exists():
                return c
        cands = sorted(p.glob("*.glb")) or sorted(q for q in p.glob("*/*.glb") if not q.parent.name.startswith("_"))
        if cands:
            return cands[0]
        raise FileNotFoundError(f"glb 없음: {p}")
    return p


def _read_glb(path: Path) -> Tuple[dict, bytes]:
    b = Path(path).read_bytes()
    if b[:4] != b"glTF":
        raise ValueError("glb 형식이 아님")
    n = struct.unpack("<I", b[12:16])[0]
    js = json.loads(b[20:20 + n].decode("utf-8"))
    off = 20 + n
    blob = b""
    if off + 8 <= len(b):
        m = struct.unpack("<I", b[off:off + 4])[0]
        blob = b[off + 8:off + 8 + m]
    return js, blob


def _accessor(js: dict, blob: bytes, i: int) -> list:
    a = js["accessors"][i]
    bv = js["bufferViews"][a["bufferView"]]
    comp = {5126: ("f", 4), 5125: ("I", 4), 5123: ("H", 2), 5121: ("B", 1)}[a["componentType"]]
    ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
    cnt = a["count"] * ncomp
    start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    return list(struct.unpack(f"<{cnt}{comp[0]}", blob[start:start + cnt * comp[1]]))


def load_scene(path: Path) -> dict:
    """glb → {nodes: [{id, name, extras, parent, path}], payload: 뷰어 자료(mm)}. 노드 이동량은 부모까지 더한다."""
    js, blob = _read_glb(find_glb(path))
    nodes = js.get("nodes", [])
    roots = js.get("scenes", [{}])[js.get("scene", 0)].get("nodes", list(range(len(nodes))))
    out_nodes: List[dict] = []
    meshes: Dict[str, dict] = {}
    inst = []
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    seen_ids: Dict[str, int] = {}

    def walk(i: int, parent: Optional[str], t0: List[float], names: List[str]):
        n = nodes[i]
        t = [t0[k] + (n.get("translation") or [0, 0, 0])[k] for k in range(3)]
        ex = n.get("extras") or {}
        nid = str(ex.get("id") or n.get("name") or f"N{i}")
        if nid in seen_ids:                       # 같은 ID가 또 있으면 뒤에 번호
            seen_ids[nid] += 1
            nid = f"{nid}#{seen_ids[nid]}"
        else:
            seen_ids[nid] = 1
        rec = {"id": nid, "name": n.get("name", ""), "extras": ex, "parent": parent,
               "path": names + [n.get("name", nid)], "has_mesh": "mesh" in n}
        out_nodes.append(rec)
        if "mesh" in n:
            pr = js["meshes"][n["mesh"]]["primitives"][0]
            pos = _accessor(js, blob, pr["attributes"]["POSITION"])
            idx = _accessor(js, blob, pr["indices"]) if "indices" in pr else list(range(len(pos) // 3))
            v = [round(c * MM, 4) for c in pos]
            meshes[nid] = {"v": v, "f": idx, "class": "part", "color_index": len(meshes)}
            m = [1.0, 0, 0, t[0] * MM, 0, 1.0, 0, t[1] * MM, 0, 0, 1.0, t[2] * MM, 0, 0, 0, 1.0]
            inst.append({"key": nid, "unit": nid, "m": m})
            for k in range(3):
                cs = v[k::3]
                lo[k] = min(lo[k], min(cs) + t[k] * MM)
                hi[k] = max(hi[k], max(cs) + t[k] * MM)
        for c in n.get("children", []):
            walk(c, nid, t, rec["path"])
    for r in roots:
        walk(r, None, [0.0, 0.0, 0.0], [])
    bounds = [[round(x, 4) for x in lo], [round(x, 4) for x in hi]] if inst else [[0, 0, 0], [1, 1, 1]]
    return {"nodes": out_nodes, "payload": {"meshes": meshes, "instances": inst, "bounds": bounds, "joints": []}}


# ---- 태그 연결표 ------------------------------------------------------------------------------------------
def _num(x) -> Optional[float]:
    try:
        return float(str(x).strip()) if str(x).strip() != "" else None
    except ValueError:
        return float("nan")


def read_tags(path: Optional[Path], node_ids: List[str]) -> Tuple[Dict[str, dict], List[dict]]:
    """CSV → {node_id: {tag, label, warn, alarm}}, 경고. 파일이 없거나 비어도 빈 표 + 경고."""
    warns: List[dict] = []
    table: Dict[str, dict] = {}
    if not path:
        warns.append({"code": "no_tag_table"})
    elif not Path(path).exists():
        warns.append({"code": "tag_table_missing"})
    else:
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        ids = set(node_ids)
        for k, r in enumerate(rows, 2):
            r = {str(a or "").strip().lower(): str(b or "").strip() for a, b in r.items()}
            nid, tag = r.get("node_id", ""), r.get("tag", "")
            if nid and not tag:          # 틀의 빈 태그 칸 = 아직 연결 안 함(아래 node_no_tag로만 알림)
                if any(r.get(c) for c in ("label", "warn", "alarm")):
                    warns.append({"code": "bad_row", "line": k})     # 기준값·이름은 있는데 태그가 빔
                continue
            if not nid:
                if tag or any(r.values()):
                    warns.append({"code": "bad_row", "line": k})
                continue
            if nid not in ids:
                warns.append({"code": "tag_no_node", "line": k, "tag": tag})
                continue
            if nid in table:
                warns.append({"code": "duplicate_node", "line": k})
                continue
            w, a = _num(r.get("warn")), _num(r.get("alarm"))
            if (w is not None and math.isnan(w)) or (a is not None and math.isnan(a)):
                warns.append({"code": "bad_threshold", "line": k})
                w = None if w is not None and math.isnan(w) else w
                a = None if a is not None and math.isnan(a) else a
            table[nid] = {"tag": tag, "label": r.get("label", ""), "warn": w, "alarm": a}
    for nid in node_ids:
        if nid not in table:
            warns.append({"code": "node_no_tag", "node": nid})
    return table, warns


def write_tag_template(nodes: List[dict], path: Path) -> Path:
    """부품 노드(메시 있는 노드)마다 한 줄: node_id,name,dwg_no,tag,label,warn,alarm. 태그 칸은 비워 둔다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["node_id", "name", "dwg_no", "tag", "label", "warn", "alarm"])
        for n in nodes:
            if n["has_mesh"]:
                w.writerow([n["id"], n["name"], n["extras"].get("dwg_no", ""), "", "", "", ""])
    return path


# ---- 신호·상태 --------------------------------------------------------------------------------------------
def fake_value(tag: str, t: float) -> float:
    """태그마다 정해진 주기(20~60 s)·위상의 사인(0~100) + 주기마다 한 번 튀는 값. 같은 (tag, t)면 같은 값."""
    h = hashlib.sha1(tag.encode("utf-8")).digest()
    period = 20.0 + h[0] % 41
    phase = (h[1] / 255.0) * 2 * math.pi
    base = 50.0 + 35.0 * math.sin(2 * math.pi * t / period + phase)
    k = int(t // period)
    spike = hashlib.sha1(f"{tag}:{k}".encode("utf-8")).digest()[0] < 40 and (t % period) < 3.0
    return round(min(100.0, base + (30.0 if spike else 0.0)), 2)


def read_snapshot(path: Optional[Path]) -> Tuple[Dict[str, float], List[dict]]:
    if not path:
        return {}, []
    if not Path(path).exists():
        return {}, [{"code": "signal_file_missing"}]
    vals, warns = {}, []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for k, r in enumerate(csv.DictReader(f), 2):
            r = {str(a or "").strip().lower(): str(b or "").strip() for a, b in r.items()}
            v = _num(r.get("value"))
            if not r.get("tag") or v is None or math.isnan(v):
                warns.append({"code": "bad_signal_row", "line": k})
                continue
            vals[r["tag"]] = v
    return vals, warns


def state_of(value: Optional[float], warn: Optional[float], alarm: Optional[float]) -> str:
    if value is None:
        return "no_value"
    if alarm is not None and value >= alarm:
        return "alarm"
    if warn is not None and value >= warn:
        return "warn"
    return "normal"


class Twin:
    """장면 + 연결표 + 신호. state(t)는 노드마다 {tag, value, state, color}."""

    def __init__(self, glb: Path, tags: Optional[Path] = None, signals: Optional[Path] = None,
                 default_warn: float = 75.0, default_alarm: float = 90.0):
        self.scene = load_scene(glb)
        self.part_ids = [n["id"] for n in self.scene["nodes"] if n["has_mesh"]]
        self.table, self.warnings = read_tags(tags, self.part_ids)
        self.snapshot, w = read_snapshot(signals)
        self.warnings += w
        self.mode = "snapshot" if signals else "fake"
        self.dw, self.da = default_warn, default_alarm
        for nid, r in self.table.items():
            if self.mode == "snapshot" and r["tag"] not in self.snapshot:
                self.warnings.append({"code": "tag_no_signal", "node": nid})

    def info(self, nid: str) -> dict:
        n = next((x for x in self.scene["nodes"] if x["id"] == nid), None)
        if n is None:
            return {"id": nid, "found": False}
        ex = n["extras"]
        return {"id": nid, "found": True, "name": n["name"], "path": n["path"],
                "dwg_no": ex.get("dwg_no", ""), "rev": ex.get("rev", ""), "item_no": ex.get("item_no", ""),
                "source": ex.get("source", ""), "grade": ex.get("grade", ""), "reasons": ex.get("reasons", []),
                "tag": (self.table.get(nid) or {}).get("tag", ""), **self._limits(nid)}

    def _limits(self, nid: str) -> dict:
        """상태 기준: 태그 표의 warn·alarm, 비었으면 기본값(어느 쪽인지도)."""
        r = self.table.get(nid)
        if not r:
            return {}
        return {"warn": r["warn"] if r["warn"] is not None else self.dw, "alarm": r["alarm"] if r["alarm"] is not None else self.da,
                "limits_default": r["warn"] is None and r["alarm"] is None}

    def state(self, t: float) -> dict:
        out = {}
        for nid in self.part_ids:
            r = self.table.get(nid)
            if r is None:
                out[nid] = {"tag": "", "value": None, "state": "none", "color": None}
                continue
            v = self.snapshot.get(r["tag"]) if self.mode == "snapshot" else fake_value(r["tag"], t)
            st = state_of(v, r["warn"] if r["warn"] is not None else self.dw,
                          r["alarm"] if r["alarm"] is not None else self.da)
            out[nid] = {"tag": r["tag"], "label": r["label"], "value": v, "state": st, "color": STATE_COLORS[st]}
        return {"t": t, "mode": self.mode, "nodes": out,
                "counts": {s: sum(1 for x in out.values() if x["state"] == s) for s in STATE_COLORS}}
