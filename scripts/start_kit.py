"""Архив для человека без знаний о Python: распаковать и дважды щёлкнуть «Запустить ObjectMap.cmd».

Запуск: python scripts/start_kit.py путь/objectmap_ai-….whl папка-для-архива
"""

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def build(wheel: Path, folder: Path) -> Path:
    version = wheel.name.split("-")[1]
    target = folder / f"ObjectMap-{version}-windows.zip"
    top = f"ObjectMap {version}"
    files = {
        "Запустить ObjectMap.cmd": ROOT / "packaging/windows/start_objectmap.cmd",
        "LICENSE.txt": ROOT / "LICENSE",
        "release/start.py": ROOT / "packaging/windows/start.py",
        "release/need_python.txt": ROOT / "packaging/windows/need_python.txt",
        f"release/{wheel.name}": wheel,
    }
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, path in files.items():
            data = path.read_bytes()
            if path.suffix == ".cmd":
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")  # cmd.exe читает метки только с концами строк Windows
            archive.writestr(f"{top}/{name}", data)
    return target


if __name__ == "__main__":
    print(build(Path(sys.argv[1]), Path(sys.argv[2])))
