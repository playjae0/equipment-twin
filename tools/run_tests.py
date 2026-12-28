"""전체 시험을 여러 프로세스로 나눠 동시에 돌린다(빠지는 시험 없음).

    python tools/run_tests.py [동시 실행 수, 기본 10]

시험 파일마다 프로세스 하나. SPLIT의 느린 시험은 따로 떼고, 그 파일의 나머지는 --deselect로 돌린다.
로그: runs/test_logs/. 실패가 있으면 종료 코드 1.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "runs" / "test_logs"
SPLIT = {   # 파일 → 따로 돌릴 느린 시험
    "test_r40_cadlink.py": ["test_scene_to_cad_vs_direct_15", "test_scene_code_runs_and_matches_100pct"],
    "test_r26_core.py": ["test_inhouse_script", "test_models_all_run"],
}


def shards():
    """(이름, pytest 인자). 느린 묶음이 먼저."""
    slow, rest = [], []
    for f in sorted((ROOT / "tests").glob("test_*.py"), key=lambda p: -p.stat().st_size):
        rel = f"tests/{f.name}"
        names = SPLIT.get(f.name, [])
        slow += [(n, [f"{rel}::{n}"]) for n in names]
        rest.append((f.stem, [rel] + [f"--deselect={rel}::{n}" for n in names]))
    return slow + rest


def run(name, args, base):
    t = time.time()
    log = LOGS / f"{name}.log"
    with open(log, "w", encoding="utf-8") as out:
        rc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--durations=4", "-rf",
                             f"--basetemp={base / name[:20]}{abs(hash(name)) % 1000}", *args], cwd=ROOT,
                            env=dict(os.environ, PYTHONUTF8="1"), stdout=out, stderr=subprocess.STDOUT,
                            creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)).returncode
    lines = log.read_text(encoding="utf-8", errors="replace").strip().splitlines() or ["출력 없음"]
    return name, rc, time.time() - t, lines[-1]


def main() -> int:
    jobs = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    LOGS.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="eqt_"))
    t0, total, bad = time.time(), {}, []
    try:
        with ThreadPoolExecutor(jobs) as ex:
            for fu in as_completed([ex.submit(run, n, a, base) for n, a in shards()]):
                name, rc, sec, last = fu.result()
                for k, word in re.findall(r"(\d+) (passed|failed|skipped|error)", last):
                    total[word] = total.get(word, 0) + int(k)
                if rc:
                    bad.append(name)
                print(f"[{'FAIL' if rc else 'OK'}] {name} {sec:.0f}s: {last}", flush=True)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print(f"합계 {total}, 실패 묶음 {bad or '없음'}, {time.time() - t0:.0f}초")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
