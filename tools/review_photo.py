"""저장된 사진 복원 시험의 외곽 치수와 비용만 재계산한다. 모델이나 프로젝트 설정은 불러오지 않는다."""
import argparse
import ast
import json
import math
from pathlib import Path
from statistics import mean


def truth(path):
    if path.suffix == ".json":
        return json.loads(path.read_text("utf-8"))
    # 구형 채점표의 상수 T만 읽는다. 채점 코드 자체는 실행하지 않는다.
    for node in ast.parse(path.read_text("utf-8")).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "T" for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError("정답 치수 T가 없습니다")


def errors(box, expected):
    lo, hi = box
    if not len(lo) == len(hi) == len(expected) == 3:
        raise ValueError("XYZ 치수가 필요합니다")
    if not all(math.isfinite(v) and v > 0 for v in expected):
        raise ValueError("기준 치수를 확인하세요")
    ratios = [(b - a) / ref for a, b, ref in zip(lo, hi, expected)]
    if not all(math.isfinite(r) and r > 0 for r in ratios):
        raise ValueError("생성 형상 크기를 확인하세요")
    # 두 번째 수치는 X 길이를 맞췄다고 가정한 뒤의 Y, Z 상대 오차다.
    return (100 * mean(abs(r - 1) for r in ratios),
            100 * mean(abs(r / ratios[0] - 1) for r in ratios[1:]))


def review(folder, sizes):
    runs = {}
    costs = dict(calls=0, in_tokens=0, out_tokens=0)
    for path in sorted(folder.glob("*/summary.json")):
        key = path.parent.name
        case = key.rsplit("_", 1)[0]
        result = json.loads(path.read_text("utf-8"))
        for k in costs:
            costs[k] += result["calls"]["total"][k]
        best = result["best"]
        if not best:
            raise ValueError(f"{key} 생성 실패. 성공 건만 비교하지 마세요.")
        shape = path.parent / f"v{int(best['version'])}" / "parts.json"
        runs[key] = errors(json.loads(shape.read_text("utf-8"))["bbox"], sizes[case])
    if not runs or {k.rsplit("_", 1)[0] for k in runs} != set(sizes):
        raise ValueError(f"{folder} 시험 대상과 채점표가 다릅니다")
    return runs, costs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sizes", type=Path)
    parser.add_argument("groups", type=Path, nargs="+")
    args = parser.parse_args()
    sizes = truth(args.sizes)
    groups = [review(folder, sizes) for folder in args.groups]
    if any(rows.keys() != groups[0][0].keys() for rows, _ in groups):
        raise ValueError("시험 세트마다 대상 또는 반복 번호가 다릅니다")
    for folder, (rows, costs) in zip(args.groups, groups):
        print(folder.name, len(rows), costs)
        for case in [*sizes, None]:
            pairs = [v for k, v in rows.items() if case is None or k.rsplit("_", 1)[0] == case]
            xyz, yz = zip(*pairs)
            print(f"  {case or '전체'}  XYZ {mean(xyz):.2f}%  X 환산 뒤 YZ {mean(yz):.2f}%")


if __name__ == "__main__":
    main()
