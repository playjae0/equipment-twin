"""mock 묶음 생성·검사.

묶음 폴더 `<kind>_<difficulty>_s<seed:03d>/`
- <도면 번호>.dxf : 시트별 도면
- spec.json       : 정답 설비 명세
- labels.json     : 자리별 정답 레이블 {"sites": {자리 id: {범위 id: 출력}}}
- manifest.json   : 파일별 sha256 (재생성 동일성 확인용)

범위 id: sheet:<도면 번호> / unit:<유닛 id> / equip:<설비 id>
자리 22~24(진단)는 오류 주입 시험(R7)에서, 자리 25(태그)는 실시간 회차에서 정답을 만든다.
"""
from __future__ import annotations

import hashlib
import io
import json
import random
from pathlib import Path
from typing import Dict, List

import ezdxf

from eqtwin.sites.io_models import OUTPUT_MODELS
from eqtwin.spec.validate import validate_spec

from . import GENERATOR_VERSION, gen_m1, gen_m2, gen_m3, gen_m4
from .common import Design
from .draw import SheetWriter
from .noise import style_for

GENERATORS = {"m1": gen_m1.build, "m2": gen_m2.build}          # D1 (R2 기준 해시 대상)
PART_GENERATORS = {"m3": gen_m3.build}                          # D3 형상 시험(R14)
SINGLE_GENERATORS = {"m4": gen_m4.build}                        # D4 단품 도면 시험(R17)
ALL_GENERATORS = {**GENERATORS, **PART_GENERATORS, **SINGLE_GENERATORS}
DIFFICULTIES = ("d0", "d1")


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


def _shape_params(u) -> Dict[str, float]:
    p = u.shape.params
    if u.shape.kind == "box":
        return {f"size[{i}]": float(v) for i, v in enumerate(p["size"])}
    if u.shape.kind == "cylinder":
        return {"radius": float(p["radius"]), "height": float(p["height"])}
    return {}


def unit_labels(design: Design, dim_links: Dict[str, List[dict]]) -> Dict[str, dict]:
    spec = design.spec
    out: Dict[str, dict] = {k: {} for k in ("S08", "S13", "S14", "S15", "S16", "S18", "S19", "S20", "S21")}
    for u in spec.units:
        sid = f"unit:{u.id}"
        part = design.parts[u.id]
        out["S08"][sid] = {"name": u.name, "function_class": u.function_class}
        out["S13"][sid] = {"shape": u.shape.model_dump()}
        links = dim_links.get(u.id, [])
        out["S14"][sid] = {"links": links}
        out["S15"][sid] = {"library_id": part.spec if part.standard else None, "params": {}}
        covered = {l["param"] for l in links}
        out["S16"][sid] = {"values": [{"param": k, "value": v, "method": "measured"}
                                      for k, v in _shape_params(u).items() if k not in covered]}
        out["S18"][sid] = {"pos": list(u.attach.pos), "rot": list(u.attach.rot)}
        out["S19"][sid] = {"parent": u.parent}
        j = u.joint
        out["S20"][sid] = {"type": j.type, "axis": list(j.axis) if j.axis else None}
        if j.type != "fixed":
            out["S21"][sid] = {"range": list(j.range), "home": j.home}
    return out


def _fix_class_order(doc) -> None:
    """ezdxf는 CLASSES 절을 set 순회 순서로 채워 PYTHONHASHSEED마다 바이트가 달라진다. 이름순으로 고정한다."""
    types = sorted(doc.entitydb.dxf_types_in_use())
    doc.entitydb.dxf_types_in_use = lambda: types


def _is_float_code(code: int) -> bool:
    return (10 <= code <= 59 or 110 <= code <= 149 or 210 <= code <= 239 or 460 <= code <= 469
            or 1010 <= code <= 1059)


def _normalize_floats(text: str, ndigits: int = 6) -> str:
    """실수 그룹 코드 값을 소수 6자리로 정규화한다.

    치수 화살표·문자 위치는 삼각함수로 계산되어 numpy·libm 버전에 따라 마지막 자리가 달라진다.
    (R2 CI에서 OS·버전별로 일부 seed의 해시가 달라 발견.) 6자리는 mm 도면에서 의미 없는 차이만 지운다.
    """
    lines = text.split("\n")
    for i in range(0, len(lines) - 1, 2):
        try:
            code = int(lines[i])
        except ValueError:
            continue
        if _is_float_code(code):
            try:
                v = float(lines[i + 1])
            except ValueError:
                continue
            t = f"{round(v, ndigits):.{ndigits}f}".rstrip("0").rstrip(".")
            lines[i + 1] = "0" if t in ("-0", "") else t
    return "\n".join(lines)


def render_bundle(kind: str, difficulty: str, seed: int) -> Dict[str, str]:
    """파일 이름 → 내용(문자열). 디스크에 쓰지 않으므로 같은 seed 재생성 비교에 그대로 쓴다."""
    design = ALL_GENERATORS[kind](seed)
    files: Dict[str, str] = {}
    sites: Dict[str, dict] = {}
    refs: List[dict] = []
    dim_links: Dict[str, List[dict]] = {}
    sheets_meta = []
    old = ezdxf.options.write_fixed_meta_data_for_testing
    ezdxf.options.write_fixed_meta_data_for_testing = True
    try:
        for sh in design.sheets:
            rng = random.Random(f"{kind}-{seed}-{difficulty}-{sh.sheet_no}")
            w = SheetWriter(design, sh, style_for(difficulty, rng), rng)
            doc = w.build()
            _fix_class_order(doc)
            buf = io.StringIO()
            doc.write(buf)
            files[f"{sh.sheet_no}.dxf"] = _normalize_floats(buf.getvalue())
            for site, val in w.sheet_labels().items():
                sites.setdefault(site, {}).update(val)
            refs += w.refs
            if sh.sheet_type == "ga":
                dim_links = w.dim_links
                sites.setdefault("S17", {})[f"equip:{design.spec.equipment.id}"] = w.axis_labels()
            sheets_meta.append({"sheet_no": sh.sheet_no, "file": f"{sh.sheet_no}.dxf", "type": sh.sheet_type,
                                "title": sh.title, "views": sh.views, "root_unit": sh.root_id})
    finally:
        ezdxf.options.write_fixed_meta_data_for_testing = old
    sites["S11"] = {f"equip:{design.spec.equipment.id}": {"refs": refs}}
    for site, val in unit_labels(design, dim_links).items():
        sites.setdefault(site, {}).update(val)
    ordered = {k: sites[k] for k in sorted(sites)}
    meta = {"generator": GENERATOR_VERSION, "kind": kind, "difficulty": difficulty, "seed": seed,
            "equipment_id": design.spec.equipment.id}
    files["spec.json"] = _dumps(design.spec.model_dump(mode="json"))
    files["labels.json"] = _dumps({"meta": meta, "sheets": sheets_meta, "sites": ordered})
    files["manifest.json"] = _dumps({"meta": meta, "files": {
        n: hashlib.sha256(c.encode("utf-8")).hexdigest() for n, c in sorted(files.items())}})
    return files


def bundle_name(kind: str, difficulty: str, seed: int) -> str:
    return f"{kind}_{difficulty}_s{seed:03d}"


def write_bundle(out_root: Path, kind: str, difficulty: str, seed: int) -> Path:
    d = Path(out_root) / bundle_name(kind, difficulty, seed)
    d.mkdir(parents=True, exist_ok=True)
    for name, content in render_bundle(kind, difficulty, seed).items():
        (d / name).write_bytes(content.encode("utf-8"))
    return d


# 검사 -------------------------------------------------------------------------
def _entity_ids(doc) -> Dict[str, str]:
    """엔티티 id → DXF 종류. 블록 삽입은 한 단계 전개한다."""
    ids: Dict[str, str] = {}
    for e in doc.modelspace():
        h = e.dxf.handle
        ids[h] = e.dxftype()
        if e.dxftype() == "INSERT":
            for be in doc.blocks.get(e.dxf.name):
                ids[f"{h}/{be.dxf.handle}"] = be.dxftype()
    return ids


def check_bundle(d: Path) -> Dict[str, object]:
    """묶음 1개 검사. 반환: 항목별 결과와 오류 목록."""
    d = Path(d)
    errors: List[str] = []
    man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    for name, h in man["files"].items():
        if hashlib.sha256((d / name).read_bytes()).hexdigest() != h:
            errors.append(f"hash 불일치: {name}")
    from eqtwin.spec.schema import EquipmentSpec
    spec = EquipmentSpec.model_validate_json((d / "spec.json").read_text(encoding="utf-8"))
    rep = validate_spec(spec)
    errors += [f"명세: {i.code} {i.message}" for i in rep.issues]
    labels = json.loads((d / "labels.json").read_text(encoding="utf-8"))
    n_labels = 0
    for site, scopes in labels["sites"].items():
        model = OUTPUT_MODELS[f"{site}Out"]
        for scope, val in scopes.items():
            n_labels += 1
            try:
                model.model_validate(val)
            except Exception as e:  # noqa: BLE001
                errors.append(f"레이블 계약: {site} {scope}: {e}")
    audit_errors = 0
    n_entities = 0
    for sh in labels["sheets"]:
        doc = ezdxf.readfile(d / sh["file"])
        aud = doc.audit()
        audit_errors += len(aud.errors)
        ids = _entity_ids(doc)
        n_entities += len(ids)
        sid = f"sheet:{sh['sheet_no']}"
        for u in labels["sites"]["S07"][sid]["units"]:
            for v, lst in u["view_entities"].items():
                for eid in lst:
                    if eid not in ids:
                        errors.append(f"S07 엔티티 없음: {sh['sheet_no']} {u['unit_key']} {v} {eid}")
        if sh["type"] == "ga":
            for scope, val in labels["sites"]["S14"].items():
                for l in val["links"]:
                    if ids.get(l["dim_id"]) != "DIMENSION":
                        errors.append(f"S14 치수 없음: {scope} {l['dim_id']}")
        n_units = len({u["unit_key"].split("@")[0] for u in labels["sites"]["S07"][sid]["units"]})
        n_need = 0 if sh.get("type") == "part" else n_units      # 단품 도면은 풍선이 없다
        if len(labels["sites"]["S10"][sid]["links"]) != n_need:
            errors.append(f"S10 풍선 수 불일치: {sh['sheet_no']}")
    for r in labels["sites"]["S11"][f"equip:{labels['meta']['equipment_id']}"]["refs"]:
        doc_ids = _entity_ids(ezdxf.readfile(d / f"{r['source_sheet']}.dxf"))
        if doc_ids.get(r["marker"]) != "TEXT":
            errors.append(f"S11 표지 없음: {r['marker']}")
    return {"bundle": d.name, "audit_errors": audit_errors, "spec_ok": rep.ok, "labels": n_labels,
            "entities": n_entities, "errors": errors, "ok": not errors and audit_errors == 0}


def regen_identical(kind: str, difficulty: str, seed: int) -> bool:
    a = render_bundle(kind, difficulty, seed)
    b = render_bundle(kind, difficulty, seed)
    return a == b


def regen_matches_disk(d: Path) -> bool:
    """디스크에 쓴 묶음을 manifest의 meta로 다시 만들어 바이트 단위로 대조한다(다른 프로세스·OS 간 재생성 확인)."""
    d = Path(d)
    meta = json.loads((d / "manifest.json").read_text(encoding="utf-8"))["meta"]
    files = render_bundle(meta["kind"], meta["difficulty"], int(meta["seed"]))
    return all((d / n).read_bytes() == c.encode("utf-8") for n, c in files.items())


def parse_seeds(text: str) -> List[int]:
    """'0-9', '3', '0,2,5' 형식."""
    out: List[int] = []
    for part in str(text).split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            out += list(range(int(a), int(b) + 1))
        elif part:
            out.append(int(part))
    return out


GOLDEN_PATH = Path(__file__).resolve().parent.parent / "tests" / "data" / "r2_golden.json"
GOLDEN_D3_PATH = Path(__file__).resolve().parent.parent / "tests" / "data" / "r14_golden.json"
D3_SEEDS = range(20)


def write_golden(path: Path = GOLDEN_PATH, kinds=None, seeds=range(10)) -> Path:
    """기준 해시 파일 재생성: 종류·난이도별 seed의 manifest.json sha256. 기본 = D1(M1·M2 seed 0~9)."""
    kinds = list(kinds or GENERATORS)
    g = {bundle_name(k, d, s): hashlib.sha256(render_bundle(k, d, s)["manifest.json"].encode("utf-8")).hexdigest()
         for k in kinds for d in DIFFICULTIES for s in seeds}
    note = ("manifest.json sha256. 생성기 출력이 바뀌면 GENERATOR_VERSION을 올리고 다시 만든다: "
            "python -c \"from mock.build import write_golden; write_golden()\"")
    path.write_text(json.dumps({"generator": GENERATOR_VERSION, "note": note, "bundles": g},
                               ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def write_golden_d3(path: Path = GOLDEN_D3_PATH) -> Path:
    """D3(M3 × d0·d1 × seed 0~19) 기준 해시."""
    return write_golden(path, kinds=list(PART_GENERATORS), seeds=D3_SEEDS)
