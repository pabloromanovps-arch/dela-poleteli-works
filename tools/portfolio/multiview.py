#!/usr/bin/env python3
"""Презентация-портфолио / КП из спецификации: один макет → PDF со ссылками + редактируемый PPTX + превью.

  python tools/portfolio/multiview.py spec.yaml --out projects/<id>/client/portfolio [--theme multiview|rider|poster]

Спецификация (YAML/JSON):
  theme: multiview          # шаблон оформления (см. THEMES)
  contact: "TG: @name"      # на каждой странице, ссылка t.me
  pages:
    - layout: hero|wall|strips
      title: "Раздел"
      items: [{image: img/a.jpg, title: "Подпись", fmt: "1920×1080", link: "https://..."}]
Раскладки: hero — один кадр на всю страницу; wall — до 9 кадров (главный 2×2 + сетка 16:9);
strips — широкие экраны (борта, панорамы) полосами во всю ширину; reels — вертикальные 9:16 рядом;
prices — страница «Стоимость» (rows: service, note, price). logo: путь к логотипу — подпись страниц.
Шаблоны: multiview — стена мониторов аппаратной (тёмный, tally-рамка у главного кадра);
rider — тех-райдер (светлый, размер экрана под главным кадром, синие «чертёжные» линии);
poster — афиша (светлый, крупный узкий заголовок капсом).
PDF: Playwright (Python или Node) → установленный Chrome/Edge → LibreOffice из PPTX.
PPTX редактируемый; для точного вида нужны установленные шрифты темы (все — OFL, Google Fonts).
"""
import argparse, glob, html, json, os, re, shutil, subprocess, sys, tempfile

import yaml
from PIL import Image

W, H = 1920, 1080
M = 48
BAR = 132
LABEL = 34

THEMES = {
    "multiview": dict(name="Мультивьюер", bg="#101112", ink="#E9E7E2", mute="#9A9893", tile="#000000",
                      label_bg="#000000", label_alpha=0.8, label_ink="#E9E7E2", label_mute="#9A9893",
                      accent="#D7261E", accent_w=5, gap=6, head_font="Golos Text", body_font="Golos Text",
                      head_size=72, head_weight=700, upper=False, dims=False,
                      fonts="family=Golos+Text:wght@400;500;700"),
    "rider": dict(name="Тех-райдер", bg="#EDECE8", ink="#14161A", mute="#5A5D63", tile="#D9D8D3",
                  label_bg="#EDECE8", label_alpha=0.92, label_ink="#14161A", label_mute="#2F6FB0",
                  accent="#2F6FB0", accent_w=2, gap=14, head_font="IBM Plex Sans", body_font="IBM Plex Sans",
                  head_size=72, head_weight=700, upper=False, dims=True,
                  fonts="family=IBM+Plex+Sans:wght@400;500;700"),
    "poster": dict(name="Афиша", bg="#F4F1EA", ink="#121212", mute="#6B675E", tile="#121212",
                   label_bg="#121212", label_alpha=0.86, label_ink="#F4F1EA", label_mute="#B9B3A6",
                   accent="#121212", accent_w=8, gap=10, head_font="Oswald", body_font="Golos Text",
                   head_size=104, head_weight=700, upper=True, dims=False,
                   fonts="family=Oswald:wght@500;700&family=Golos+Text:wght@400;500"),
}


def ratio(path):
    try:
        w, h = Image.open(path).size
        return w / h
    except Exception:
        return 16 / 9


def tg_link(contact):
    m = re.search(r"@([A-Za-z0-9_]{4,})", contact or "")
    return f"https://t.me/{m.group(1)}" if m else None


def layout(page, base, th):
    """→ список боксов (px на странице 1920×1080)."""
    G = th["gap"]
    boxes, items = [], page.get("items", [])
    kind = page.get("layout", "wall")
    top = M
    bar = BAR + (40 if th["head_size"] > 80 else 0)
    if kind != "hero":
        boxes.append(dict(kind="title", x=M, y=M, w=W - 2 * M, h=bar - 24, text=page.get("title", "")))
        top = M + bar
    dims_h = 30 if th["dims"] else 0
    avail_w, avail_h = W - 2 * M, H - top - M - dims_h
    if kind == "hero":
        boxes.append(dict(kind="img", x=M, y=M, w=avail_w, h=avail_h, tally=True, **items[0]))
    elif kind == "reels":  # вертикальные ролики 9:16 во всю высоту, рядом
        h = avail_h
        w = h * 9 / 16
        n = len(items)
        if n * w + (n - 1) * G > avail_w:
            w = (avail_w - (n - 1) * G) / n; h = w * 16 / 9
        x = M + (avail_w - (n * w + (n - 1) * G)) / 2
        for i, it in enumerate(items):
            boxes.append(dict(kind="img", x=x + i * (w + G), y=top, w=w, h=h, tally=(i == 0), **it))
    elif kind == "prices":  # «Стоимость»: строки услуга — описание — цена
        rows = page.get("rows", [])
        rh = min(96, avail_h / max(1, len(rows)))
        for i, r in enumerate(rows):
            boxes.append(dict(kind="price", x=M, y=top + i * rh, w=avail_w, h=rh, **r))
    elif kind == "strips":
        rs = [ratio(os.path.join(base, it["image"])) for it in items]
        need = sum(avail_w / r for r in rs) + G * (len(items) - 1)
        k = min(1.0, avail_h / need)
        w = avail_w * k
        x, y = M + (avail_w - w) / 2, top
        for i, (it, r) in enumerate(zip(items, rs)):
            h = w / r
            boxes.append(dict(kind="img", x=x, y=y, w=w, h=h, tally=(i == 0), strip=True, **it))
            y += h + G
    else:
        sw = (avail_w - 3 * G) / 4
        sh = sw * 9 / 16
        bw, bh = 2 * sw + G, 2 * sh + G
        cells = [(M, top, bw, bh)]
        for r in range(2):
            for c in range(2):
                cells.append((M + bw + G + c * (sw + G), top + r * (sh + G), sw, sh))
        for c in range(4):
            cells.append((M + c * (sw + G), top + bh + G + dims_h, sw, sh))
        n = min(len(items), 9)
        total_h = bh if n <= 5 else bh + G + dims_h + sh
        dy = max(0, (avail_h + dims_h - total_h) / 2)
        for i, (it, (x, y, w, h)) in enumerate(zip(items[:9], cells)):
            boxes.append(dict(kind="img", x=x, y=y + dy, w=w, h=h, tally=(i == 0), **it))
    return boxes


def contained(b):
    return b.get("strip") or abs(ratio(b["_abs"]) - b["w"] / b["h"]) > 0.6


# ---------------- HTML ----------------
def css(th):
    a = th["label_alpha"]
    lb = th["label_bg"].lstrip("#")
    r, g, b = (int(lb[i:i + 2], 16) for i in (0, 2, 4))
    return f"""
@page{{size:{W}px {H}px;margin:0}}
*{{box-sizing:border-box}}
body{{margin:0;background:{th['bg']};font-family:'{th['body_font']}',sans-serif;color:{th['ink']}}}
.pg{{position:relative;width:{W}px;height:{H}px;background:{th['bg']};overflow:hidden;page-break-after:always}}
.t{{position:absolute;background:{th['tile']};overflow:hidden}}
.t a{{position:absolute;inset:0;display:block;color:inherit;text-decoration:none}}
.t img{{position:absolute;inset:0;width:100%;height:100%;display:block}}
.lab{{position:absolute;left:0;right:0;bottom:0;height:{LABEL}px;background:rgba({r},{g},{b},{a});display:flex;align-items:center;
  justify-content:space-between;padding:0 12px;font-size:16px;gap:12px;color:{th['label_ink']}}}
.lab b{{font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.lab i{{font-style:normal;color:{th['label_mute']};white-space:nowrap;font-variant-numeric:tabular-nums}}
.tally{{position:absolute;inset:0;border:{th['accent_w']}px solid {th['accent']}}}
.ttl{{position:absolute;display:flex;align-items:flex-end;gap:28px}}
.ttl h1{{margin:0;font-family:'{th['head_font']}';font-weight:{th['head_weight']};font-size:{th['head_size']}px;line-height:.95;
  letter-spacing:{'0' if th['upper'] else '-.02em'};{'text-transform:uppercase;' if th['upper'] else ''}}}
.tg{{margin-left:auto;color:{th['ink']};font-size:20px;font-weight:500;padding-bottom:8px;text-decoration:none}}
.hero-tg{{position:absolute;right:{M + 14}px;top:{M + 12}px;background:rgba({r},{g},{b},{a});color:{th['label_ink']};padding:6px 12px;
  font-size:20px;font-weight:500;text-decoration:none}}
.sign{{margin-left:auto;display:flex;align-items:flex-end;gap:18px;padding-bottom:8px}}
.sign .tg{{margin:0;padding:0}}
.logo{{height:44px;width:auto;display:block}}
.hero-tg .sign{{padding:0;align-items:center}}
.pr{{position:absolute;display:grid;grid-template-columns:minmax(0,5fr) minmax(0,6fr) minmax(0,3fr);gap:24px;align-items:center;
  border-top:1px solid {th['mute']};font-size:24px}}
.pr b{{font-weight:500}}.pr span{{color:{th['mute']};font-size:18px}}.pr i{{font-style:normal;text-align:right;font-weight:700;font-variant-numeric:tabular-nums}}
.dim{{position:absolute;height:22px;border-top:1px solid {th['accent']};font-size:14px;color:{th['accent']};text-align:center;
  font-variant-numeric:tabular-nums;padding-top:4px}}
.dim:before,.dim:after{{content:"";position:absolute;top:-6px;width:1px;height:11px;background:{th['accent']}}}
.dim:before{{left:0}}.dim:after{{right:0}}
"""


def page_html(boxes, contact, th, hero):
    out = []
    link = html.escape(tg_link(contact) or "#")
    for b in boxes:
        st = f"left:{b['x']:.1f}px;top:{b['y']:.1f}px;width:{b['w']:.1f}px;height:{b['h']:.1f}px"
        if b["kind"] == "title":
            out.append(f'<div class="ttl" style="{st}"><h1>{html.escape(b["text"])}</h1>{sign_html(th, contact, link)}</div>')
            continue
        if b["kind"] == "price":
            out.append(f'<div class="pr" style="{st}"><b>{html.escape(b.get("service", ""))}</b>'
                       f'<span>{html.escape(b.get("note", ""))}</span><i>{html.escape(b.get("price", ""))}</i></div>')
            continue
        fit = "contain" if contained(b) else "cover"
        lab = f'<span class="lab"><b>{html.escape(b.get("title", ""))}</b><i>{html.escape(b.get("fmt", ""))}</i></span>'
        tally = '<span class="tally"></span>' if b.get("tally") else ""
        inner = f'<img src="file://{b["_abs"]}" style="object-fit:{fit}">{lab}{tally}'
        if b.get("link"):
            inner = f'<a href="{html.escape(b["link"])}">{inner}</a>'
        out.append(f'<div class="t" style="{st}">{inner}</div>')
        if th["dims"] and b.get("tally") and b.get("fmt"):  # тех-райдер: размерная линия под главным кадром
            out.append(f'<div class="dim" style="left:{b["x"]:.1f}px;top:{b["y"] + b["h"] + 10:.1f}px;width:{b["w"]:.1f}px">'
                       f'{html.escape(b["fmt"])}</div>')
    if hero:
        out.append(f'<div class="hero-tg">{sign_html(th, contact, link)}</div>')
    return "".join(out)


SIGN = {"logo": None}  # путь к логотипу студии на эту сборку (spec.logo)


def sign_html(th, contact, link):
    """Подпись страницы: логотип и/или Telegram."""
    parts = []
    if SIGN["logo"]:
        parts.append(f'<img class="logo" src="file://{SIGN["logo"]}" alt="">')
    if contact:
        parts.append(f'<a class="tg" href="{link}">{html.escape(contact)}</a>')
    return f'<span class="sign">{"".join(parts)}</span>' if parts else ""


def render_pdf(html_path, pdf_path, th):
    """PDF из HTML: Playwright (Python/Node) → Chrome/Edge headless. Возвращает имя способа или None."""
    head, body = th["head_font"], th["body_font"]
    try:  # 1) Playwright для Python
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page()
            pg.goto("file://" + html_path, wait_until="networkidle")
            pg.evaluate(f"async()=>{{await document.fonts.load('700 72px \"{head}\"');await document.fonts.load('500 16px \"{body}\"');await document.fonts.ready}}")
            pg.pdf(path=pdf_path, width=f"{W}px", height=f"{H}px", print_background=True, prefer_css_page_size=True)
            b.close()
        return "playwright-python"
    except Exception:
        pass
    if shutil.which("node"):  # 2) Playwright для Node
        js = (f"const {{chromium}}=require('playwright');(async()=>{{const b=await chromium.launch();const p=await b.newPage();"
              f"await p.goto('file://{html_path}',{{waitUntil:'networkidle'}});"
              f"await p.evaluate(async()=>{{await document.fonts.load('700 72px \"{head}\"');await document.fonts.load('500 16px \"{body}\"');await document.fonts.ready}});"
              f"await p.pdf({{path:'{pdf_path}',width:'{W}px',height:'{H}px',printBackground:true,preferCSSPageSize:true}});await b.close();}})();")
        jsf = pdf_path + ".js"
        open(jsf, "w").write(js)
        ok = subprocess.run(["node", jsf], capture_output=True).returncode == 0
        os.remove(jsf)
        if ok and os.path.exists(pdf_path):
            return "playwright-node"
    cands = [shutil.which(x) for x in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge")]
    cands += glob.glob(r"C:\Program Files*\Google\Chrome\Application\chrome.exe") + \
        glob.glob(r"C:\Program Files*\Microsoft\Edge\Application\msedge.exe") + \
        ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    for c in [c for c in cands if c and os.path.exists(c)]:  # 3) установленный браузер
        r = subprocess.run([c, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--virtual-time-budget=15000",
                            f"--print-to-pdf={pdf_path}", "file://" + html_path], capture_output=True)
        if r.returncode == 0 and os.path.exists(pdf_path):
            return os.path.basename(c)
    return None


# ---------------- PPTX ----------------
def to_pptx(all_boxes, pptx_path, heroes, contact, th):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.oxml.ns import qn
    from pptx.util import Emu, Pt

    E = 12192000 / W
    rgb = lambda h: RGBColor.from_string(h.lstrip("#"))
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)
    link = tg_link(contact)

    def rect(s, x, y, w, h, color, alpha=None, line=None, lw=0):
        r = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, int(x * E), int(y * E), int(w * E), int(h * E))
        r.shadow.inherit = False
        if color:
            r.fill.solid(); r.fill.fore_color.rgb = rgb(color)
            if alpha is not None:
                clr = r.fill._xPr.find(qn("a:solidFill"))[0]
                clr.append(clr.makeelement(qn("a:alpha"), {"val": str(int(alpha * 100000))}))
        else:
            r.fill.background()
        if line:
            r.line.color.rgb = rgb(line); r.line.width = Pt(lw)
        else:
            r.line.fill.background()
        return r

    def text(s, x, y, w, h, t, size, color, font, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.MIDDLE, url=None):
        tb = s.shapes.add_textbox(int(x * E), int(y * E), int(w * E), int(h * E))
        tf = tb.text_frame; tf.word_wrap = False; tf.vertical_anchor = anchor
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        p = tf.paragraphs[0]; p.alignment = align
        r = p.add_run(); r.text = t; r.font.size = Pt(size * 0.75); r.font.bold = bold
        r.font.name = font; r.font.color.rgb = rgb(color)
        if url:
            r.hyperlink.address = url
        return tb

    for boxes, hero in zip(all_boxes, heroes):
        s = prs.slides.add_slide(prs.slide_layouts[6])
        s.background.fill.solid(); s.background.fill.fore_color.rgb = rgb(th["bg"])
        for b in boxes:
            if b["kind"] == "price":
                rect(s, b["x"], b["y"], b["w"], 1, th["mute"])
                text(s, b["x"], b["y"], b["w"] * 0.36, b["h"], b.get("service", ""), 24, th["ink"], th["body_font"])
                text(s, b["x"] + b["w"] * 0.38, b["y"], b["w"] * 0.42, b["h"], b.get("note", ""), 18, th["mute"], th["body_font"])
                text(s, b["x"] + b["w"] * 0.8, b["y"], b["w"] * 0.2, b["h"], b.get("price", ""), 24, th["ink"], th["body_font"],
                     bold=True, align=PP_ALIGN.RIGHT)
                continue
            if b["kind"] == "title":
                if SIGN["logo"]:
                    lw, lh = Image.open(SIGN["logo"]).size
                    hh = 44; ww = hh * lw / lh
                    xr = b["x"] + b["w"] - ww - (220 if contact else 0)
                    s.shapes.add_picture(SIGN["logo"], int(xr * E), int((b["y"] + b["h"] - 8 - hh) * E), int(ww * E), int(hh * E))
                t = b["text"].upper() if th["upper"] else b["text"]
                text(s, b["x"], b["y"], b["w"] * 0.7, b["h"], t, th["head_size"], th["ink"], th["head_font"], bold=True,
                     anchor=MSO_ANCHOR.BOTTOM)
                if contact:
                    text(s, b["x"] + b["w"] * 0.7, b["y"], b["w"] * 0.3, b["h"] - 8, contact, 20, th["ink"], th["body_font"],
                         align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.BOTTOM, url=link)
                continue
            bx, by, bw, bh = b["x"], b["y"], b["w"], b["h"]
            rect(s, bx, by, bw, bh, th["tile"])
            iw, ih = Image.open(b["_abs"]).size
            if contained(b):
                k = min(bw / iw, bh / ih); pw, ph = iw * k, ih * k
                pic = s.shapes.add_picture(b["_abs"], int((bx + (bw - pw) / 2) * E), int((by + (bh - ph) / 2) * E), int(pw * E), int(ph * E))
            else:
                pic = s.shapes.add_picture(b["_abs"], int(bx * E), int(by * E), int(bw * E), int(bh * E))
                ir, br = iw / ih, bw / bh
                if ir > br:
                    c = (1 - br / ir) / 2; pic.crop_left = pic.crop_right = c
                else:
                    c = (1 - ir / br) / 2; pic.crop_top = pic.crop_bottom = c
            if b.get("link"):
                pic.click_action.hyperlink.address = b["link"]
            rect(s, bx, by + bh - LABEL, bw, LABEL, th["label_bg"], alpha=th["label_alpha"])
            text(s, bx + 12, by + bh - LABEL, bw * 0.7, LABEL, b.get("title", ""), 16, th["label_ink"], th["body_font"])
            text(s, bx + bw * 0.7, by + bh - LABEL, bw * 0.3 - 12, LABEL, b.get("fmt", ""), 16, th["label_mute"], th["body_font"],
                 align=PP_ALIGN.RIGHT)
            if b.get("tally"):
                aw = th["accent_w"]
                rect(s, bx + aw / 2, by + aw / 2, bw - aw, bh - aw, None, line=th["accent"], lw=aw * 0.75)
                if th["dims"] and b.get("fmt"):
                    rect(s, bx, by + bh + 10, bw, 1, th["accent"])
                    text(s, bx, by + bh + 14, bw, 20, b["fmt"], 14, th["accent"], th["body_font"], align=PP_ALIGN.CENTER)
        if hero and contact:
            text(s, W - M - 360, M + 12, 346, 34, contact, 20, th["label_ink"], th["body_font"], align=PP_ALIGN.RIGHT, url=link)
    prs.save(pptx_path)


def build(spec, base, out, theme=None):
    """Собрать PDF + PPTX + превью. Возвращает dict с путями и способом рендера PDF."""
    th = THEMES[theme or spec.get("theme") or "multiview"]
    contact = spec.get("contact", "")
    SIGN["logo"] = os.path.abspath(os.path.join(base, spec["logo"])) if spec.get("logo") else None
    if SIGN["logo"] and not os.path.exists(SIGN["logo"]):
        raise FileNotFoundError(SIGN["logo"])
    all_boxes, heroes, pages = [], [], []
    for pg in spec["pages"]:
        if not pg.get("items") and not pg.get("rows"):
            continue
        boxes = layout(pg, base, th)
        for b in boxes:
            if b["kind"] == "img":
                b["_abs"] = os.path.abspath(os.path.join(base, b["image"]))
                if not os.path.exists(b["_abs"]):
                    raise FileNotFoundError(b["_abs"])
        hero = pg.get("layout") == "hero"
        all_boxes.append(boxes); heroes.append(hero)
        pages.append(f'<div class="pg">{page_html(boxes, contact, th, hero)}</div>')
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    pdf, pptx = os.path.abspath(out + ".pdf"), os.path.abspath(out + ".pptx")
    doc = (f'<html><head><meta charset="utf-8"><link href="https://fonts.googleapis.com/css2?{th["fonts"]}&display=block" '
           f'rel="stylesheet"><style>{css(th)}</style></head><body>{"".join(pages)}</body></html>')
    hp = os.path.abspath(out + ".html")
    open(hp, "w", encoding="utf-8").write(doc)
    to_pptx(all_boxes, pptx, heroes, contact, th)
    how = render_pdf(hp, pdf, th)
    if not how:  # 4) запасной путь: LibreOffice из PPTX (ссылки на кадрах сохраняются, шрифты — системные)
        so = shutil.which("soffice") or shutil.which("libreoffice")
        if so:
            subprocess.run([so, "--headless", "--convert-to", "pdf", "--outdir", os.path.dirname(pdf), pptx], capture_output=True)
            how = "libreoffice" if os.path.exists(pdf) else None
    os.remove(hp)
    prev = None
    if os.path.exists(pdf) and shutil.which("pdftoppm"):
        prev = os.path.abspath(out + "_preview.png")
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(["pdftoppm", "-png", "-r", "18", pdf, os.path.join(td, "p")], check=True)
            pngs = sorted(os.path.join(td, f) for f in os.listdir(td))
            ims = [Image.open(p).convert("RGB") for p in pngs]
            cols = 3
            tw, thh = ims[0].size
            sheet = Image.new("RGB", (cols * (tw + 8) + 8, ((len(ims) + cols - 1) // cols) * (thh + 8) + 8), (42, 42, 42))
            for i, im in enumerate(ims):
                sheet.paste(im, (8 + (i % cols) * (tw + 8), 8 + (i // cols) * (thh + 8)))
            sheet.save(prev)
    return dict(pdf=pdf if os.path.exists(pdf) else None, pptx=pptx, preview=prev, pdf_engine=how, pages=len(pages),
                theme=th["name"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec")
    ap.add_argument("--out", required=True, help="путь без расширения: .pdf, .pptx, _preview.png")
    ap.add_argument("--theme", choices=list(THEMES))
    a = ap.parse_args()
    spec = (json.load if a.spec.endswith(".json") else yaml.safe_load)(open(a.spec, encoding="utf-8"))
    r = build(spec, os.path.dirname(os.path.abspath(a.spec)), a.out, a.theme)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    if not r["pdf"]:
        sys.exit("PDF не собран: нет ни Playwright, ни Chrome/Edge, ни LibreOffice")


if __name__ == "__main__":
    main()
