"""Сервер для проверки приложения: новая временная база и открытый доступ с телефона. Печатает адрес для телефона."""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

root = Path(tempfile.mkdtemp(prefix="objectmap-ios-"))
env = {**os.environ, "OBJECTMAP_DATABASE_URL": f"sqlite:///{root / 'ios.db'}", "OBJECTMAP_MEDIA_DIR": str(root / "media")}
log = (root / "server.log").open("wb")
command = [sys.executable, "-c", "from objectmap.cli import main; main()", "serve", "--port", "8000"]
subprocess.Popen(command, env=env, stdout=log, stderr=log, start_new_session=True)
for _ in range(60):
    try:
        urllib.request.urlopen("http://127.0.0.1:8000/api/v1/ready", timeout=1)
        break
    except OSError:
        time.sleep(0.5)
request = urllib.request.Request("http://127.0.0.1:8000/api/v1/phone/enable", b"{}", {"Content-Type": "application/json"})
print(json.load(urllib.request.urlopen(request, timeout=20))["url"])
