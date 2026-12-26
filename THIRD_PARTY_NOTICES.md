# Сторонние компоненты

ObjectMap AI использует открытые библиотеки. Права на них принадлежат их авторам, условия лицензий сохраняются. Код самой программы распространяется на условиях файла LICENSE.

| Компонент | Для чего | Лицензия |
|---|---|---|
| Python | язык программы | PSF-2.0 |
| FastAPI, Pydantic, Starlette, AnyIO | программный интерфейс | MIT, MIT, BSD-3-Clause, MIT |
| Uvicorn, h11, click | локальный сервер программы для Windows | BSD-3-Clause, MIT, BSD-3-Clause |
| SQLAlchemy, Alembic, Mako, MarkupSafe | база данных и её обновления | MIT, MIT, MIT, BSD-3-Clause |
| SQLite | файл базы | общественное достояние |
| Pillow | проверка и подготовка изображений | MIT-CMU |
| zxing-cpp | чтение и печать QR-кодов и штрихкодов | Apache-2.0 |
| OpenCV | сравнение фотографий, алгоритм SIFT | Apache-2.0; в пакет входит FFmpeg, LGPL-2.1 |
| NumPy | вычисления | BSD-3-Clause |
| python-multipart, OpenTelemetry API, idna, typing-extensions, typing-inspection, annotated-types, annotated-doc | вспомогательные библиотеки | Apache-2.0, Apache-2.0, BSD-3-Clause, PSF-2.0, MIT, MIT, MIT |
| Psycopg | подключение к PostgreSQL, ставится отдельно по желанию | LGPL-3.0 |
| React, scheduler | интерфейс | MIT |
| three.js | объёмный вид | MIT |
| Pyodide | Python внутри браузера, только на сайте | MPL-2.0 |
| zxing-wasm | zxing-cpp внутри браузера, только на сайте | MIT |
| PyInstaller | сборка программы для Windows | GPL-2.0 с исключением, разрешающим любые условия для собранной программы |
| Inno Setup | установщик для Windows | лицензия Inno Setup |
| Golos Text | шрифт интерфейса | OFL-1.1 |
| IBM Plex Mono | шрифт номеров и кодов | OFL-1.1 |

Исходный код библиотек с лицензиями MPL и LGPL: [Pyodide](https://github.com/pyodide/pyodide), [FFmpeg](https://ffmpeg.org), [Psycopg](https://github.com/psycopg/psycopg). В программу они входят без изменений.

Точные версии закреплены в `requirements.lock`, `frontend/package-lock.json` и `packaging/site/packages.json`.
