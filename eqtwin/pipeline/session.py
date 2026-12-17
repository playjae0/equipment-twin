"""설비 1대 실행 묶음: CLI `pipeline`과 작업대 화면(`ui`)이 같은 함수를 지난다.

입력 = DXF 폴더 + 실행 선택(RunOptions) + 사람 답(answers) + 사람 명세 수정(edits).
같은 입력이면 같은 명세·glb·대조 결과가 나온다(작업대 결과 = CLI 결과의 근거, D-059).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .run import Pipeline, PipelineResult, default_runner, no_units_message, unit_trace

ANSWERS_FILE = "human_answers.json"
EDITS_FILE = "edits.json"


@dataclass
class RunOptions:
    llm: Optional[str] = None            # None → 설정 llm.client
    replay: Optional[str] = None         # llm=replay일 때 기록 파일
    fixture: Optional[str] = None        # 정답 레이블 JSON(mock labels.json)
    fixture_sites: str = "S08,S20"
    diag: Optional[bool] = None          # None → 설정 diag.enabled
    max_iter: Optional[int] = None       # None → 설정 diag.max_iter
    prep: Optional[str] = None           # 도면 고르기·범위 파일(prep.json). 없으면 폴더 DXF 전부, 범위 없이

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Session:
    """실행 1회의 결과와, 명세만 다시 계산할 때 쓰는 통로 객체."""
    src: Path
    files: List[Path]
    options: RunOptions
    pipeline: Pipeline
    result: PipelineResult
    resolver: object = None
    answers: Dict[str, dict] = field(default_factory=dict)
    edits: List[dict] = field(default_factory=list)
    convert: Optional[dict] = None       # DWG 변환 결과(있을 때만, eqtwin.io.dwg.ConvertReport.to_dict)
    prep: Optional[dict] = None          # 적용한 prep.json 내용(있을 때만)


class NoDrawingsError(FileNotFoundError):
    """읽을 도면이 없음. code = PATH_MISSING | NOT_DRAWING_FILE | NO_DRAWINGS | DRAWINGS_IN_SUBFOLDERS | DWG_*"""

    def __init__(self, msg: str, code: str):
        super().__init__(msg)
        self.code = code


def dxf_files(src: Path) -> List[Path]:
    src = Path(src)
    if src.is_dir():
        return sorted(p for p in src.iterdir() if p.suffix.lower() == ".dxf")
    return [src] if src.suffix.lower() == ".dxf" else []


def load_json_file(path: Optional[Path], default):
    if path is None or not Path(path).exists():
        return default
    return json.loads(Path(path).read_text(encoding="utf-8"))


def run_bundle(src: Path, cfg: dict, opts: RunOptions, answers: Optional[Dict[str, dict]] = None,
               edits: Optional[Sequence[dict]] = None, out: Optional[Path] = None) -> Session:
    """도면 폴더 → (DWG면 DXF 변환) → 자리 실행(사람 답 반영) → 명세(사람 수정 반영) → 자기 대조 → (설정 시) 진단 루프.

    DWG 변환 결과는 out/dxf에 둔다(out이 없으면 임시 폴더).
    """
    import logging
    import tempfile
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    from ..cli import _llm_resolver
    from ..io.dwg import explain, prepare_drawings, scan_input
    scan = scan_input(Path(src))
    if scan["reason"]:
        raise NoDrawingsError(explain(scan), scan["reason"])
    work = Path(out) if out is not None else Path(tempfile.mkdtemp(prefix="eqtwin_dxf_"))
    dxf_dir, conv = prepare_drawings(Path(src), work, cfg.get("dwg") or {})
    files = dxf_files(dxf_dir)
    if not files:
        if conv is not None:
            codes = conv.codes()
            hint = " — dwg.converter·도구 경로 설정 확인(python run.py selftest)" if "DWG_TOOL_MISSING" in codes else \
                f" — 변환 기록 {work / 'dxf' / 'convert.json'}"
            raise NoDrawingsError(f"DWG를 DXF로 바꾸지 못함 {codes}: {src}{hint}",
                                  sorted(codes, key=lambda c: -codes[c])[0])
        raise NoDrawingsError(f"DXF 없음: {src}", "NO_DRAWINGS")
    prep, sources = None, list(files)
    if opts.prep:
        from .prep import PrepError, load_prep, sources_from_prep
        try:
            prep = load_prep(Path(opts.prep))
            sources = sources_from_prep(dxf_dir, prep)
        except PrepError as e:
            raise NoDrawingsError(f"{e} — 작업대 '도면 고르기'에서 다시 저장하거나 --prep 없이 실행", "PREP_INVALID") from e
        if not sources:
            raise NoDrawingsError(f"prep에 고른 도면이 없음: {opts.prep}", "PREP_EMPTY")
        files = sorted({s.path for s in sources})
    lab = load_json_file(Path(opts.fixture), None) if opts.fixture else None
    fixture = None
    if lab is not None and opts.fixture_sites:
        fixture = {(s, sc): v for s in opts.fixture_sites.split(",") if s
                   for sc, v in lab["sites"].get(s, {}).items()}
    resolver = _llm_resolver(cfg, opts.llm, out, opts.replay, lab)
    dcfg = cfg.get("diag", {}) or {}
    runner = default_runner(fixture, llm=resolver, rule_fallback=bool(cfg["llm"].get("rule_fallback", False)))
    for s, kinds in ((cfg.get("sites") or {}).get("resolver_override") or {}).items():
        runner.overrides[s] = list(kinds)
    answers = dict(answers or {})
    runner.queue.answers.update(answers)
    pipe = Pipeline(runner, diag=bool(dcfg.get("enabled", False)) if opts.diag is None else bool(opts.diag),
                    max_iter=int(opts.max_iter or dcfg.get("max_iter", 5)))
    edits = list(edits or [])
    res = pipe.run(sources, edits=edits)
    return Session(Path(src), files, opts, pipe, res, resolver, answers, edits,
                   conv.to_dict() if conv is not None else None, prep)


def full_summary(res: PipelineResult, prep: Optional[dict] = None) -> dict:
    """res.summary() + 유닛 0개일 때 막힌 단계(no_units) + (있으면) 적용한 prep 요약. CLI·일괄·작업대가 같은 요약을 쓴다."""
    summ = res.summary()
    if prep is not None:
        summ["prep"] = {"sheets": len(prep["sheets"]), "cropped": sum(1 for x in prep["sheets"] if x.get("crop")),
                        "group": prep.get("group")}
    if res.spec is not None and not res.spec.units:
        # 유닛 0개: 어느 단계에서 0이 됐는지 숫자로 남기고 3D(glb)는 만들지 않는다(빈 장면은 trimesh 예외)
        summ["no_units"] = unit_trace(res)
        summ["error"] = summ["error"] or no_units_message(summ["no_units"])
    return summ


def write_outputs(ses: Session, out: Path) -> dict:
    """CLI `pipeline`과 같은 파일을 쓴다. 사람 답·수정이 있으면 human_answers.json·edits.json도."""
    from ..geom.build import Assembly
    from ..sites.policy import dump_calls
    res = ses.result
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if ses.resolver is not None:
        (out / "llm").mkdir(exist_ok=True)
        (out / "llm" / "trace.json").write_text(json.dumps(ses.resolver.trace, ensure_ascii=False, indent=1),
                                                encoding="utf-8")
    summ = full_summary(res, ses.prep)
    diag_p = out / "diag.json"
    if res.diag is not None:
        diag_p.write_text(json.dumps(res.diag, ensure_ascii=False, indent=1, default=list), encoding="utf-8")
    elif diag_p.exists():
        diag_p.unlink()
    (out / "calls.jsonl").write_text(dump_calls(res.runner.log.calls), encoding="utf-8")
    (out / "human_queue.json").write_text(json.dumps(
        [{"key": k, "site": v.site_id, "scope": v.scope_id} for k, v in res.runner.queue.items.items()],
        ensure_ascii=False, indent=1), encoding="utf-8")
    if ses.prep is not None:
        from .prep import PREP_FILE, save_prep
        if Path(ses.options.prep).resolve() != (out / PREP_FILE).resolve():
            save_prep(out / PREP_FILE, ses.prep)
    (out / "report.json").write_text(json.dumps({"summary": summ, "verify": res.verify,
                                                 "issues": [i.model_dump() for i in res.issues]},
                                                ensure_ascii=False, indent=1), encoding="utf-8")
    for name, data in ((ANSWERS_FILE, ses.answers), (EDITS_FILE, ses.edits)):
        p = out / name
        if data:
            p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        elif p.exists():
            p.unlink()
    if res.spec is not None:
        (out / "spec.json").write_text(res.spec.model_dump_json(indent=1), encoding="utf-8")
        if summ.get("no_units"):
            for stale in (out / "model.glb", out / "model.joints.json"):
                if stale.exists():
                    stale.unlink()
        else:
            try:
                Assembly(res.spec, None).export_glb(out / "model.glb")
            except Exception as e:  # noqa: BLE001
                summ["error"] = summ["error"] or f"glb: {type(e).__name__}: {e}"
    return summ


def queue_keys(res: PipelineResult) -> List[Tuple[str, str]]:
    return [(v.site_id, v.scope_id) for v in res.runner.queue.items.values()]
