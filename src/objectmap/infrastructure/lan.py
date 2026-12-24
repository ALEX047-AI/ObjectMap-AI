"""Доступ с телефона: второй адрес того же сервера в домашней или рабочей сети.

Основной адрес остаётся 127.0.0.1. Дополнительный открывается только по команде человека, на одном
частном адресе этого компьютера. Соединение идёт по HTTP, поэтому рассчитано на свою сеть, а не на общественную.
"""

from __future__ import annotations

import contextlib
import ipaddress
import secrets
import socket
import threading
import time
from dataclasses import dataclass
from typing import Any

from ..domain.errors import Invalid, Unavailable

CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # без похожих I, L, O, 0, 1
CODE_LENGTH = 8
CODE_LIFE_S = 10 * 60
MAX_MISSES = 20
PORT_TRIES = 20


class _NamedAddresses:
    """Остальные адреса компьютера по его имени: они нужны, когда связь идёт через VPN.

    На Mac и в неисправной сети ответ об имени ждут десятки секунд, поэтому поиск идёт в стороне и не задерживает экран.
    """

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._known: list[str] = []

    def _look(self) -> None:
        with contextlib.suppress(OSError):
            self._known = socket.gethostbyname_ex(socket.gethostname())[2]

    def get(self) -> list[str]:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._look, daemon=True, name="objectmap-addresses")
            self._thread.start()
        self._thread.join(0.5)
        return self._known


_named = _NamedAddresses()


OUTSIDE = ("192.0.2.1", 9)  # адрес для документации: соединение UDP ничего не отправляет, система только выбирает путь


def _way_out(source: str = "") -> str:
    """С какого адреса компьютер выходит наружу; с заданного адреса пути может и не быть."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            if source:
                probe.bind((source, 0))
            probe.connect(OUTSIDE)
            return str(probe.getsockname()[0])
        except OSError:
            return ""


def private_addresses() -> list[str]:
    """Частные адреса IPv4 этого компьютера, первым самый вероятный адрес домашней сети.

    Виртуальные сети Windows (WSL, Hyper-V, VirtualBox) телефону не видны. У них нет выхода наружу, поэтому они идут последними.
    """
    main = _way_out()
    found = [a for a in dict.fromkeys([main, *_named.get()]) if a and _is_home(a)]
    return sorted(found, key=lambda a: (a != main, not _way_out(a)))


def _is_home(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return ip.is_private and not ip.is_loopback and not ip.is_link_local


@dataclass(frozen=True)
class Invitation:
    role: str
    expires: float


class PhoneAccess:
    """Второй адрес сервера и одноразовые коды подключения. Коды живут только в памяти."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._server: Any = None
        self._thread: threading.Thread | None = None
        self._codes: dict[str, Invitation] = {}
        self._misses = 0
        self.host = ""
        self.port = 0

    @property
    def active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}" if self.active else ""

    def open(self, app: Any, port: int, address: str | None = None) -> None:
        """Открыть адрес для телефона. Тот же порт, что у компьютера, или следующий свободный."""
        import uvicorn

        known = private_addresses()
        address = address or next(iter(known), None)
        if address is None:
            raise Unavailable("NO_NETWORK", "Компьютер не подключён к домашней сети. Подключите его к тому же Wi-Fi, что и телефон")
        if address not in known:
            raise Invalid("ADDRESS_UNKNOWN", "У этого компьютера нет такого адреса")
        with self._lock:
            if self.active and self.host == address:
                return
            self._stop()
            listener = _listen(address, port)
            server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_config=None, proxy_headers=False))
            thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True, name="objectmap-phone")
            self.host, self.port = address, listener.getsockname()[1]
            self._server, self._thread = server, thread
            thread.start()
            for _ in range(100):
                if server.started or not thread.is_alive():
                    break
                time.sleep(0.05)
            if not server.started:
                self._stop()
                raise Unavailable("PHONE_ADDRESS_FAILED", "Не удалось открыть адрес для телефона")

    def close(self) -> None:
        with self._lock:
            self._stop()
            self._codes.clear()

    def _stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
            if self._thread is not None and self._thread is not threading.current_thread():
                self._thread.join(5)
        self._server = self._thread = None
        self.host, self.port = "", 0

    def invite(self, role: str) -> str:
        code = "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))
        with self._lock:
            now = time.monotonic()
            self._codes = {c: i for c, i in self._codes.items() if i.expires > now}
            self._codes[code] = Invitation(role, now + CODE_LIFE_S)
            self._misses = 0
        return code

    def redeem(self, code: str) -> str:
        """Роль по коду. Код действует один раз; после двадцати промахов все коды отзываются."""
        code = "".join(code.split()).replace("-", "").upper()
        with self._lock:
            invitation = self._codes.pop(code, None)
            if invitation is None or invitation.expires <= time.monotonic():
                self._misses += 1
                if self._misses >= MAX_MISSES:
                    self._codes.clear()
                raise Invalid("CODE_INVALID", "Код не подходит или устарел. Создайте новый на компьютере")
            return invitation.role


def _listen(address: str, port: int) -> socket.socket:
    for candidate in range(port, port + PORT_TRIES):
        try:
            return socket.create_server((address, candidate))
        except OSError:
            continue
    raise Unavailable("PHONE_PORT_BUSY", "Нет свободного порта для телефона. Закройте другие запущенные программы")
