"""부품 하나: S2 코드 작성 → S4 실행(오류 수정 최대 2회) → S5 투영 대조 → S6 수정(최대 3회) → 최선 후보.

부품당 호출 상한 = S2 1 + 실행 오류 수정 2 + S6 3(설정으로 바꿈). 각 호출은 이력 없이 시스템 + 이번 입력만 보낸다.
결과는 마지막 시도가 아니라 S5 점수가 가장 높은(통과 우선) 후보다. 선택 정보가 없거나 단계가 실패해도
끝까지 가서 결과 코드(MODEL_PASS·MODEL_BEST·MODEL_FAIL·LLM_UNSET)와 이유를 남긴다(계획서 09 원칙 8).
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from ..cad import export as E
from ..cad.sandbox import run_code
from ..llm.answers import extract_code, extract_json
from ..llm.calls import Caller
from ..llm.clients import ExchangePending
from . import prompt as P
from .verify import verify

LIMITS = {"exec_fix": 2, "shape_fix": 3, "timeout_s": 60.0, "fewshot": True}


def _issue_keys(v: dict) -> List[str]:
    return [n.split(":")[0] + ":" + n.split("가 ")[0][-40:] for n in v.get("notes", [])]


def run_part(part: dict, caller: Optional[Caller], out_dir: Path, limits: Optional[dict] = None,
             log: Callable[[str], None] = lambda s: None, sheet: Optional[dict] = None, init: Optional[dict] = None) -> dict:
    lim = dict(LIMITS, **(limits or {}))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    sm = part["summary"]
    res = {"part": f"{part['sheet']}.{part['part']}", "code": None, "attempts": [], "best": None,
           "calls": {"S2": 0, "exec_fix": 0, "shape_fix": 0}, "warnings": []}
    res["reasons"] = _reasons(part, sheet)
    if init:
        res["init"] = init   # 장면 → CAD 모드(계획서 11 P4): S2에 넣은 초기 조건
    t0 = time.time()
    if caller is None:
        res.update(code="LLM_UNSET", seconds=0.0)
        _write(out, res)
        return res
    try:
        text = caller.call("S2", P.GUIDES, P.s2_user(sm, lim["fewshot"], part.get("geom"), init))
    except ExchangePending:
        raise
    except Exception as e:   # noqa: BLE001 - 호출 실패는 결과 코드로
        res.update(code="MODEL_FAIL", reason=f"S2 호출 실패: {type(e).__name__}", seconds=round(time.time() - t0, 2))
        _write(out, res)
        return res
    res["calls"]["S2"] = 1
    code, why = extract_code(text)
    plan, _ = extract_json(text)
    seen_issues: Dict[str, int] = {}
    k = 0
    while True:
        k += 1
        att = {"n": k, "plan": plan if isinstance(plan, dict) else None}
        if code is None:
            err = {"kind": "format", "type": "NoCode", "line": None, "message": why or "코드 없음"}
            att["run"] = {"ok": False, "error": err}
        else:
            (out / f"attempt{k}.py").write_text(code, encoding="utf-8")
            r = run_code(code, part["dwg"], out / f"run{k}", timeout_s=lim["timeout_s"])
            att["run"] = {"ok": r.ok, "error": r.error, "seconds": round(r.seconds, 2),
                          "warnings": (r.stats or {}).get("warnings", [])}
            if r.ok:
                shape = E.to_origin(E.load(r.brep))
                v = verify(part, shape)
                (out / f"verify{k}.json").write_text(json.dumps(v, ensure_ascii=False, indent=1), encoding="utf-8")
                att.update(verify={kk: v[kk] for kk in ("pass", "score", "geom_score", "dims_ok", "dims_checked")},
                           brep=r.brep, code_file=f"attempt{k}.py")
                res["attempts"].append(att)
                log(f"  {res['part']} 시도 {k}: S5 {'통과' if v['pass'] else '미통과'} 점수 {v['score']}")
                if v["pass"]:
                    break
                if res["calls"]["shape_fix"] >= lim["shape_fix"]:
                    break
                keys = _issue_keys(v)
                rep = [kk for kk in keys if seen_issues.get(kk)]
                for kk in keys:
                    seen_issues[kk] = seen_issues.get(kk, 0) + 1
                try:
                    text = caller.call("S6", P.GUIDES, P.shape_fix_user(sm, code, v, rep, part.get("geom")))
                except ExchangePending:
                    raise
                except Exception as e:   # noqa: BLE001
                    res["warnings"].append({"code": "s6_call_failed", "error": type(e).__name__})
                    break
                res["calls"]["shape_fix"] += 1
                code, why = extract_code(text)
                plan, _ = extract_json(text)
                continue
            err = r.error or {}
        res["attempts"].append(att)
        log(f"  {res['part']} 시도 {k}: 실행 실패 {err.get('type')} {str(err.get('message', ''))[:80]}")
        if res["calls"]["exec_fix"] >= lim["exec_fix"]:
            break
        try:
            text = caller.call("S4fix", P.GUIDES, P.exec_fix_user(sm, code or "", err, part.get("geom")))
        except ExchangePending:
            raise
        except Exception as e:   # noqa: BLE001
            res["warnings"].append({"code": "exec_fix_call_failed", "error": type(e).__name__})
            break
        res["calls"]["exec_fix"] += 1
        code, why = extract_code(text)
        plan, _ = extract_json(text)
    cands = [a for a in res["attempts"] if a.get("verify")]
    if cands:
        best = max(cands, key=lambda a: (a["verify"]["pass"], a["verify"]["score"], -a["n"]))
        res["best"] = best["n"]
        res["code"] = "MODEL_PASS" if best["verify"]["pass"] else "MODEL_BEST"
        code_best = (out / best["code_file"]).read_text(encoding="utf-8")
        (out / "model.py").write_text(code_best, encoding="utf-8")
        (out / "verify.json").write_text((out / f"verify{best['n']}.json").read_text(encoding="utf-8"), encoding="utf-8")
        shape = E.to_origin(E.load(best["brep"]))
        try:
            E.write_step(shape, out / "model.step")
            E.write_glb([(res["part"], shape)], out / "model.glb")
        except Exception as e:   # noqa: BLE001 - 내보내기는 보조
            res["warnings"].append({"code": "export_failed", "error": type(e).__name__})
    else:
        res["code"] = "MODEL_FAIL"
        res["reason"] = "실행된 후보 없음"
    res["seconds"] = round(time.time() - t0, 2)
    _write(out, res)
    return res


def _reasons(part: dict, sheet: Optional[dict] = None) -> List[dict]:
    from .reasons import part_reasons
    try:
        return part_reasons(part, sheet)
    except Exception:   # noqa: BLE001 - 보조 정보
        return []


def run_code_part(part: dict, code: str, out_dir: Path, timeout_s: float = 60.0, source: str = "human",
                  sheet: Optional[dict] = None) -> dict:
    """사람이 고친(또는 이전) 코드로 S4 실행 → S5 대조만. LLM 호출 없음. 결과 파일은 run_part와 같다."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    prev = json.loads((out / "result.json").read_text(encoding="utf-8")) if (out / "result.json").exists() else None
    n = 1 + max([a["n"] for a in (prev or {}).get("attempts", [])] or [0])
    res = {"part": f"{part['sheet']}.{part['part']}", "code": None, "attempts": list((prev or {}).get("attempts", [])),
           "best": None, "calls": (prev or {}).get("calls", {"S2": 0, "exec_fix": 0, "shape_fix": 0}),
           "warnings": [], "reasons": _reasons(part, sheet), "source": source}
    (out / f"attempt{n}.py").write_text(code, encoding="utf-8")
    r = run_code(code, part["dwg"], out / f"run{n}", timeout_s=timeout_s)
    att = {"n": n, "source": source, "run": {"ok": r.ok, "error": r.error, "seconds": round(r.seconds, 2),
                                            "warnings": (r.stats or {}).get("warnings", [])}}
    if r.ok:
        shape = E.to_origin(E.load(r.brep))
        v = verify(part, shape)
        (out / f"verify{n}.json").write_text(json.dumps(v, ensure_ascii=False, indent=1), encoding="utf-8")
        att.update(verify={kk: v[kk] for kk in ("pass", "score", "geom_score", "dims_ok", "dims_checked")},
                   brep=r.brep, code_file=f"attempt{n}.py")
        res["code"] = "MODEL_PASS" if v["pass"] else "MODEL_BEST"
        res["best"] = n
        (out / "model.py").write_text(code, encoding="utf-8")
        (out / "verify.json").write_text(json.dumps(v, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            E.write_step(shape, out / "model.step")
            E.write_glb([(res["part"], shape)], out / "model.glb")
        except Exception as e:   # noqa: BLE001
            res["warnings"].append({"code": "export_failed", "error": type(e).__name__})
    else:
        res["code"] = "MODEL_FAIL"
        res["reason"] = "고친 코드 실행 실패"
    res["attempts"].append(att)
    res["seconds"] = round(time.time() - t0, 2)
    _write(out, res)
    return res


def _write(out: Path, res: dict) -> None:
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
