"""명령행 진입점. `python run.py <명령>`."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .config import load_config


def _quiet_ezdxf() -> None:
    import logging
    logging.getLogger("ezdxf").setLevel(logging.ERROR)


def cmd_selftest(args) -> int:
    """설치 확인: 패키지·설정·화면 파일·반입 묶음·DWG·LLM 설정·CadQuery·제한 실행기."""
    from .selftest import run
    _quiet_ezdxf()
    return run(args.config, e2e=not args.quick, report=args.report)


def cmd_ui(args) -> int:
    """설비 3D 화면을 연다."""
    from .ui.app import serve
    _quiet_ezdxf()
    cfg = load_config(args.config)
    ucfg = cfg.setdefault("ui", {})
    serve(cfg, args.host or ucfg.get("host", "127.0.0.1"), int(args.port or ucfg.get("port", 8000)),
          open_browser=not args.no_browser)
    return 0


def _safe_console() -> None:
    """콘솔 인코딩(cp949, cp1252 등)으로 표현할 수 없는 글자가 있어도 출력이 멈추지 않게 한다."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="run.py", description=f"eqtwin {__version__}")
    p.add_argument("--config", help="덮어쓸 설정 파일 (기본: config/inhouse.yaml이 있으면 그것)")
    sub = p.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("selftest", help="설치 확인 (CadQuery·제한 실행기 포함)")
    st.add_argument("--quick", action="store_true", help="패키지·설정만 보고 통로 확인은 생략")
    st.add_argument("--report", help="결과 JSON 경로")
    st.set_defaults(fn=cmd_selftest)
    ui = sub.add_parser("ui", help="설비 3D (localhost)")
    ui.add_argument("--host", help="기본 설정 ui.host (127.0.0.1)")
    ui.add_argument("--port", type=int, help="기본 설정 ui.port (8000)")
    ui.add_argument("--no-browser", action="store_true", help="브라우저를 자동으로 열지 않음")
    ui.set_defaults(fn=cmd_ui)
    return p


def main(argv=None) -> int:
    _safe_console()
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
