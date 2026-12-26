# API v1

Основной адрес `/api/v1`. Интерактивное описание работающего сервера: `/docs`. Снимок контракта: [api/openapi.json](api/openapi.json); тест `test_openapi_snapshot` не даёт ему разойтись с кодом.

## Общие правила

- JSON в UTF-8, время в UTC по ISO 8601, идентификаторы UUID. Числа `NaN` и `Infinity` отклоняются.
- Списки: `offset`, `limit`; в ответе `total` и `next_offset`.
- Ошибка всегда одного вида: `{"error": {"code": "…", "message": "…", "details": {…}, "request_id": "…"}}`.
- В режиме `token` нужен заголовок `Authorization: Bearer <токен>`.

| Код | Когда |
|---|---|
| 401, 403 | Нет входа, нет роли. Чужое пространство отвечает 404, чтобы не раскрывать его существование |
| 404 | Записи нет |
| 409 | Устаревшая ревизия, `MAP_STALE`, `NO_ROUTE`, повтор ключа с другим содержимым |
| 422 | Данные не проходят проверку; `UNKNOWN_START` |
| 503 | `CAPABILITY_UNAVAILABLE`: подсистема не реализована или её библиотека не установлена |

## Главный сценарий

```
GET  /search?space_id=…&q=P-014                      предмет и подтверждённые места; corrected — найдено похожее
POST /routes/plan   {map_version_id, start_node_id | start_point, product_id, profile}
POST /spaces/{id}/blocks   {relation_id, reason}     закрыть проход
POST /observations  {space_id, product_id, kind, cell_id}     место не меняется
POST /observations/{id}/confirm   {action, expected_revision, idempotency_key, …}
GET  /changes, /snapshots, /snapshots/compare        журнал и состояние на дату
```

`action`: `verify` (на месте), `move` (перенос), `add` (новое место), `remove` (списание).

## Вопросы, фото, список

```
GET  /spaces/{id}/ask?q=…              ответ текстом, предметы, свободные места
POST /spaces/{id}/recognise            снимок PNG или JPEG: метки и похожие предметы; ничего не сохраняет
POST /routes/tour   {map_version_id, start_node_id | start_point, access_profile, product_ids}
POST /tools/quick-plan   {width, depth, racks, levels, cells}      просмотр плана
POST /maps/{id}/quick-plan   {expected_revision, …те же поля}      заменить черновик этим планом
```

`look.status`: `recognised`, `choose`, `nothing`, `no_photos`, `unavailable`. Наблюдение по виду передаёт `media_id` и `by_look: true`; сервер повторяет сравнение и отклоняет неподтверждённое.

`tour`: `stops` по порядку, `total_distance_m`, `listed_distance_m`, `exact`, `skipped` с причиной.

## Телефон

```
GET    /phone                        адрес и подключённые телефоны
POST   /phone/enable, /phone/disable открыть и закрыть адрес в своей сети
POST   /phone/invitations  {role}    одноразовый код и ссылка http://адрес:порт/#pair=КОД
POST   /phone/claim  {code, device}  телефон меняет код на свой токен; единственный запрос без входа
DELETE /phone/devices/{id}           отключить телефон
```

Всё, кроме `claim`, доступно только с самого компьютера: телефон получает 401 или 403. Роли: `viewer`, `operator`, `admin` (менять план), во всех помещениях сразу. Код стоит после `#`, поэтому не попадает в журналы сервера.

## Таблицы и копии

```
POST /spaces/{id}/table         файл XLSX или CSV → текст для import.csv; ничего не записывает
POST /spaces/{id}/import.csv    {text, dry_run}: сначала просмотр, затем запись
GET  /backup                    архив базы и изображений, только с компьютера
```

## Карта

```
POST   /spaces/{id}/maps      черновик из действующей карты или пустой
PATCH  /maps/{id}             {expected_revision, ops: [...]}
POST   /maps/{id}/validate    проверка, в том числе несохранённых ops
POST   /maps/{id}/publish     {expected_revision, note}
PUT    /maps/{id}/passability габариты движения черновика
POST   /maps/{id}/propose-paths   предложить проходы; ничего не сохраняет
GET    /maps/{id}/racks/{rack}?as_of=…   стеллаж и его содержимое
```

Операции: `upsert_entity`, `delete_entity`, `upsert_relation`, `delete_relation`. Пакет применяется целиком или не применяется вовсе. Удаление сущности удаляет вложенные в неё и их связи.

## Маршрут

| Поле ответа | Смысл |
|---|---|
| `full_polyline`, `total_distance_m` | Весь путь от места человека. Их показывает интерфейс |
| `start_connector_polyline`, `start_attachment` | Участок до сети проходов и место входа в неё: узел или точка на проходе |
| `polyline`, `distance_m`, `start_snap_m` | Прежние поля первой версии 2.0: путь от первого узла карты |
| `clearance` | Профиль, нужная ширина, её источник, самое узкое место пути |
| `alternative`, `other_locations` | Обход и другие места; у каждого полная длина |
| `legs` | Части пути по этажам: карта, этаж, линия, длина, габарит и переход, которым часть заканчивается |
| `target_map_version_id`, `target_floor` | Где находится цель |
| `warnings` | `CLEARANCE_UNKNOWN`, `CLEARANCE_ASSUMED` и другие |

`map_version_id` в запросе означает карту этажа, где стоит человек. Поля `polyline` и `full_polyline` относятся к этому этажу, длины ко всему пути. Нет общего перехода: 409 `OTHER_FLOOR`.

`start_node_id` теперь первый узел выбранного пути, а не ближайший к точке старта.

## Метки

```
POST /spaces/{id}/scan                                  снимок PNG или JPEG; ничего не сохраняет
GET  /spaces/{id}/labels/{cell|product|instance}/{id}   PNG собственной QR-метки
POST /observations  {…, media_id, label_text}           наблюдение по метке
```

У каждой прочитанной метки есть текст, формат, углы на снимке, совпадения и вид совпадения. При записи наблюдения сервер читает снимок повторно: `LABEL_NOT_IN_IMAGE`, если такой метки там нет, `IDENTITY_CONFLICT`, если она принадлежит другому предмету.

## Стеллаж

`contents_source`: `current` или `journal`, `contents_as_of`: момент. Дата вне срока действия карты отвечает 422 `AS_OF_OUT_OF_RANGE`.
