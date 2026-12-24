"""Точность узнавания по фото на открытом наборе Stanford Mobile Visual Search.

Набор не входит в проект: его скачивает тот, кто повторяет замер (https://purl.stanford.edu/rb470rw0983,
Chandrasekhar et al., 2011). Каждая папка содержит Reference/ (образцы) и папки с именами телефонов (снимки).

    python scripts/recognition_benchmark.py ПАПКА [ПАПКА ...] --out docs/data/recognition.json

Два вопроса к каждому снимку: узнан ли предмет, когда он есть в каталоге, и промолчит ли программа,
когда его карточки в каталоге нет (правильный образец убирается из ответа).
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from objectmap.domain.recognition import LEAD, POSSIBLE_AGREEING, SURE_AGREEING, SURE_COVERAGE, judge
from objectmap.infrastructure.vision import SiftMatcher

_matcher: SiftMatcher
_references: list
_names: list[str]


def _load(folder: str) -> None:
    global _matcher, _references, _names
    _matcher = SiftMatcher()
    _matcher._cv.setNumThreads(1)
    files = sorted((Path(folder) / "Reference").glob("*.jpg"))
    _references, _names = [_matcher.describe(f.read_bytes()) for f in files], [f.stem for f in files]


def _one(photo: str) -> dict[str, object]:
    file = Path(photo)
    started = time.perf_counter()
    found = _matcher.find(file.read_bytes(), _references).found
    took = time.perf_counter() - started
    status, likely = judge(found)
    absent, _ = judge([r for r in found if _names[r.index] != file.stem])
    named = [_names[r.index] for r in likely]
    return {
        "camera": file.parent.name,
        "status": status,
        "place": named.index(file.stem) + 1 if file.stem in named else 0,
        "absent": absent,
        "s": took,
    }


def measure(folder: Path, workers: int) -> dict[str, object]:
    photos = [str(p) for d in sorted(folder.iterdir()) if d.is_dir() and d.name != "Reference" for p in sorted(d.glob("*.jpg"))]
    with ProcessPoolExecutor(workers, initializer=_load, initargs=(str(folder),)) as pool:
        rows = list(pool.map(_one, photos, chunksize=8))

    def count(**wanted: object) -> int:
        return sum(all(r[k] == v for k, v in wanted.items()) for r in rows)

    return {
        "folder": folder.name,
        "references": len(list((folder / "Reference").glob("*.jpg"))),
        "photos": len(rows),
        "first_is_right": count(place=1),
        "right_among_candidates": len(rows) - count(place=0),
        "recognised_right": count(status="recognised", place=1),
        "recognised_wrong": count(status="recognised") - count(status="recognised", place=1),
        "left_to_human": count(status="choose"),
        "nothing": count(status="nothing"),
        "absent_item": {name: count(absent=name) for name in ("nothing", "choose", "recognised")},
        "by_camera": {
            c: {"photos": count(camera=c), "first_is_right": count(camera=c, place=1)} for c in sorted({str(r["camera"]) for r in rows})
        },
        "median_seconds_one_core": round(statistics.median(float(str(r["s"])) for r in rows), 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folders", nargs="+", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    report = {
        "dataset": "Stanford Mobile Visual Search, https://purl.stanford.edu/rb470rw0983",
        "matcher": SiftMatcher().version,
        "rule": {"sure": SURE_AGREEING, "coverage": SURE_COVERAGE, "possible": POSSIBLE_AGREEING, "lead": LEAD},
        "python": platform.python_version(),
        "sets": [measure(folder, args.workers) for folder in args.folders],
    }
    text = json.dumps(report, ensure_ascii=False, indent=1)
    print(text)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
