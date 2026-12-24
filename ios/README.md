# ObjectMap для iPhone

Телефон ищет предметы и показывает путь, а данные остаются на компьютере с ObjectMap.

## Как поставить на свой iPhone

Нужны Mac с Xcode 16 или новее, iPhone с iOS 18 или новее и любой Apple ID.

1. Откройте `ObjectMap.xcodeproj`.
2. Выберите проект ObjectMap, вкладку Signing & Capabilities и свой Apple ID в поле Team.
3. Замените Bundle Identifier на свой, например `ru.familia.objectmap`.
4. Подключите телефон, выберите его вверху и нажмите Run.
5. При первом запуске разрешите разработчика: «Настройки» → «Основные» → «VPN и управление устройством».

С бесплатным Apple ID приложение работает семь дней, потом его ставят заново. Для TestFlight и App Store нужна платная программа разработчика Apple. `ObjectMap-unsigned.ipa` из сборки GitHub без подписи на телефон не ставится.

Без Mac можно обойтись: откройте ссылку из кода в Safari и выберите «Поделиться» → «На экран „Домой“».

## Как устроено

| Файл | Что делает |
|---|---|
| `PairingLink.swift` | Разбирает код. Принимает только адреса своей сети |
| `PairingView.swift`, `ScannerView.swift` | Первый экран, камера, ввод руками |
| `StudioView.swift` | Страница ObjectMap и экран «Компьютер не отвечает» |
| `Connection.swift` | Помнит адрес компьютера, но не код |

Приложение ничего не отправляет в интернет. Чужие ссылки внутри него не открываются.

## Проверка

```bash
python ios/test_server.py                 # временный сервер, печатает адрес для телефона
cd ios && TEST_RUNNER_OBJECTMAP_PHONE=АДРЕС xcodebuild test -project ObjectMap.xcodeproj -scheme ObjectMap -destination "platform=iOS Simulator,name=iPhone 17"
```

То же самое делает GitHub Actions, действие «iPhone». Там же лежат снимки экрана.
