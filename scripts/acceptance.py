"""Приёмка установленной программы на этом компьютере: Windows или Linux, только стандартная библиотека.

Запуск из окружения, куда установлен пакет: python acceptance.py [--json отчёт.json]
Работает в новой временной папке на свободном порту и не касается рабочей базы.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from importlib.metadata import version
from pathlib import Path
from typing import Any
from uuid import uuid4

CLI = [sys.executable, "-c", "from objectmap.cli import main; main()"]


class Server:
    """Настоящий процесс objectmap serve на собственной папке данных."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.env = {
            **os.environ,
            "OBJECTMAP_DATABASE_URL": f"sqlite:///{(home / 'data.db').as_posix()}",
            "OBJECTMAP_MEDIA_DIR": str(home / "media"),
        }
        self.process: subprocess.Popen[bytes] | None = None

    def cli(self, *args: str) -> None:
        done = subprocess.run([*CLI, *args], cwd=self.home, env=self.env, capture_output=True, timeout=120)
        if done.returncode:
            raise RuntimeError(done.stderr.decode(errors="replace")[-800:])

    def start(self) -> None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.log = open(self.home / "server.log", "ab")  # noqa: SIM115
        self.process = subprocess.Popen([*CLI, "serve", "--port", str(port)], cwd=self.home, env=self.env, stdout=self.log, stderr=self.log)
        for _ in range(120):
            try:
                self.get("/api/v1/ready")
                return
            except OSError:
                if self.process.poll() is not None:
                    break
                time.sleep(0.5)
        raise RuntimeError("Сервер не запустился: " + (self.home / "server.log").read_text(errors="replace")[-800:])

    def stop(self) -> None:
        if self.process:
            self.process.terminate()
            self.process.wait(30)
            self.log.close()
            self.process = None

    def send(self, path: str, body: bytes | None = None, kind: str = "application/json") -> bytes:
        request = urllib.request.Request(self.url + path, data=body, headers={"Content-Type": kind} if body is not None else {})
        with urllib.request.urlopen(request, timeout=30) as response:
            return bytes(response.read())

    def get(self, path: str, **query: str) -> Any:
        return json.loads(self.send(path + ("?" + urllib.parse.urlencode(query) if query else "")))

    def post(self, path: str, body: dict[str, Any]) -> Any:
        return json.loads(self.send(path, json.dumps(body).encode()))

    def upload(self, path: str, data: bytes) -> Any:
        mark = uuid4().hex
        head = f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="label.png"\r\nContent-Type: image/png\r\n\r\n'
        return json.loads(self.send(path, head.encode() + data + f"\r\n--{mark}--\r\n".encode(), f"multipart/form-data; boundary={mark}"))


class Acceptance:
    def __init__(self) -> None:
        self.steps: list[dict[str, Any]] = []

    def check(self, title: str, passed: bool, got: object) -> None:
        self.steps.append({"проверка": title, "пройдена": bool(passed), "получено": got})
        print(("ОК      " if passed else "ОШИБКА  ") + f"{title}: {got}", flush=True)

    def run(self, home: Path) -> None:
        server = Server(home)
        try:
            server.start()
            self.scenario(server, home)
        finally:
            server.stop()

    def scenario(self, server: Server, home: Path) -> None:
        self.check("Сервер готов", server.get("/api/v1/ready")["status"] == "ok", server.get("/api/v1/ready"))
        page = server.send("/").decode()
        self.check("Интерфейс в пакете", "<div id=" in page and "/assets/" in page, f"{len(page)} знаков")
        scan = next(c for c in server.get("/api/v1/capabilities")["items"] if c["id"] == "label_scan")
        self.check("Чтение меток доступно", scan["status"] == "available", scan["note"])

        spaces = server.get("/api/v1/spaces")["items"]
        self.check("Три помещения", len(spaces) == 3, [s["name"] for s in spaces])
        space = next(s for s in spaces if s["profile"] == "warehouse")
        sid, map_id = space["id"], space["floors"][0]["active"]["id"]
        entities = server.get(f"/api/v1/maps/{map_id}")["entities"]
        entrance = next(e["id"] for e in entities if e["code"] == "N1")

        def paint(at: Server = server) -> dict[str, Any]:
            found: dict[str, Any] = at.get("/api/v1/search", space_id=sid, q="P-014")["items"][0]
            return found

        def route(at: Server = server) -> tuple[float, str]:
            plan = at.post("/api/v1/routes/plan", {"map_version_id": map_id, "start_node_id": entrance, "product_id": paint(at)["id"]})
            return plan["total_distance_m"], plan["target_address"]["text"]

        self.check("Маршрут к P-014", route() == (8.0, "R2/S1/L3/C4"), route())

        picture = server.send(f"/api/v1/media/{paint()['image_id']}")
        look = server.upload(f"/api/v1/spaces/{sid}/recognise", picture)["look"]
        names = [c["product"]["sku"] for c in look["candidates"]]
        self.check("Предмет узнан по фото без метки", look["status"] == "recognised" and names[:1] == ["P-014"], (look["status"], names))
        items = [server.get("/api/v1/search", space_id=sid, q=q)["items"][0]["id"] for q in ("P-014", "F-101", "E-205")]
        tour = server.post("/api/v1/routes/tour", {"map_version_id": map_id, "start_node_id": entrance, "product_ids": items})
        lengths = (tour["total_distance_m"], tour["listed_distance_m"])
        self.check("Список собирается не длиннее, чем по порядку записи", len(tour["stops"]) == 3 and lengths[0] <= lengths[1], lengths)
        said = server.get(f"/api/v1/spaces/{sid}/ask", q="сколько белой краски")["text"]
        self.check("Ответ на вопрос словами", said == "Краска белая: 12 шт.", said)
        sketch = server.post("/api/v1/tools/quick-plan", {"width": 8, "depth": 6, "racks": 4})
        racks = sum(e["kind"] == "rack" for e in sketch["entities"])
        self.check(
            "План по размерам комнаты",
            racks == 4 and sketch["relations"] != [],
            f"стеллажей {racks}, проходов и связей {len(sketch['relations'])}",
        )

        product = paint()["id"]
        label = server.send(f"/api/v1/spaces/{sid}/labels/product/{product}")
        read = server.upload(f"/api/v1/spaces/{sid}/scan", label)
        self.check("Своя метка прочитана", len(read["labels"]) == 1 and product in json.dumps(read), [x["text"] for x in read["labels"]])

        node: dict[str, Any] = {"id": None}
        for code in ("R1", "S1", "L1", "C1"):
            node = next(e for e in entities if e["code"] == code and (e["kind"] == "rack" or e["parent_id"] == node["id"]))
        cell = node["id"]
        seen = server.post("/api/v1/observations", {"space_id": sid, "product_id": product, "kind": "seen", "cell_id": cell})
        self.check("Наблюдение не меняет место", route()[1] == "R2/S1/L3/C4", route())
        now = paint()
        body = {"action": "move", "expected_revision": now["revision"], "idempotency_key": str(uuid4()), "cell_id": cell}
        body["from_placement_id"] = now["placements"][0]["id"]
        server.post(f"/api/v1/observations/{seen['id']}/confirm", body)
        self.check("Подтверждение меняет место и маршрут", route() == (7.0, "R1/S1/L1/C1"), route())

        server.stop()
        server.cli("backup", str(home / "копия.zip"))
        server.start()
        self.check("После перезапуска данные на месте", route()[1] == "R1/S1/L1/C1", route())

        other = home / "восстановление"
        other.mkdir()
        restored = Server(other)
        restored.cli("restore", str(home / "копия.zip"))
        try:
            restored.start()
            self.check("Копия восстанавливается в новую папку", route(restored)[1] == "R1/S1/L1/C1", route(restored))
        finally:
            restored.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    acceptance = Acceptance()
    failure = ""
    with tempfile.TemporaryDirectory(prefix="objectmap-приёмка-", ignore_cleanup_errors=True) as folder:
        try:
            acceptance.run(Path(folder))
        except (RuntimeError, OSError, KeyError, StopIteration, urllib.error.HTTPError) as error:
            detail = error.read().decode(errors="replace")[:500] if isinstance(error, urllib.error.HTTPError) else ""
            failure = f"{type(error).__name__}: {error} {detail}".strip()
            print("ОСТАНОВЛЕНО  " + failure)
    passed = sum(s["пройдена"] for s in acceptance.steps)
    report = {
        "objectmap": version("objectmap-ai"),
        "система": platform.platform(),
        "python": platform.python_version(),
        "пройдено": passed,
        "всего": len(acceptance.steps),
        "остановлено": failure,
        "проверки": acceptance.steps,
    }
    if args.json:
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Пройдено {passed} из {len(acceptance.steps)}. {report['система']}, Python {report['python']}, ObjectMap {report['objectmap']}")
    return 0 if not failure and passed == len(acceptance.steps) else 1


if __name__ == "__main__":
    raise SystemExit(main())
