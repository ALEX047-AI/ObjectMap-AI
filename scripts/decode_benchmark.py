"""Измерение чтения меток на воспроизводимом синтетическом наборе.

Набор строится этой же командой при заданном seed: коды рисует та же библиотека, которая их читает,
фон и искажения добавляет Pillow. Результат показывает устойчивость к искажениям и время работы,
но не заменяет проверку на фотографиях настоящих наклеек.

    python scripts/decode_benchmark.py [--per 12] [--seed 2026] [--json результат.json] [--save папка]
"""

from __future__ import annotations

import argparse
import io
import json
import platform
import random
import statistics
import time
from collections.abc import Callable
from importlib import import_module
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from objectmap.infrastructure.labels import EC_LEVEL, load_decoder

zxing = import_module("zxingcpp")
Edit = Callable[[Image.Image, random.Random], Image.Image]
SIZE = (1280, 960)


def check_digit(body: str) -> str:
    total = sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(reversed(body)))
    return body + str(-total % 10)


def digits(rng: random.Random, count: int) -> str:
    return "".join(str(rng.randrange(10)) for _ in range(count))


def own(rng: random.Random) -> str:
    h = f"{rng.getrandbits(128):032x}"
    return f"OM1:C:{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


KINDS: dict[str, tuple[str, Callable[[random.Random], str], int]] = {
    "QR (метка ObjectMap)": ("QRCode", own, 6),
    "EAN-13": ("EAN13", lambda r: check_digit(digits(r, 12)), 3),
    "EAN-8": ("EAN8", lambda r: check_digit(digits(r, 7)), 3),
    "Code 128": ("Code128", lambda r: f"INV-{digits(r, 6)}", 3),
}


def turned(low: float, high: float) -> Edit:
    def edit(image: Image.Image, rng: random.Random) -> Image.Image:
        angle = rng.uniform(low, high) * rng.choice((-1, 1))
        return image.rotate(angle, Image.Resampling.BICUBIC, fillcolor=(196, 190, 180))

    return edit


def quarter(image: Image.Image, rng: random.Random) -> Image.Image:
    return image.rotate(rng.choice((90, 180, 270)), expand=True)


def blurred(radius: float) -> Edit:
    return lambda image, rng: image.filter(ImageFilter.GaussianBlur(radius))


def dim(image: Image.Image, rng: random.Random) -> Image.Image:
    return ImageEnhance.Brightness(ImageEnhance.Contrast(image).enhance(0.35)).enhance(0.45)


def noisy(image: Image.Image, rng: random.Random) -> Image.Image:
    grain = Image.frombytes("L", image.size, rng.randbytes(image.width * image.height)).convert("RGB")
    return Image.blend(image, grain, 0.3)


def tilted(image: Image.Image, rng: random.Random) -> Image.Image:
    """Съёмка сбоку: дальний край меньше ближнего."""
    w, h = image.size
    k = rng.uniform(0.15, 0.25)
    # Коэффициенты обратного проективного преобразования для трапеции с верхней стороной короче на 2k.
    return image.transform(
        (w, h), Image.Transform.PERSPECTIVE, (1, k * w / h, -k * w, 0, 1, 0, 0, 2 * k / h * 0.5, 1 - k), Image.Resampling.BICUBIC
    )


def small(image: Image.Image, rng: random.Random) -> Image.Image:
    reduced = image.resize((image.width // 2, image.height // 2), Image.Resampling.BILINEAR)
    page = Image.new("RGB", image.size, (196, 190, 180))
    page.paste(reduced, (image.width // 4, image.height // 4))
    return page


def scratched(share: float) -> Edit:
    """Закрасить полосой долю ширины метки. box хранит её положение на листе."""

    def edit(image: Image.Image, rng: random.Random) -> Image.Image:
        x0, y0, x1, y1 = image.info["box"]
        width = (x1 - x0) * share
        left = rng.uniform(x0 + (x1 - x0) * 0.1, x1 - (x1 - x0) * 0.1 - width)
        ImageDraw.Draw(image).rectangle((left, y0, left + width, y1), fill=(120, 116, 110))
        return image

    return edit


CONDITIONS: dict[str, Edit] = {
    "ровно": lambda image, rng: image,
    "поворот на 90, 180, 270°": quarter,
    "наклон 5–15°": turned(5, 15),
    "наклон 25–45°": turned(25, 45),
    "съёмка сбоку": tilted,
    "размытие 1,5 пкс": blurred(1.5),
    "размытие 3 пкс": blurred(3),
    "темно, низкий контраст": dim,
    "шум 30 %": noisy,
    "вдвое мельче": small,
    "закрыто 5 % ширины": scratched(0.05),
    "закрыто 25 % ширины": scratched(0.25),
}


def background(rng: random.Random) -> Image.Image:
    page = Image.new("RGB", SIZE, (196, 190, 180))
    draw = ImageDraw.Draw(page)
    for _ in range(14):
        x, y = rng.randrange(SIZE[0]), rng.randrange(SIZE[1])
        shade = rng.randrange(120, 235)
        draw.rectangle((x, y, x + rng.randrange(40, 320), y + rng.randrange(20, 220)), fill=(shade, shade - 8, shade - 20))
    return page


def scene(rng: random.Random, kind: str, scale: int) -> tuple[Image.Image, str]:
    name, make, _ = KINDS[kind]
    value = make(rng)
    options = {"ec_level": EC_LEVEL} if name == "QRCode" else {}
    code = zxing.create_barcode(value, getattr(zxing.BarcodeFormat, name), **options)
    pixels = memoryview(zxing.write_barcode_to_image(code, scale=scale))
    height, width = pixels.shape
    label = Image.frombytes("L", (width, height), bytes(pixels)).convert("RGB")
    page = background(rng)
    at = (rng.randrange(330, max(331, 950 - width)), rng.randrange(300, max(301, 660 - height)))
    page.paste(label, at)
    page.info["box"] = (*at, at[0] + width, at[1] + height)
    return page, value


def empty(rng: random.Random) -> Image.Image:
    """Сцена без метки, но с полосами и сеткой, похожими на код."""
    page = background(rng)
    draw = ImageDraw.Draw(page)
    x = 300
    while x < 900:
        width = rng.randrange(2, 16)
        draw.rectangle((x, 300, x + width, 480), fill=(20, 20, 20))
        x += width + rng.randrange(2, 16)
    for i in range(24):
        for j in range(24):
            if rng.random() < 0.5:
                draw.rectangle((500 + i * 8, 560 + j * 8, 507 + i * 8, 567 + j * 8), fill=(20, 20, 20))
    return page


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--per", type=int, default=12, help="изображений на каждое сочетание формата и условия")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--save", type=Path, help="сохранить по одному примеру каждого сочетания")
    args = parser.parse_args()
    decoder = load_decoder()
    times: list[float] = []
    rows = []

    def read(page: Image.Image, name: str) -> list[str]:
        out = io.BytesIO()
        page.convert("RGB").save(out, "JPEG", quality=80)
        if args.save and name:
            args.save.mkdir(parents=True, exist_ok=True)
            (args.save / f"{name}.jpg").write_bytes(out.getvalue())
        started = time.perf_counter()
        texts = [label.text for label in decoder.decode(out.getvalue()).labels]
        times.append((time.perf_counter() - started) * 1000)
        return texts

    for k, (kind, (_, _, scale)) in enumerate(KINDS.items()):
        for c, (condition, edit) in enumerate(CONDITIONS.items()):
            rng = random.Random(f"{args.seed}:{kind}:{condition}")
            count = {"верно": 0, "неверно": 0, "отказ": 0}
            for i in range(args.per):
                page, value = scene(rng, kind, scale)
                texts = read(edit(page, rng), f"{k}-{c:02}" if i == 0 else "")
                wrong = [t for t in texts if t != value and t.lstrip("0") != value.lstrip("0")]
                count["неверно" if wrong else "верно" if texts else "отказ"] += 1
            rows.append({"формат": kind, "условие": condition, **count})
    rng = random.Random(f"{args.seed}:empty")
    invented = sum(bool(read(empty(rng), "empty" if i == 0 else "")) for i in range(args.per * 4))

    order = sorted(times)
    report = {
        "decoder": decoder.version,
        "seed": args.seed,
        "images": len(times),
        "python": platform.python_version(),
        "machine": platform.machine(),
        "size": list(SIZE),
        "ms": {"median": round(statistics.median(order), 1), "p95": round(order[int(len(order) * 0.95)], 1), "max": round(order[-1], 1)},
        "without_label": {"images": args.per * 4, "invented": invented},
        "rows": rows,
    }
    if args.json:
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{report['decoder']}, изображений {report['images']} ({SIZE[0]}×{SIZE[1]}), seed {args.seed}")
    print(f"время: медиана {report['ms']['median']} мс, p95 {report['ms']['p95']} мс, наибольшее {report['ms']['max']} мс")
    print(f"сцены без метки: {args.per * 4}, выдуманных меток {invented}\n")
    print("| Условие | " + " | ".join(KINDS) + " |\n|---|" + "---|" * len(KINDS))
    for condition in CONDITIONS:
        cells = [next(r for r in rows if r["формат"] == k and r["условие"] == condition) for k in KINDS]
        print(f"| {condition} | " + " | ".join(f"{r['верно']} / {r['неверно']} / {r['отказ']}" for r in cells) + " |")
    print("\nВ ячейке: верно / неверно / отказ.")


if __name__ == "__main__":
    main()
