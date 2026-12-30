"""전체 시험을 여러 프로세스로 나눠 동시에 돌린다(빠지는 시험 없음).

    python tools/run_tests.py [동시 실행 수, 기본 10]

시험 파일마다 한 프로세스로 실행한다. 로그는 출력한 임시 폴더에서 확인한다.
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
LOGS = Path(tempfile.mkdtemp(prefix="eqt_logs_"))


def shards():
    for f in sorted((ROOT / "tests").glob("test_*.py"), key=lambda p: -p.stat().st_size):
        yield f.stem, [f"tests/{f.name}"]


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
    print(f"시험 로그 {LOGS}", flush=True)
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
