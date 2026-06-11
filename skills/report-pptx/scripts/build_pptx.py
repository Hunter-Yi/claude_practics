#!/usr/bin/env python
"""reports/{종목명}.md -> reports/{종목명}.pptx

고정 슬라이드 순서:
  표지 -> 종목 개요 -> 재무 요약 -> 가격/추세 -> 뉴스·심리 -> 리스크 -> 한 줄 종합

시각 요소:
  - 재무 요약: KPI 카드 + 표 + 네이티브 막대차트(연도별 매출/영업이익)
  - 가격/추세: KPI 카드 + 표 + 6개월 가격차트 PNG(종가/MA20/MA60/거래량,
    md 1행 제목의 종목코드로 FinanceDataReader 조회 — 실패 시 표만)
  - 뉴스·심리: 심리 배지(긍정/중립/부정)
  - 리스크: 항목별 카드 박스
  - 한 줄 종합: 인용 박스

디자인: KB 옐로우(#FFBC00) 포인트 + 그레이/화이트, 폰트 '맑은 고딕' 고정.
가드레일: 매수/매도·목표가 단정 표현 발견 시 빌드 중단.
"""
import re
import sys
import datetime
import tempfile
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION

# ---------- 디자인 토큰 ----------
ACCENT = RGBColor(0xFF, 0xBC, 0x00)   # KB 옐로우
ACCENT_HEX = "#FFBC00"
DARK = RGBColor(0x33, 0x33, 0x33)
MID = RGBColor(0x59, 0x59, 0x59)
LIGHT = RGBColor(0xF2, 0xF2, 0xF2)
CARD_BG = RGBColor(0xF8, 0xF8, 0xF8)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
FONT = "맑은 고딕"

SLIDE_W, SLIDE_H = Inches(13.333), Inches(7.5)
MARGIN = Inches(0.6)
BODY_TOP_IN = 1.45
BODY_BOTTOM_IN = 7.5 - 0.55

SECTION_ORDER = [
    (("개요",), "종목 개요", "overview"),
    (("재무",), "재무 요약", "financial"),
    (("가격", "추세", "차트", "기술"), "가격 / 추세", "price"),
    (("뉴스", "심리", "센티"), "뉴스 · 심리", "news"),
    (("리스크", "위험"), "리스크", "risk"),
    (("종합", "결론", "의견"), "한 줄 종합", "summary"),
]

FORBIDDEN = [
    r"매수\s*(추천|권고|의견|하세요|해야)", r"매도\s*(추천|권고|의견|하세요|해야)",
    r"보유\s*(추천|권고|의견)", r"강력\s*매수", r"적극\s*매수",
    r"목표가\s*[\d,.]+", r"목표주가\s*[\d,.]+",
    r"비중\s*(확대|축소)\s*(추천|권고|의견|하세요|해야)?",
]


# ---------- 마크다운 파싱 ----------
def parse_sections(md_text):
    sections, current, buf = {}, None, []
    for line in md_text.splitlines():
        m = re.match(r"^#{2,3}\s+(.*)", line)
        if m:
            if current is not None:
                sections[current] = buf
            current, buf = m.group(1).strip(), []
        elif current is not None:
            buf.append(line)
    if current is not None:
        sections[current] = buf
    return sections


def find_section(sections, keywords):
    for header, body in sections.items():
        if any(k in header for k in keywords):
            return body
    return None


def parse_blocks(lines):
    blocks, i = [], 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            if rows:
                blocks.append(("table", rows))
            continue
        m = re.match(r"^(\s*)[-*]\s+(.*)", line)
        if m:
            blocks.append(("bullet", m.group(2).strip(), len(m.group(1)) // 2))
        elif line.strip():
            blocks.append(("para", line.strip()))
        i += 1
    return blocks


def strip_md(text):
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)


def parse_num(s):
    """'258.9조원' -> 258.9, '299,500원' -> 299500.0, 실패 시 None"""
    m = re.search(r"-?[\d,]+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group().replace(",", ""))
    except ValueError:
        return None


# ---------- 텍스트/도형 헬퍼 ----------
def set_font(run, size, color=DARK, bold=False):
    f = run.font
    f.name, f.size, f.bold = FONT, Pt(size), bold
    f.color.rgb = color
    rPr = run._r.get_or_add_rPr()
    ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    for tag in ("latin", "ea"):
        el = rPr.find(ns + tag)
        if el is None:
            el = rPr.makeelement(ns + tag, {})
            rPr.append(el)
        el.set("typeface", FONT)


def add_rich_text(paragraph, text, size, color=DARK):
    for part in re.split(r"(\*\*[^*]+\*\*)", strip_md(text)):
        if not part:
            continue
        bold = part.startswith("**") and part.endswith("**")
        run = paragraph.add_run()
        run.text = part.strip("*") if bold else part
        set_font(run, size, color, bold)


def add_box(slide, x, y, w, h):
    box = slide.shapes.add_textbox(x, y, w, h)
    box.text_frame.word_wrap = True
    return box


def add_rect(slide, x, y, w, h, color, rounded=False):
    shape = MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE
    rect = slide.shapes.add_shape(shape, x, y, w, h)
    rect.fill.solid()
    rect.fill.fore_color.rgb = color
    rect.line.fill.background()
    rect.shadow.inherit = False
    return rect


def new_slide(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


def add_title_bar(slide, title, page_no):
    add_rect(slide, MARGIN, Inches(1.18), Inches(0.55), Inches(0.06), ACCENT)
    box = add_box(slide, MARGIN, Inches(0.45), Inches(10), Inches(0.7))
    p = box.text_frame.paragraphs[0]
    add_rich_text(p, title, 24)
    p.runs[0].font.bold = True
    foot = add_box(slide, SLIDE_W - Inches(1.2), SLIDE_H - Inches(0.45),
                   Inches(0.7), Inches(0.3))
    fp = foot.text_frame.paragraphs[0]
    fp.alignment = PP_ALIGN.RIGHT
    add_rich_text(fp, str(page_no), 10, MID)


def add_caption(slide, x, y, w, text):
    box = add_box(slide, x, Inches(y), w, Inches(0.25))
    add_rich_text(box.text_frame.paragraphs[0], text, 8.5, MID)


# ---------- 시각 컴포넌트 ----------
def add_kpi_cards(slide, cards, y_in, x_in=0.6, total_w_in=12.13):
    """cards: [(label, value, sub)] 최대 4개. 반환: 사용 높이(인치)."""
    cards = cards[:4]
    n = len(cards)
    if n == 0:
        return 0
    gap, card_h = 0.18, 1.05
    card_w = (total_w_in - gap * (n - 1)) / n
    for i, (label, value, sub) in enumerate(cards):
        x = Inches(x_in + i * (card_w + gap))
        add_rect(slide, x, Inches(y_in), Inches(card_w), Inches(card_h),
                 CARD_BG, rounded=True)
        add_rect(slide, x + Inches(0.12), Inches(y_in), Inches(0.5),
                 Inches(0.045), ACCENT)
        box = add_box(slide, x + Inches(0.15), Inches(y_in + 0.1),
                      Inches(card_w - 0.3), Inches(card_h - 0.18))
        tf = box.text_frame
        add_rich_text(tf.paragraphs[0], label, 10, MID)
        p2 = tf.add_paragraph()
        add_rich_text(p2, value, 19)
        if p2.runs:
            p2.runs[0].font.bold = True
        if sub:
            p3 = tf.add_paragraph()
            add_rich_text(p3, sub, 8.5, MID)
    return card_h + 0.22


def add_table_block(slide, rows, x, top_in, w, max_h_in, compact=False):
    n_cols = max(len(r) for r in rows)
    rows = [r + [""] * (n_cols - len(r)) for r in rows]
    header_h, row_h = (0.36, 0.3) if compact else (0.42, 0.34)
    max_rows = max(2, int((max_h_in - header_h) / row_h) + 1)
    if len(rows) > max_rows:
        omitted = len(rows) - (max_rows - 1)
        rows = rows[: max_rows - 1] + [[f"… 외 {omitted}행 생략"] + [""] * (n_cols - 1)]
    h = Inches(header_h + row_h * (len(rows) - 1))
    table = slide.shapes.add_table(len(rows), n_cols, x, Inches(top_in), w, h).table
    base = 10 if compact else 11
    cell_size = base if n_cols <= 5 else (base - 1 if n_cols <= 7 else base - 2)
    for ri, row in enumerate(rows):
        for ci, val in enumerate(row):
            cell = table.cell(ri, ci)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_top = cell.margin_bottom = Pt(2)
            cell.fill.solid()
            cell.fill.fore_color.rgb = (
                DARK if ri == 0 else (LIGHT if ri % 2 == 0 else WHITE))
            p = cell.text_frame.paragraphs[0]
            add_rich_text(p, val, cell_size if ri else cell_size + 1,
                          WHITE if ri == 0 else DARK)
            if ri == 0 and p.runs:
                p.runs[0].font.bold = True
    return h.inches


def add_bullets(slide, items, x, y_in, w, size=12):
    """items: [(text, depth)]. 반환: 사용 높이(인치, 근사)."""
    if not items:
        return 0
    box = add_box(slide, x, Inches(y_in), w, Inches(0.32 * len(items) + 0.1))
    tf = box.text_frame
    for i, (text, depth) in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(6)
        p.level = min(depth, 2)
        add_rich_text(p, "▪  " if depth == 0 else "–  ", size,
                      ACCENT if depth == 0 else MID)
        add_rich_text(p, text, size)
    return 0.32 * len(items) + 0.15


def add_financial_chart(slide, rows, x, y_in, w, h):
    """표에서 연도별 매출/영업이익을 뽑아 네이티브 막대차트 생성. 실패 시 False."""
    header = rows[0]
    cats = [c for c in header[1:] if c]
    series = []
    for row in rows[1:]:
        name = row[0]
        if re.search(r"매출", name) or (re.search(r"영업이익", name)
                                        and "률" not in name and "율" not in name):
            vals = [parse_num(v) for v in row[1:len(cats) + 1]]
            if all(v is not None for v in vals):
                series.append((re.sub(r"\*", "", name), vals))
    if not series:
        return False
    data = CategoryChartData()
    data.categories = cats
    for name, vals in series[:2]:
        data.add_series(name, vals)
    gf = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED,
                                x, Inches(y_in), w, h, data)
    chart = gf.chart
    chart.has_title = False
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.BOTTOM
    chart.legend.include_in_layout = False
    chart.font.size, chart.font.name = Pt(10), FONT
    colors = [RGBColor(0xBF, 0xBF, 0xBF), ACCENT]
    for i, s in enumerate(chart.series):
        s.format.fill.solid()
        s.format.fill.fore_color.rgb = colors[i % 2]
    plot = chart.plots[0]
    plot.gap_width = 120
    return True


def make_price_chart(code, out_png):
    """FDR 6개월 일봉 차트 PNG 생성. 반환: KPI dict 또는 None."""
    import FinanceDataReader as fdr
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates

    end = datetime.date.today()
    df = fdr.DataReader(code, end - datetime.timedelta(days=290))
    if df is None or df.empty or len(df) < 30:
        return None
    df["MA20"] = df["Close"].rolling(20).mean()
    df["MA60"] = df["Close"].rolling(60).mean()
    df = df.tail(126)  # 약 6개월 표시

    fig, (ax, axv) = plt.subplots(
        2, 1, figsize=(7.0, 4.3), dpi=150, sharex=True,
        gridspec_kw={"height_ratios": [3.2, 1], "hspace": 0.08})
    ax.plot(df.index, df["Close"], color="#333333", lw=1.7, label="Close")
    ax.plot(df.index, df["MA20"], color=ACCENT_HEX, lw=1.4, label="MA20")
    ax.plot(df.index, df["MA60"], color="#A6A6A6", lw=1.2, ls="--", label="MA60")
    ax.scatter([df.index[-1]], [df["Close"].iloc[-1]], color=ACCENT_HEX,
               zorder=5, s=28)
    ax.legend(loc="upper left", frameon=False, fontsize=8, ncols=3)
    ax.grid(axis="y", color="#E6E6E6", lw=0.7)
    axv.bar(df.index, df["Volume"], color="#C9C9C9", width=1.0)
    axv.grid(axis="y", color="#E6E6E6", lw=0.7)
    for a in (ax, axv):
        for sp in a.spines.values():
            sp.set_color("#CCCCCC")
        a.tick_params(colors="#595959", labelsize=8)
        a.yaxis.set_major_formatter(
            matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    axv.xaxis.set_major_formatter(mdates.DateFormatter("%y-%m"))
    fig.savefig(out_png, bbox_inches="tight", facecolor="white")
    plt.close(fig)

    close = df["Close"]
    def pct(n):
        if len(close) <= n:
            return None
        return (close.iloc[-1] / close.iloc[-1 - n] - 1) * 100
    return {"close": close.iloc[-1], "w1": pct(5), "m1": pct(21),
            "m6": pct(125 if len(close) > 125 else len(close) - 1),
            "date": df.index[-1].strftime("%Y-%m-%d")}


# ---------- 슬라이드 빌더 ----------
def add_cover(prs, stock, date_str):
    slide = new_slide(prs)
    add_rect(slide, 0, 0, Inches(0.18), SLIDE_H, ACCENT)
    add_rect(slide, MARGIN, Inches(2.55), Inches(1.6), Inches(0.09), ACCENT)
    sub = add_box(slide, MARGIN, Inches(2.0), Inches(10), Inches(0.5))
    add_rich_text(sub.text_frame.paragraphs[0], "종목 리서치 리포트", 16, MID)
    title = add_box(slide, MARGIN, Inches(2.85), Inches(11.5), Inches(1.4))
    add_rich_text(title.text_frame.paragraphs[0], stock, 54)
    title.text_frame.paragraphs[0].runs[0].font.bold = True
    meta = add_box(slide, MARGIN, Inches(4.45), Inches(10), Inches(0.9))
    tf = meta.text_frame
    add_rich_text(tf.paragraphs[0], f"작성일  {date_str}", 14, MID)
    p2 = tf.add_paragraph()
    add_rich_text(p2, "단기 트레이딩 관점  |  무료 공개 데이터 기반 학습용", 12, MID)


def split_blocks(blocks):
    tables = [b[1] for b in blocks if b[0] == "table"]
    texts = [(b[1], b[2] if b[0] == "bullet" else 0)
             for b in blocks if b[0] != "table"]
    return tables, texts


def build_financial(slide, blocks):
    tables, texts = split_blocks(blocks)
    y = BODY_TOP_IN
    if tables:
        rows, header = tables[0], tables[0][0]
        latest = len(header) - 1
        cards = []
        for row in rows[1:]:
            if len(cards) >= 4 or len(row) <= latest:
                continue
            cards.append((f"{row[0]} ({header[latest]})", row[latest], ""))
        y += add_kpi_cards(slide, cards, y)
        col_w = Inches(6.1)
        table_h = add_table_block(slide, rows, MARGIN, y, col_w,
                                  BODY_BOTTOM_IN - y, compact=True)
        chart_x = MARGIN + col_w + Inches(0.3)
        chart_w = SLIDE_W - chart_x - MARGIN
        chart_h = Inches(min(3.3, BODY_BOTTOM_IN - y - 0.3))
        if add_financial_chart(slide, rows, chart_x, y, chart_w, chart_h):
            add_caption(slide, chart_x, y + chart_h.inches + 0.05, chart_w,
                        "차트 수치 출처: 좌측 표와 동일")
        y += max(table_h, chart_h.inches + 0.3) + 0.2
    add_bullets(slide, texts[:4], MARGIN, y, SLIDE_W - MARGIN * 2, size=11)


def build_price(slide, blocks, stock_code):
    tables, texts = split_blocks(blocks)
    y = BODY_TOP_IN
    kpi = None
    png = None
    if stock_code:
        try:
            png = Path(tempfile.gettempdir()) / f"price_{stock_code}.png"
            kpi = make_price_chart(stock_code, png)
        except Exception as e:
            print(f"[주의] 가격 차트 생성 실패({e.__class__.__name__}) — 표로 대체합니다")
            kpi, png = None, None
    if kpi:
        fmt = lambda v: ("-" if v is None else f"{v:+.1f}%")
        src = f"FDR, {kpi['date']}"
        y += add_kpi_cards(slide, [
            ("종가", f"{kpi['close']:,.0f}원", src),
            ("1주 수익률", fmt(kpi["w1"]), src),
            ("1개월 수익률", fmt(kpi["m1"]), src),
            ("6개월 수익률", fmt(kpi["m6"]), src)], y)
        col_w = Inches(5.5)
        if tables:
            add_table_block(slide, tables[0], MARGIN, y, col_w,
                            BODY_BOTTOM_IN - y - 0.3, compact=True)
        img_x = MARGIN + col_w + Inches(0.3)
        img_w = Emu(SLIDE_W - img_x - MARGIN)
        slide.shapes.add_picture(str(png), img_x, Inches(y), width=img_w)
        img_h = img_w.inches * 4.3 / 7.0
        add_caption(slide, img_x, y + img_h + 0.08, img_w,
                    f"6개월 일봉 · 종가/MA20/MA60/거래량 (출처: FinanceDataReader, "
                    f"일별·지연 데이터, 기준일 {kpi['date']})")
        bullets_y = y + max(img_h + 0.35,
                            0.36 + 0.3 * (len(tables[0]) if tables else 0))
        add_bullets(slide, texts[:3], MARGIN, bullets_y,
                    SLIDE_W - MARGIN * 2, size=11)
    else:
        if tables:
            y += add_table_block(slide, tables[0], MARGIN, y,
                                 SLIDE_W - MARGIN * 2,
                                 BODY_BOTTOM_IN - y - 1.0) + 0.25
        add_bullets(slide, texts[:4], MARGIN, y, SLIDE_W - MARGIN * 2)


def build_news(slide, blocks, raw_text):
    tables, texts = split_blocks(blocks)
    m = re.search(r"심리[^\n]*?(긍정|중립|부정)", raw_text)
    if m:
        label = m.group(1)
        chip = add_rect(slide, SLIDE_W - Inches(3.2), Inches(0.55),
                        Inches(2.6), Inches(0.55), ACCENT, rounded=True)
        tf = chip.text_frame
        tf.word_wrap = False
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        add_rich_text(p, f"시장 심리 : {label}", 14, DARK)
        p.runs[0].font.bold = True
    y = BODY_TOP_IN
    for rows in tables[:1]:
        y += add_table_block(slide, rows, MARGIN, y, SLIDE_W - MARGIN * 2,
                             3.0, compact=True) + 0.25
    add_bullets(slide, texts[:8], MARGIN, y, SLIDE_W - MARGIN * 2, size=11.5)


def build_risk(slide, blocks):
    _, texts = split_blocks(blocks)
    items, current = [], None
    for text, depth in texts:
        if depth == 0:
            current = [text, []]
            items.append(current)
        elif current:
            current[1].append(text)
    items = items[:4]
    if not items:
        return
    y = BODY_TOP_IN
    box_h = min(1.25, (BODY_BOTTOM_IN - y - 0.15 * (len(items) - 1)) / len(items))
    for title_text, subs in items:
        add_rect(slide, MARGIN, Inches(y), SLIDE_W - MARGIN * 2,
                 Inches(box_h), CARD_BG, rounded=True)
        add_rect(slide, MARGIN, Inches(y), Inches(0.07), Inches(box_h), ACCENT)
        box = add_box(slide, MARGIN + Inches(0.25), Inches(y + 0.08),
                      SLIDE_W - MARGIN * 2 - Inches(0.5), Inches(box_h - 0.16))
        tf = box.text_frame
        head, _, rest = title_text.partition(":")
        add_rich_text(tf.paragraphs[0], head.strip(), 12.5)
        if tf.paragraphs[0].runs:
            tf.paragraphs[0].runs[0].font.bold = True
        body = rest.strip() or " / ".join(subs[:2])
        if body:
            p2 = tf.add_paragraph()
            add_rich_text(p2, body[:220], 10.5, MID)
        y += box_h + 0.15


def build_summary(slide, blocks):
    _, texts = split_blocks(blocks)
    text = " ".join(t for t, _ in texts)[:600]
    y = 2.2
    add_rect(slide, MARGIN, Inches(y), Inches(0.1), Inches(2.4), ACCENT)
    box = add_box(slide, MARGIN + Inches(0.45), Inches(y + 0.1),
                  SLIDE_W - MARGIN * 2 - Inches(0.6), Inches(2.2))
    add_rich_text(box.text_frame.paragraphs[0], text, 16)
    foot = add_box(slide, MARGIN, SLIDE_H - Inches(0.65),
                   SLIDE_W - MARGIN * 2, Inches(0.35))
    add_rich_text(foot.text_frame.paragraphs[0],
                  "※ 본 분석은 학습용이며, 매수·매도 등 투자 권유가 아닙니다.",
                  10, MID)


def build_generic(slide, blocks):
    tables, texts = split_blocks(blocks)
    y = BODY_TOP_IN
    for rows in tables[:1]:
        y += add_table_block(slide, rows, MARGIN, y, SLIDE_W - MARGIN * 2,
                             BODY_BOTTOM_IN - y - 1.2) + 0.25
    add_bullets(slide, texts[:8], MARGIN, y, SLIDE_W - MARGIN * 2)


# ---------- 메인 ----------
def main():
    if len(sys.argv) < 2:
        sys.exit("usage: build_pptx.py <종목명 | reports/종목명.md>")
    arg = sys.argv[1]
    md_path = Path(arg) if arg.endswith(".md") else Path("reports") / f"{arg}.md"
    if not md_path.exists():
        sys.exit(f"[오류] 입력 파일이 없습니다: {md_path}")
    md_text = md_path.read_text(encoding="utf-8")
    stock = md_path.stem

    violations = []
    for n, line in enumerate(md_text.splitlines(), 1):
        if any(re.search(pat, line) for pat in FORBIDDEN):
            violations.append(f"  {md_path.name}:{n}  {line.strip()[:80]}")
    if violations:
        print("[중단] 단정적 투자 권유 표현이 발견됐습니다. 해당 문장을 수정한 뒤 다시 실행하세요:")
        print("\n".join(violations))
        sys.exit(1)

    # h1 제목에서 종목코드 추출: "# 삼성전자 (005930)"
    code_m = re.search(r"^#\s.*?\((\d{6})\)", md_text, re.M)
    stock_code = code_m.group(1) if code_m else None
    if not stock_code:
        print("[주의] md 제목에서 종목코드를 찾지 못했습니다 — 가격 차트는 생략됩니다 "
              "(형식: # 종목명 (005930))")

    sections = parse_sections(md_text)
    date_str = datetime.date.today().strftime("%Y-%m-%d")

    prs = Presentation()
    prs.slide_width, prs.slide_height = SLIDE_W, SLIDE_H
    add_cover(prs, stock, date_str)

    page, missing = 2, []
    for keywords, title, kind in SECTION_ORDER:
        body = find_section(sections, keywords)
        if body is None:
            missing.append(title)
            continue
        slide = new_slide(prs)
        add_title_bar(slide, title, page)
        blocks = parse_blocks(body)
        if kind == "financial":
            build_financial(slide, blocks)
        elif kind == "price":
            build_price(slide, blocks, stock_code)
        elif kind == "news":
            build_news(slide, blocks, "\n".join(body))
        elif kind == "risk":
            build_risk(slide, blocks)
        elif kind == "summary":
            build_summary(slide, blocks)
        else:
            build_generic(slide, blocks)
        page += 1

    # 마지막 슬라이드: 데이터 출처·기준일 목록 (md의 "(출처: ...)" 자동 수집)
    sources = []
    for s in re.findall(r"\(\s*출처\s*[::]\s*([^)]+)\)", md_text):
        s = s.strip()
        if s not in sources:
            sources.append(s)
    if sources:
        slide = new_slide(prs)
        add_title_bar(slide, "데이터 출처 · 기준일", page)
        add_bullets(slide, [(s, 0) for s in sources[:14]],
                    MARGIN, BODY_TOP_IN, SLIDE_W - MARGIN * 2, size=11)
        foot = add_box(slide, MARGIN, SLIDE_H - Inches(0.65),
                       SLIDE_W - MARGIN * 2, Inches(0.35))
        add_rich_text(foot.text_frame.paragraphs[0],
                      "※ 본 리포트는 무료 공개 데이터 기반 학습용이며, "
                      "투자 행동에 대한 최종 판단은 사람의 몫입니다.", 10, MID)
        page += 1
    else:
        print("[주의] md에서 '(출처: ...)' 표기를 찾지 못했습니다 — "
              "출처 목록 슬라이드가 생략됩니다. 가드레일 위반 여부를 확인하세요.")

    out = md_path.with_suffix(".pptx")
    prs.save(out)
    print(f"[완료] {out}  ({page - 1}슬라이드)")
    if missing:
        print(f"[주의] md에서 찾지 못해 건너뛴 섹션: {', '.join(missing)}")


if __name__ == "__main__":
    main()
