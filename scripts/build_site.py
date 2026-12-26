"""Сборка сайта, который работает без сервера: интерфейс и сама программа, запускаемая внутри браузера.

Нужны Node.js 22 и установленные зависимости frontend. Запуск из корня репозитория:
    python scripts/build_site.py            папка build/site и архив dist/ObjectMap-<версия>-site.zip
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tomllib
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "build/site"
CACHE = ROOT / "build/site-packages"
MODULES = ROOT / "frontend/node_modules"
RUNTIME = ("pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip")
NPM = shutil.which("npm") or "npm"  # в Windows это npm.cmd


def fetch(url: str, sha256: str) -> Path:
    """Пакет закреплён суммой: подменённый файл в сайт не попадёт."""
    target = CACHE / url.rsplit("/", 1)[1]
    if not target.exists():
        request = urllib.request.Request(url, headers={"User-Agent": "objectmap-build"})
        with urllib.request.urlopen(request) as response:
            target.write_bytes(response.read())
    if hashlib.sha256(target.read_bytes()).hexdigest() != sha256:
        target.unlink()
        raise SystemExit(f"Сумма не совпала: {url}")
    return target


def project_wheel() -> Path:
    folder = CACHE / "own"
    shutil.rmtree(folder, ignore_errors=True)
    subprocess.run([sys.executable, "-m", "pip", "wheel", "-q", "--no-deps", "-w", str(folder), str(ROOT)], check=True)
    return next(folder.glob("*.whl"))


def build() -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    packages = json.loads((ROOT / "packaging/site/packages.json").read_text(encoding="utf-8"))
    parts: dict[str, list[Path]] = {"core": [project_wheel()], "vision": []}
    for package in packages:
        parts[package["part"]].append(fetch(package["url"], package["sha256"]))

    subprocess.run([NPM, "run", "build:site"], cwd=ROOT / "frontend", check=True)
    work = SITE / "engine"
    (work / "pyodide").mkdir(parents=True)
    for name, wheels in parts.items():
        command = ["node", str(ROOT / "packaging/site/pack.mjs"), str(MODULES / "pyodide"), str(work / f"{name}.zip"), *map(str, wheels)]
        subprocess.run(command, check=True)
    for name in RUNTIME:
        shutil.copy(MODULES / "pyodide" / name, work / "pyodide" / name)
    lock = json.loads((MODULES / "pyodide/pyodide-lock.json").read_text(encoding="utf-8"))
    (work / "pyodide/pyodide-lock.json").write_text(json.dumps({**lock, "packages": {}}), encoding="utf-8")
    shutil.copy(MODULES / "zxing-wasm/dist/full/zxing_full.wasm", work)
    shutil.copy(ROOT / "LICENSE", SITE / "LICENSE.txt")
    shutil.copy(ROOT / "THIRD_PARTY_NOTICES.md", SITE / "THIRD_PARTY_NOTICES.txt")
    (SITE / ".nojekyll").touch()  # иначе GitHub Pages обработает файлы сайта по-своему

    # Папка названа по содержимому: браузер никогда не смешает файлы двух версий.
    digest = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(work.rglob("*")) if p.is_file())).hexdigest()[:10]
    folder = work.rename(SITE / f"engine-{digest}")
    page = SITE / "index.html"
    text = page.read_text(encoding="utf-8")
    page.write_text(text.replace("<head>", f'<head>\n    <meta name="engine" content="{folder.name}/" />', 1), encoding="utf-8")
    files = sorted(p.relative_to(SITE).as_posix() for p in SITE.rglob("*") if p.is_file() and p.suffix not in (".txt", "") and p != page)
    worker = (ROOT / "packaging/site/sw.js").read_text(encoding="utf-8")
    worker = worker.replace("__VERSION__", f"{version}-{digest}").replace("__FILES__", json.dumps(["./", *files], ensure_ascii=False))
    (SITE / "sw.js").write_text(worker, encoding="utf-8")

    target = ROOT / f"dist/ObjectMap-{version}-site.zip"
    target.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(SITE.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(SITE).as_posix())
    return target


if __name__ == "__main__":
    result = build()
    print(result, result.stat().st_size)
