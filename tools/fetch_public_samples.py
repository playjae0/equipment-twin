"""공개 DXF 샘플 내려받기 (R3 파서 견고성 시험용).

출처: PyPI에 배포된 ezdxf 원본 배포본(sdist)의 integration_tests/data (MIT 라이선스).
AutoCAD·dxflib·측정기(Leica) 등 여러 프로그램이 만든 파일과 손상 파일(복구 시험용)이 섞여 있다.
결과: samples/public/*.dxf (git 제외). 사용: python tools/fetch_public_samples.py
"""
from __future__ import annotations

import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path

VERSION = "1.4.5"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "samples" / "public"


def main() -> int:
    meta = json.load(urllib.request.urlopen(f"https://pypi.org/pypi/ezdxf/{VERSION}/json", timeout=60))
    url = next(u["url"] for u in meta["urls"] if u["packagetype"] == "sdist")
    data = urllib.request.urlopen(url, timeout=120).read()
    OUT.mkdir(parents=True, exist_ok=True)
    n = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf.getmembers():
            name = Path(m.name)
            if m.isfile() and "integration_tests/data" in m.name and name.suffix.lower() == ".dxf":
                (OUT / name.name).write_bytes(tf.extractfile(m).read())  # 파일 이름만 사용(경로 무시)
                n += 1
    (OUT / "SOURCE.txt").write_text(f"ezdxf {VERSION} sdist integration_tests/data, MIT License\n{url}\n",
                                    encoding="utf-8")
    print(f"{n} files -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
