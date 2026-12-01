#!/usr/bin/env python3
"""Страница-отбор роликов из Boomstream: превью, отметки да/?/нет, выгрузка выбора.

Примеры:
  # вся библиотека, для внутреннего отбора
  python tools/picker/build_picker.py --out catalog/picker

  # подборка для КП: только ролики с «да» из выбора, в стиле бренда
  python tools/picker/build_picker.py --out projects/<id>/client/picker \
      --only catalog/selections/2026-12-01_portfolio.json \
      --brand brands/studio/brand.yaml --title "Наши работы для <клиент>"

Ключ берётся из переменной BOOMSTREAM_API_KEY. Результат — папка с index.html,
catalog.json и posters/; открывается в браузере как файл или публикуется артефактом.
"""
import argparse, json, os, re, sys, time, urllib.parse, urllib.request, subprocess, html, colorsys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
API = "https://boomstream.com/api/"


def api_key():
    """Ключ из окружения; терпим вставку вида «BOOMSTREAM_API_KEY=ключ» и пробелы/кавычки."""
    k = (os.environ.get("BOOMSTREAM_API_KEY") or "").strip().strip('"').strip("'")
    if "=" in k:
        k = k.split("=", 1)[1].strip().strip('"').strip("'")
    return k


def call(path, **params):
    params.update(apikey=api_key(), format="json")
    url = API + path + "?" + urllib.parse.urlencode(params)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return json.load(r)
        except Exception as e:  # сеть/лимиты — повторяем с паузой
            err = e
            time.sleep(2 ** attempt)
    raise err


def walk(code=None, path=""):
    """Все видео аккаунта. Внимание: у папок ключи code/title, у видео — Code/Title."""
    rows, off = [], 0
    while True:
        kw = dict(limit=100, offset=off)
        if code:
            kw["code"] = code
        d = call("media/folder", **kw)
        folders, medias = d.get("Folders") or [], d.get("Medias") or []
        for m in medias:
            rows.append(dict(c=m["Code"], t=m.get("Title") or "", f=path or "/", w=m.get("Width") or 0,
                             h=m.get("Height") or 0, d=m.get("Duration") or 0, p=m.get("PlayerLink") or "",
                             at=(m.get("CreatedAt") or "")[:10], poster=(m.get("Poster") or {}).get("Url"),
                             shots=[s["Url"] for s in (m.get("Screenshots") or []) if s.get("Url")],
                             mp4=max(((int(x.get("Height") or 0), x.get("PseudoMP4")) for x in (m.get("Transcodes") or [])
                                      if x.get("Status") == "Done" and x.get("PseudoMP4")), default=(0, ""))[1]))
        for f in folders:
            rows += walk(f["code"], path + "/" + f["title"])
        off += 100
        if off >= int(d.get("countTotal") or 0) or not (folders or medias):
            return rows


def kind(w, h):
    a = w / h if h else 1
    return "wide" if a > 2.4 else "vert" if a < 0.9 else "hor"


def poster(row, out_dir):
    dst = os.path.join(out_dir, "posters", row["c"] + ".jpg")
    if os.path.exists(dst) or not row.get("poster"):
        return
    from PIL import Image  # без ffmpeg: превью 320×180 с полями
    raw = dst + ".raw"
    try:
        urllib.request.urlretrieve(row["poster"], raw)
        im = Image.open(raw).convert("RGB")
        im.thumbnail((320, 180), Image.LANCZOS)
        out = Image.new("RGB", (320, 180), (17, 17, 17))
        out.paste(im, ((320 - im.width) // 2, (180 - im.height) // 2))
        out.save(dst, "JPEG", quality=82)
    except Exception as e:
        print(f"постер {row['c']} пропущен: {e}")
    finally:
        if os.path.exists(raw):
            os.remove(raw)


THUMB_W, THUMB_H = 240, 135


def chosen_frames(selection_path):
    """{код: индекс кадра} из selection.json (страница отбора: поле frames)."""
    if not selection_path:
        return {}
    sel = json.load(open(selection_path, encoding="utf-8"))
    sel = sel.get("data", sel)
    return {k: v for k, v in (sel.get("frames") or {}).items() if isinstance(v, int)}


def fetch_shot(row, idx, dst, width=1600):
    """Выбранный на странице кадр = скриншот Boomstream № idx в полном размере → dst (JPG, до width px)."""
    shots = row.get("shots") or []
    if not 0 <= idx < len(shots):
        return False
    raw = dst + ".raw"
    urllib.request.urlretrieve(shots[idx], raw)
    from PIL import Image
    im = Image.open(raw).convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    im.save(dst, "JPEG", quality=90)
    os.remove(raw)
    return True


def strip(row, out_dir):
    """Лента кадров-кандидатов для выбора превью: скриншоты Boomstream (до 15, 1920×1080) → одна JPG-полоса.
    Индекс кадра в ленте = индекс скриншота в Boomstream (полный размер берётся оттуда же при сборке КП)."""
    shots = row.get("shots") or []
    dst = os.path.join(out_dir, "frames", row["c"] + ".jpg")
    if not shots:
        return 0
    if os.path.exists(dst):
        return len(shots)
    tmp = dst + ".d"
    os.makedirs(tmp, exist_ok=True)
    files = []
    from PIL import Image
    for i, u in enumerate(shots):
        f = os.path.join(tmp, f"{i:02d}.jpg")
        try:
            if not os.path.exists(f):
                urllib.request.urlretrieve(u, f)
            Image.open(f).verify()  # битый/недорезанный скриншот → чёрная заглушка
        except Exception:
            Image.new("RGB", (THUMB_W, THUMB_H), (0, 0, 0)).save(f, "JPEG")
        files.append(f)
    n = len(files)
    sheet = Image.new("RGB", (THUMB_W * n, THUMB_H), (17, 17, 17))
    for i, f in enumerate(files):  # PIL надёжнее ffmpeg hstack на разнородных JPEG
        try:
            im = Image.open(f).convert("RGB")
            im.thumbnail((THUMB_W, THUMB_H), Image.LANCZOS)
            sheet.paste(im, (i * THUMB_W + (THUMB_W - im.width) // 2, (THUMB_H - im.height) // 2))
        except Exception as e:
            print(f"кадр {i} ролика {row['c']} пропущен: {e}")
    sheet.save(dst, "JPEG", quality=82)
    for f in files:
        os.remove(f)
    os.rmdir(tmp)
    return n


def brand_css(path):
    """Переопределение токенов страницы цветами из brand.yaml (bg, text, accent)."""
    import yaml
    b = yaml.safe_load(open(path, encoding="utf-8"))
    c = {k: (v or {}).get("hex") for k, v in (b.get("colors") or {}).items()}
    bg, ink = c.get("bg"), c.get("text")
    if not (bg and ink):
        return "", b
    r, g, bl = (int(bg[i:i + 2], 16) / 255 for i in (1, 3, 5))
    dark = colorsys.rgb_to_hls(r, g, bl)[1] < 0.5
    css = (f":root{{color-scheme:{'dark' if dark else 'light'};--bg:{bg};--ink:{ink};"
           f"--card:color-mix(in srgb,{ink} {'6' if dark else '0'}%,{bg});"
           f"--line:color-mix(in srgb,{ink} 16%,{bg});--mute:color-mix(in srgb,{ink} 60%,{bg})}}")
    if c.get("accent"):
        css += f".send{{background:{c['accent']};color:#fff}}.chip[aria-pressed=true]{{background:{c['accent']};border-color:{c['accent']};color:#fff}}"
    return css, b


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="папка результата")
    ap.add_argument("--title", default="Отбор роликов")
    ap.add_argument("--lead", default="У каждого ролика отметьте «да», «нет» или «?». Отметки сохраняются сами. "
                                      "В конце нажмите «Отправить» или «Скачать выбор».")
    ap.add_argument("--only", help="selection.json: оставить только ролики с «да»")
    ap.add_argument("--folders", nargs="*", help="оставить только эти папки Boomstream (например /CINEVA AI)")
    ap.add_argument("--brand", help="brands/<имя>/brand.yaml — цвета и шрифт страницы")
    ap.add_argument("--font", default="Geist", help="Google Font, если в бренде не задан")
    ap.add_argument("--no-frames", action="store_true", help="без лент кадров (выбор превью недоступен)")
    ap.add_argument("--github-repo", help="owner/name: режим сайта на GitHub Pages (заявка → задача GitHub, презентации — Releases)")
    ap.add_argument("--exclude-folders", help="регэксп папок Boomstream, которые не показывать (например «реф»)")
    a = ap.parse_args()

    if not api_key():
        sys.exit("Нет переменной BOOMSTREAM_API_KEY (в GitHub — секрет BOOMSTREAM_API_KEY или BOOMSTREAM)")
    os.makedirs(os.path.join(a.out, "posters"), exist_ok=True)

    rows = walk()
    if a.exclude_folders:
        rows = [r for r in rows if not re.search(a.exclude_folders, r["f"], re.I)]
    print(f"Boomstream: {len(rows)} видео")
    if a.only:
        sel = json.load(open(a.only, encoding="utf-8"))
        keep = {c for c, v in (sel.get("choices") or {}).items() if v == "yes"} | {y["code"] for y in sel.get("yes", [])}
        rows = [r for r in rows if r["c"] in keep]
        print(f"по выбору {a.only}: {len(rows)}")
    if a.folders:
        rows = [r for r in rows if r["f"] in a.folders]
        print(f"по папкам: {len(rows)}")

    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda r: poster(r, a.out), rows))
    if not a.no_frames:  # ленты кадров для выбора превью
        os.makedirs(os.path.join(a.out, "frames"), exist_ok=True)
        with ThreadPoolExecutor(6) as ex:
            counts = list(ex.map(lambda r: strip(r, a.out), rows))
        for r, n in zip(rows, counts):
            r["n"] = n

    catalog = [dict(c=r["c"], t=r["t"], f=r["f"], w=r["w"], h=r["h"], d=r["d"], k=kind(r["w"], r["h"]), p=r["p"], at=r["at"],
                    n=r.get("n", 0)) for r in rows]
    json.dump(catalog, open(os.path.join(a.out, "catalog.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

    css, font = "", a.font
    if a.brand:
        css, b = brand_css(a.brand)
        font = ((b.get("fonts") or {}).get("body") or {}).get("family") or font
    page = open(os.path.join(HERE, "template.html"), encoding="utf-8").read()
    page = (page.replace("{{TITLE}}", html.escape(a.title)).replace("{{LEAD}}", html.escape(a.lead))
                .replace("{{FONT_URL}}", urllib.parse.quote_plus(font) + ":wght@400;500;600")
                .replace("{{FONT}}", f"'{font}'").replace("/*BRAND*/", css)
                .replace("/*GH*/", "var GH=" + json.dumps(a.github_repo) + ";")
                .replace("/*CATALOG*/", json.dumps(catalog, ensure_ascii=False).replace("<", "\\u003c")))
    open(os.path.join(a.out, "index.html"), "w", encoding="utf-8").write(page)
    print(f"готово: {os.path.join(a.out, 'index.html')} ({len(catalog)} роликов)")


if __name__ == "__main__":
    main()
