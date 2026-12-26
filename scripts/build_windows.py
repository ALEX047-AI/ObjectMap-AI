"""Сборка программы для Windows: папка с ObjectMap.exe, архив без установки и установщик.

Нужны Windows, собранный интерфейс (npm run build), пакет с дополнениями scan и vision, PyInstaller и Inno Setup 6.
Запуск из корня репозитория: python scripts/build_windows.py
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
PROGRAM = DIST / "ObjectMap"


def main() -> int:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    if not (ROOT / "src/objectmap/studio/index.html").is_file():
        raise SystemExit("Сначала соберите интерфейс: cd frontend, npm ci, npm run build")
    spec = ROOT / "packaging/windows/ObjectMap.spec"
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN", str(spec)], cwd=ROOT, check=True)

    portable = DIST / f"ObjectMap-{version}-windows-x64-portable.zip"
    with zipfile.ZipFile(portable, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(PROGRAM.rglob("*")):
            if path.is_file():
                archive.write(path, Path("ObjectMap") / path.relative_to(PROGRAM))
    made = [portable]

    compiler = shutil.which("ISCC") or os.path.join(os.environ.get("PROGRAMFILES(X86)", ""), "Inno Setup 6", "ISCC.exe")
    if Path(compiler).is_file():
        # Без метки кодировки мастер установки показал бы русскую лицензию неверно.
        (DIST / "license.txt").write_text((ROOT / "LICENSE").read_text(encoding="utf-8"), encoding="utf-8-sig")
        subprocess.run([compiler, "/Qp", f"/DAppVersion={version}", str(ROOT / "packaging/windows/setup.iss")], check=True)
        made.append(DIST / f"ObjectMap-{version}-setup.exe")
    else:
        print("Inno Setup 6 не найден, установщик не собран")
    sums = "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in made)
    (DIST / "SHA256SUMS.txt").write_text(sums, encoding="utf-8")
    print(sums, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
