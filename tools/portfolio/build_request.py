#!/usr/bin/env python3
"""Заявка со страницы отбора → презентация (PDF + PPTX).

  python tools/portfolio/build_request.py request.json --out catalog/presentations

request.json — документ requests/<id> из базы страницы отбора:
  {name, codes:[код Boomstream...], frames:{код: № кадра}, mode: works|prices, sign: tg|logo|both, theme}
Работы раскладываются по формату: вертикальные → reels, широкие экраны → strips, остальные → wall.
Подписи берутся из catalog/portfolio/works.yaml (если работа там описана), иначе — название из Boomstream.
mode=prices добавляет страницу «Стоимость» из catalog/pricing.yaml (без прайса — ошибка, цены не выдумываем).
sign=logo|both — логотип студии из brands/studio/brand.yaml (logos.primary.png или .file).
Выводит JSON: {pdf, pptx, preview, folder}.
"""
import argparse, json, os, re, sys, time, zipfile

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools", "picker"))
sys.path.insert(0, os.path.join(ROOT, "tools", "portfolio"))
from build_picker import walk, fetch_shot  # noqa: E402
import multiview  # noqa: E402

CONTACT = "TG: @pabloromanov"


def studio_logo():
    b = yaml.safe_load(open(os.path.join(ROOT, "brands", "studio", "brand.yaml"), encoding="utf-8"))
    lg = (b.get("logos") or {}).get("primary") or {}
    for k in ("png", "file"):
        p = lg.get(k)
        if p and os.path.exists(os.path.join(ROOT, "brands", "studio", p)) and not p.endswith(".svg"):
            return os.path.join(ROOT, "brands", "studio", p)
    raise RuntimeError("Нет логотипа студии: положите PNG в brands/studio/logos/ и укажите logos.primary.png в brands/studio/brand.yaml")


def pricing_rows():
    p = os.path.join(ROOT, "catalog", "pricing.yaml")
    if os.environ.get("PRICING_YAML"):  # публичный репозиторий сайта: прайс — в секрете GitHub, не в файле
        rows = (yaml.safe_load(os.environ["PRICING_YAML"]) or {}).get("rows")
    else:
        rows = (yaml.safe_load(open(p, encoding="utf-8")) or {}).get("rows") if os.path.exists(p) else None
    rows = [r for r in (rows or []) if r.get("service") and r.get("price")]
    if not rows:
        raise RuntimeError("Нет прайса: заполните catalog/pricing.yaml (услуга, описание, цена)")
    return rows


def build_request(req, out_root):
    lib = {r["c"]: r for r in walk()}
    works = {}
    wp = os.path.join(ROOT, "catalog", "portfolio", "works.yaml")
    if os.path.exists(wp):
        works = {w["code"]: w for w in yaml.safe_load(open(wp, encoding="utf-8"))["works"]}
    codes = [c for c in req.get("codes", []) if c in lib]
    if not codes:
        raise RuntimeError("В заявке нет роликов, которые есть в Boomstream")
    name = (req.get("name") or "Презентация").strip()
    slug = re.sub(r"[^\w-]+", "_", name, flags=re.U).strip("_")[:50] or "kp"
    od = os.path.join(out_root, time.strftime("%Y%m%d_%H%M") + "_" + slug)
    img = os.path.join(od, "img")
    os.makedirs(img, exist_ok=True)
    frames = req.get("frames") or {}

    def item(c):
        r = lib[c]
        dst = os.path.join(img, c + ".jpg")
        if not os.path.exists(dst):
            fi = frames.get(c)
            if not (isinstance(fi, int) and fetch_shot(r, fi, dst)):
                shots = r.get("shots") or []
                src = r.get("poster") or (shots[len(shots) // 2] if shots else None)
                if not src:
                    raise RuntimeError(f"нет кадров у ролика {c}")
                fetch_shot({"shots": [src]}, 0, dst)
        title = (works.get(c) or {}).get("title") or re.sub(r"\.(mp4|mov|m4v)$", "", r["t"], flags=re.I).strip()
        return dict(image=f"img/{c}.jpg", title=title, fmt=f"{r['w']}×{r['h']}" if r.get("w") else "", link=r.get("p") or "")

    def kind(c):
        r = lib[c]
        a = r["w"] / r["h"] if r.get("h") else 1.78
        return "reels" if a < 0.9 else "strips" if a > 2.2 else "wall"

    n_vert = sum(1 for c in codes if kind(c) == "reels")
    groups, order = {}, []
    for c in codes:
        k = kind(c)
        if k == "reels" and n_vert < 3:  # 1–2 вертикальных — в общую сетку, а не пустой страницей
            k = "wall"
        if k not in groups:
            order.append(k); groups[k] = []
        groups[k].append(c)
    step = {"wall": 9, "strips": 3, "reels": 5}
    pages = []
    for k in order:
        cs = groups[k]
        for i in range(0, len(cs), step[k]):
            pages.append(dict(layout=k, title=name, items=[item(c) for c in cs[i:i + step[k]]]))
    if req.get("mode") == "prices":
        pages.append(dict(layout="prices", title="Стоимость", rows=pricing_rows()))
    sign = req.get("sign", "tg")
    spec = dict(theme=req.get("theme") or "multiview", contact=CONTACT if sign in ("tg", "both") else "", pages=pages)
    if sign in ("logo", "both"):
        spec["logo"] = os.path.relpath(studio_logo(), od)
    json.dump(dict(request=req, spec=spec), open(os.path.join(od, "request.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    r = multiview.build(spec, od, os.path.join(od, slug))
    pack = design_pack(req, codes, lib, works, od, slug, item)
    return dict(pdf=r["pdf"], pptx=r["pptx"], pack=pack, preview=r["preview"], folder=od, pages=r["pages"],
                engine=r["pdf_engine"])


BRIEF = """# Бриф: оформить подборку «{name}» в стиле клиента

Это подборка работ студии «Дела полетели» ({n} работ, вид: {mode}). Задача — сверстать её как презентацию
в фирменном стиле клиента. Брендбук клиента приложу отдельно.

## Что сохранить обязательно
- Каждая работа — кликабельная ссылка на ролик (колонка «Ролик» в works.md). Ссылки не терять и не менять.
- Обложки — только из папки covers/ (кадры из самих роликов). Не перерисовывать, не генерировать, не добавлять фильтры.
- Названия и форматы экранов — как в works.md (можно сокращать, нельзя выдумывать факты, клиентов и цифры).
- Подпись студии на каждой странице: {contact}.

## Стиль клиента
- Цвета, шрифты, логотип, сетку — только из брендбука клиента; для каждого решения коротко записать, почему так.
- Один запоминающийся приём на всю презентацию, остальное — тихо и дисциплинированно.

## Чего не делать (признаки «нейрослопа»)
- градиентные «технологичные» фоны, частицы, свечения, блики, стоковые иконки и 3D-фигуры;
- одинаковые карточки с тенями и скруглениями, капсовые надписи-«эйбролы» над каждым заголовком;
- строки через точку «A · B · C», нумерация 01/02/03 без смысла, выделение одного слова цветом;
- мелкий текст на пустом фоне, плотные абзацы — показываем кадры, текста минимум.

## Структура (можно улучшить)
Обложка с названием подборки → работы по разделам (кадр крупно + название + формат экрана, кадр — ссылка) →
{tail}контакт.
"""


def design_pack(req, codes, lib, works, od, slug, item):
    """Пакет для ИИ: обложки в полном размере, works.md/json со ссылками, бриф против нейрослопа → zip."""
    rows = []
    for i, c in enumerate(codes, 1):
        it, r, w = item(c), lib[c], works.get(c) or {}
        rows.append(dict(n=i, code=c, title=it["title"], format=it["fmt"], duration_s=r.get("d"),
                         description=w.get("description", ""), client=w.get("client", ""),
                         player=r.get("p") or "", mp4=r.get("mp4") or "", cover=f"covers/{i:02d}_{c}.jpg"))
    md = ["# Работы: " + (req.get("name") or ""), "",
          "| № | Работа | Клиент | Формат | Описание | Ролик | MP4 | Обложка |", "|---|---|---|---|---|---|---|---|"]
    for x in rows:
        cell = lambda s: str(s or "").replace("|", "/").replace("\n", " ")
        md.append(f"| {x['n']} | {cell(x['title'])} | {cell(x['client'])} | {x['format']} | {cell(x['description'])} | "
                  f"{x['player']} | {x['mp4']} | {x['cover']} |")
    contact = CONTACT if req.get("sign", "tg") in ("tg", "both") else "логотип студии"
    brief = BRIEF.format(name=req.get("name") or "", n=len(rows), contact=contact,
                         mode="КП с ценами" if req.get("mode") == "prices" else "презентация работ",
                         tail="страница «Стоимость» (цены — из PDF студии, не менять) → " if req.get("mode") == "prices" else "")
    zpath = os.path.join(od, slug + "_для_ИИ.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("brief.md", brief)
        z.writestr("works.md", "\n".join(md) + "\n")
        z.writestr("works.json", json.dumps(rows, ensure_ascii=False, indent=1))
        for x in rows:
            z.write(os.path.join(od, "img", x["code"] + ".jpg"), x["cover"])
        pdf = os.path.join(od, slug + ".pdf")
        if os.path.exists(pdf):
            z.write(pdf, "studio_version.pdf")
    return zpath


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("request")
    ap.add_argument("--out", default=os.path.join(ROOT, "catalog", "presentations"))
    a = ap.parse_args()
    req = json.load(open(a.request, encoding="utf-8"))
    req = req.get("data", req)
    print(json.dumps(build_request(req, a.out), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
