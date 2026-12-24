"""
deck_kit.py - the shared slide kit for market report decks.

Everything about the look comes from specs/Market Report Deck Spec.docx and
specs/deck-design-rules.md, written here once so every slide and every market looks
the same:
  - palette (only these colours), Aptos, sizes and positions
  - the six parts of every content slide: section tracker, action title, main body,
    So what box, sources line, slide number (+ speaker notes)
  - chart title block, legend, footnotes
  - native PowerPoint charts (Edit Data works): stacked columns with a split bar for
    part-year actual + estimate and totals above the bars; shapes on top only where a
    chart cannot do it (CAGR arrows, legend)
  - rating matrix (competitor matrix)
  - in-place edits for deck updates: replace text keeping its format, switch every
    font in a deck to Aptos (text, tables, charts, theme)

Minimum text size is 12pt everywhere, footnotes and Est. notes included (Michael,
30 Nov 2026; the spec's layout table says 10pt for footnotes, which is wrong).
"""
import copy
import io
import re

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_TICK_MARK
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

# ---------------------------------------------------------------- palette and type
PALETTE = {
    "navy": "0B2545", "blue1": "1F4E8C", "blue2": "2F63A8", "blue3": "6E9BD1", "blue4": "A9C6EA",
    "blue5": "D3E3F5", "teal": "0B6E72", "light_teal": "7CC6C2", "grey": "9AA3AD",
    "body": "3A4A5C", "muted": "55667A", "slide_bg": "F5F7FA", "appendix_bg": "ECEEF0",
    "cover_bg": "FBFCFD", "cover_panel": "EEF3F9", "black": "000000", "white": "FFFFFF",
    # So what text is "near-white" in the spec's layout table
    "near_white": "E8EEF6",
}
C = {k: RGBColor.from_string(v) for k, v in PALETTE.items()}
FONT = "Aptos"
MIN_PT = 12

# ---------------------------------------------------------------- layout (inches, 13.33 x 7.5)
W, H = 13.333, 7.5
LEFT, RIGHT_EDGE = 0.89, 12.45
TRACKER_Y, TITLE_Y = 0.67, 1.03
BODY_TOP, BODY_BOTTOM = 1.84, 6.39
SOWHAT_X, SOWHAT_W = 9.53, 2.92
BODY_RIGHT = SOWHAT_X - 0.34
SOURCES_Y = 6.72


def new_deck():
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(W), Inches(H)
    set_theme_font(prs, FONT)
    return prs


def blank_slide(prs, background="slide_bg"):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    fill = s.background.fill
    fill.solid()
    fill.fore_color.rgb = C[background]
    return s


# ---------------------------------------------------------------- basic shapes
def text(slide, x, y, w, h, s, size=12, bold=False, italic=False, color="body", align=PP_ALIGN.LEFT,
         anchor=MSO_ANCHOR.TOP, wrap=True, para_space=0):
    """A text box with no inset; each line of s is a paragraph."""
    if size < MIN_PT:
        raise ValueError(f"text below {MIN_PT}pt is not allowed: {size}pt")
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap, tf.vertical_anchor = wrap, anchor
    for m in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
        setattr(tf, m, 0)
    for i, line in enumerate(s.split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        if i and para_space:
            p.space_before = Pt(para_space)
        add_runs(p, line, size, bold, italic, color)
    return tb


EST_RE = re.compile(r"(Est\.)")


def add_runs(p, line, size, bold=False, italic=False, color="body"):
    """Adds `line` to paragraph p; every "Est." is italic (spec: estimates in italics),
    the rest keeps `italic`."""
    for part in EST_RE.split(line):
        if not part:
            continue
        r = p.add_run()
        r.text = part
        f = r.font
        f.name, f.size, f.bold = FONT, Pt(size), bold
        f.italic = True if part == "Est." else italic
        f.color.rgb = C[color]


def rect(slide, x, y, w, h, fill=None, line=None, dash=False, line_w=0.75):
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.shadow.inherit = False
    if fill:
        sh.fill.solid()
        sh.fill.fore_color.rgb = C[fill]
    else:
        sh.fill.background()
    if line:
        sh.line.color.rgb, sh.line.width = C[line], Pt(line_w)
        if dash:
            sh.line.dash_style = 4
    else:
        sh.line.fill.background()
    return sh


def hline(slide, x, y, w, color="black", width=1.0, dash=False):
    ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x), Inches(y), Inches(x + w), Inches(y))
    ln.line.color.rgb, ln.line.width = C[color], Pt(width)
    if dash:
        ln.line.dash_style = 4
    return ln


def vline(slide, x, y, h, color="light_teal", width=4.0, dash=False):
    ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x), Inches(y), Inches(x), Inches(y + h))
    ln.line.color.rgb, ln.line.width = C[color], Pt(width)
    if dash:
        ln.line.dash_style = 4
    return ln


# ---------------------------------------------------------------- the six slide parts
def content_slide(prs, spec, number):
    """spec: tracker, title, so_what [lines], sources, notes, optional background."""
    s = blank_slide(prs, spec.get("background", "slide_bg"))
    text(s, LEFT, TRACKER_Y, RIGHT_EDGE - LEFT, 0.23, spec["tracker"].upper(), 12, bold=True, color="teal")
    text(s, LEFT, TITLE_Y, RIGHT_EDGE - LEFT, 0.67, spec["title"], 20, bold=True, color="navy")
    if spec.get("so_what"):
        so_what(s, spec["so_what"])
    text(s, LEFT, SOURCES_Y, 10.87, 0.44, spec["sources"], 12, color="muted")
    text(s, 11.83, 6.94, 0.61, 0.23, str(number), 12, bold=True, color="muted", align=PP_ALIGN.RIGHT)
    s.notes_slide.notes_text_frame.text = spec["notes"]
    return s


def so_what(slide, lines):
    rect(slide, SOWHAT_X, BODY_TOP, SOWHAT_W, BODY_BOTTOM - BODY_TOP, fill="navy")
    vline(slide, SOWHAT_X + 0.03, BODY_TOP, BODY_BOTTOM - BODY_TOP)
    text(slide, SOWHAT_X + 0.28, 2.06, 2.49, 0.26, "So what", 14, bold=True, color="light_teal")
    text(slide, SOWHAT_X + 0.28, 2.41, 2.49, 3.7, "\n".join(lines), 14, color="near_white", para_space=10)


def chart_title(slide, x, y, w, line1, line2):
    """Black two-line chart title block with a rule underneath (design rule 5)."""
    text(slide, x, y, w, 0.26, line1, 14, bold=True, color="black")
    text(slide, x, y + 0.25, w, 0.26, line2, 14, color="black")
    hline(slide, x, y + 0.53, w - 0.05, "black", 1.25)
    return y + 0.66


def footnote(slide, y, s, w=None):
    """Est. and method notes: italic, muted, 12pt (the minimum)."""
    text(slide, LEFT, y, w or (BODY_RIGHT - LEFT + 0.2), 0.66, s, 12, italic=True, color="muted")


def legend(slide, x, y, items):
    """items: [(label, fill or None, italic, dashed)]; a None fill is a plain note."""
    for label, fill, italic, dashed in items:
        if fill:
            rect(slide, x, y + 0.02, 0.16, 0.16, fill=fill, line="blue2" if dashed else None, dash=dashed)
            x += 0.22
        w = 0.1 * len(label) + 0.15
        text(slide, x, y, w, 0.23, label, 12, italic=italic, color="body" if fill else "muted")
        x += w + 0.08


# ---------------------------------------------------------------- native charts
PLOT = {"x": 0.0, "y": 0.10, "w": 1.0, "h": 0.76}  # fixed plot area inside a chart frame


def set_plot_layout(chart, x, y, w, h):
    plot = chart._chartSpace.find(qn("c:chart")).find(qn("c:plotArea"))
    old = plot.find(qn("c:layout"))
    if old is not None:
        plot.remove(old)
    lay = etree.Element(qn("c:layout"))
    ml = etree.SubElement(lay, qn("c:manualLayout"))
    for tag, val in (("c:layoutTarget", "inner"), ("c:xMode", "edge"), ("c:yMode", "edge"),
                     ("c:x", x), ("c:y", y), ("c:w", w), ("c:h", h)):
        etree.SubElement(ml, qn(tag)).set("val", str(val))
    plot.insert(0, lay)


def _series_to_hidden_line(chart, ser_index):
    """Moves a bar series into a line chart on the same axes, with no line or markers:
    it carries the total labels above stacked bars."""
    plot = chart._chartSpace.find(qn("c:chart")).find(qn("c:plotArea"))
    bar = plot.find(qn("c:barChart"))
    ser = bar.findall(qn("c:ser"))[ser_index]
    bar.remove(ser)
    line = etree.Element(qn("c:lineChart"))
    etree.SubElement(line, qn("c:grouping")).set("val", "standard")
    etree.SubElement(line, qn("c:varyColors")).set("val", "0")
    line.append(ser)
    sppr = ser.find(qn("c:spPr"))
    if sppr is None:
        sppr = etree.Element(qn("c:spPr"))
        ser.find(qn("c:tx")).addnext(sppr)
    for old in sppr.findall(qn("a:ln")):
        sppr.remove(old)
    etree.SubElement(etree.SubElement(sppr, qn("a:ln")), qn("a:noFill"))
    marker = etree.Element(qn("c:marker"))
    etree.SubElement(marker, qn("c:symbol")).set("val", "none")
    sppr.addnext(marker)
    etree.SubElement(line, qn("c:marker")).set("val", "1")
    for ax in bar.findall(qn("c:axId")):
        line.append(copy.deepcopy(ax))
    bar.addnext(line)


def _total_as_formula(graphic_frame, n_rows):
    """In the chart's embedded workbook, makes Total = Actual + Est. (column D = B + C),
    so Edit Data keeps the labels right when Michael changes a number."""
    try:
        import openpyxl
    except ImportError:
        return
    part = graphic_frame.chart.part.chart_workbook.xlsx_part
    wb = openpyxl.load_workbook(io.BytesIO(part.blob))
    ws = wb.active
    for r in range(2, n_rows + 2):
        ws.cell(r, 4).value = f"=IF(AND(B{r}=\"\",C{r}=\"\"),\"\",N(B{r})+N(C{r}))"
    buf = io.BytesIO()
    wb.save(buf)
    part._blob = buf.getvalue()


def column_chart(slide, x, y, w, h, bars, number_format="#,##0", vmax=None):
    """Native stacked column chart. bars: [{label, value, kind: actual|estimate|split,
    actual (for split)}]. History teal, estimates Blue 4, a split bar = actual part +
    estimated remainder with a dashed outline (design rule 4), totals above the bars
    (italic Blue 2 for estimates). Edit Data shows Actual, Est. and Total (a formula).
    Returns (graphic frame, bar centres in inches, bar width) for shapes on top."""
    cats = [b["label"] for b in bars]
    actual = [b.get("actual", b["value"]) if b["kind"] in ("actual", "split") else None for b in bars]
    est = [(b["value"] - b["actual"]) if b["kind"] == "split" else
           (b["value"] if b["kind"] == "estimate" else None) for b in bars]
    total = [b["value"] for b in bars]
    cd = CategoryChartData(number_format=number_format)
    cd.categories = cats
    cd.add_series("Actual", actual)
    cd.add_series("Est.", est)
    cd.add_series("Total", total)
    gf = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_STACKED, Inches(x), Inches(y), Inches(w), Inches(h), cd)
    ch = gf.chart
    ch.has_legend, ch.has_title = False, False
    ch.font.name, ch.font.size = FONT, Pt(12)
    bp = ch.plots[0]
    bp.gap_width, bp.overlap = 50, 100
    act_s, est_s, _ = bp.series
    for s, col in ((act_s, "teal"), (est_s, "blue4")):
        s.format.fill.solid()
        s.format.fill.fore_color.rgb = C[col]
    for i, b in enumerate(bars):
        if b["kind"] == "split":  # a point's own format replaces the series fill: set both
            pf = est_s.points[i].format
            pf.fill.solid()
            pf.fill.fore_color.rgb = C["blue4"]
            # A sliver (e.g. one estimated month on a year bar) drawn with a dashed outline reads
            # as a struck-through label: below SPLIT_OUTLINE_MIN of the bar it keeps only its fill.
            if b["value"] and (b["value"] - b["actual"]) / b["value"] >= SPLIT_OUTLINE_MIN:
                pf.line.color.rgb, pf.line.width, pf.line.dash_style = C["blue2"], Pt(1), 4
            else:
                pf.line.fill.background()
    va = ch.value_axis
    va.minimum_scale, va.maximum_scale = 0, vmax or max(total)
    va.visible, va.has_major_gridlines = False, False
    ca = ch.category_axis
    ca.tick_labels.font.name, ca.tick_labels.font.size = FONT, Pt(12)
    ca.tick_labels.font.color.rgb = C["muted"]
    ca.format.line.fill.background()
    ca.major_tick_mark = XL_TICK_MARK.NONE
    _series_to_hidden_line(ch, 2)
    tot = ch.plots[1].series[0]
    for i, b in enumerate(bars):
        dl = tot.points[i].data_label
        dl.position, dl.show_value = XL_LABEL_POSITION.ABOVE, True
        is_est = b["kind"] in ("estimate", "split")
        dl.font.name, dl.font.size, dl.font.bold, dl.font.italic = FONT, Pt(12), True, is_est
        dl.font.color.rgb = C["blue2" if is_est else "navy"]
    set_plot_layout(ch, PLOT["x"], PLOT["y"], PLOT["w"], PLOT["h"])
    _total_as_formula(gf, len(bars))
    step = w * PLOT["w"] / len(cats)
    centres = [x + w * PLOT["x"] + step * (i + 0.5) for i in range(len(cats))]
    return gf, centres, step / 1.5


def cagr_arrows(slide, y, centres, bar_w, cagr):
    """CAGR lines and labels above the periods (shapes on top of a native chart).
    cagr: [{from, to, text, kind: actual|estimate}]."""
    for c in cagr:
        x1, x2 = centres[c["from"]] - bar_w / 2, centres[c["to"]] + bar_w / 2
        est = c.get("kind") == "estimate"
        hline(slide, x1, y, x2 - x1, "blue2" if est else "teal", 2.0, dash=est)
        text(slide, x1, y + 0.06, x2 - x1, 0.24, c["text"], 13, bold=True, italic=est,
             color="blue2" if est else "teal", align=PP_ALIGN.CENTER)


def rating_matrix(slide, x, y, rows, cols, cells, col_w=0.89, row_h=0.355, name_w=2.12,
                  labels=("Strong", "Weak", "Not offered")):
    """Competitor matrix (design rule 10): coloured cells only, legend above, bold names.
    cells: one string per row, S = strong, W = weak, N = not offered."""
    text(slide, x, y + 0.05, 0.89, 0.23, "Legend:", 12, color="muted")
    lx = x + 0.92
    keys = [(labels[0], "navy", "near_white"), (labels[1], "blue4", "navy"), (labels[2], "white", "navy")]
    for label, fill, colr in [k_ for k_ in keys if k_[0]]:  # a None label drops that legend cell (presence-only)
        rect(slide, lx, y, 1.39, 0.31, fill=fill, line="blue5" if fill == "white" else None)
        text(slide, lx, y, 1.39, 0.31, label, 12, color=colr, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        lx += 1.48
    gx, hy = x + name_w, y + 0.42
    for j, c in enumerate(cols):
        text(slide, gx + j * col_w - 0.02, hy, col_w, 0.43, c, 12, bold=True, color="navy",
             align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    fills = {"S": ("navy", None), "W": ("blue4", None), "N": ("white", "blue5")}
    ry = hy + 0.5
    for i, r in enumerate(rows):
        yy = ry + i * row_h
        text(slide, x, yy + 0.04, name_w, 0.23, r, 12, bold=True, color="navy")
        for j, v in enumerate(cells[i]):
            fill, line = fills[v]
            rect(slide, gx + j * col_w, yy, col_w - 0.04, row_h - 0.04, fill=fill, line=line)
    return ry + len(rows) * row_h


# ---------------------------------------------------------------- more slide parts
ORDERED_BLUES = ["navy", "blue1", "blue2", "blue3", "blue4", "blue5"]  # largest first
SPLIT_OUTLINE_MIN = 0.05  # a split bar's estimated part gets its dashed outline only from 5% of the bar


def bullets(slide, x, y, w, h, items, size=14, color="body", heading=None, space=6):
    """Bullets ("•", no full stop at the end); optional bold heading line."""
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    for m in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
        setattr(tf, m, 0)
    first = True
    if heading:
        p = tf.paragraphs[0]
        add_runs(p, heading, size, bold=True, color="navy")  # "Est." in a heading is italic too
        first = False
    for it in items:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.space_before = Pt(space)
        add_runs(p, "\u2022 " + it, size, color=color)
    return tb


def text_columns(slide, columns, top=BODY_TOP, bottom=BODY_BOTTOM):
    """2 or 3 columns of bulleted text, each with a bold heading, left of the So what box."""
    n = len(columns)
    gap = 0.3
    w = (BODY_RIGHT - LEFT - gap * (n - 1)) / n
    for i, col in enumerate(columns):
        x = LEFT + i * (w + gap)
        if i:
            vline(slide, x - gap / 2, top, bottom - top - 0.2, color="blue5", width=1.0)
        bullets(slide, x, top, w, bottom - top, col["bullets"], 14, heading=col["heading"])


def _chart_text(chart, size=12, color="muted"):
    chart.font.name, chart.font.size = FONT, Pt(size)
    chart.font.color.rgb = C[color]


def bar_chart(slide, x, y, w, h, categories, series, number_format="0.0", highlight=None, by_size=False):
    """Native horizontal bar chart (Edit Data works). series: [{name, values, colour}].
    Bars named "Other" are grey; `highlight` (a category) is navy in a one-series chart.
    by_size (share charts, one series): darker = larger, navy for the largest named bar,
    stepping down through Blue 1 to Blue 5; "Other" stays grey."""
    cd = CategoryChartData(number_format=number_format)
    cd.categories = categories
    for s_ in series:
        cd.add_series(s_["name"], s_["values"])
    gf = slide.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, Inches(x), Inches(y), Inches(w), Inches(h), cd)
    ch = gf.chart
    _chart_text(ch)
    ch.has_title = False
    ch.has_legend = len(series) > 1
    if ch.has_legend:
        from pptx.enum.chart import XL_LEGEND_POSITION
        ch.legend.position, ch.legend.include_in_layout = XL_LEGEND_POSITION.TOP, False
        ch.legend.font.name, ch.legend.font.size = FONT, Pt(12)
    plot = ch.plots[0]
    plot.gap_width = 60
    plot.has_data_labels = True
    dl = plot.data_labels
    dl.number_format, dl.number_format_is_linked = number_format, False
    dl.position = XL_LABEL_POSITION.OUTSIDE_END
    dl.font.name, dl.font.size, dl.font.bold = FONT, Pt(12), True
    dl.font.color.rgb = C["navy"]
    for i, s_ in enumerate(plot.series):
        s_.format.fill.solid()
        default = "blue3" if len(series) == 1 else ORDERED_BLUES[min(i, 5)]  # one series: highlight in navy
        s_.format.fill.fore_color.rgb = C[series[i].get("colour", default)]
        ranks = {}
        if by_size and len(series) == 1:
            named = [(v, j) for j, (cat, v) in enumerate(zip(categories, series[0]["values"]))
                     if not str(cat).lower().startswith("other")]
            ranks = {j: ORDERED_BLUES[min(r, 5)] for r, (v, j) in enumerate(sorted(named, key=lambda x: -x[0]))}
        for j, cat in enumerate(categories):
            col = "grey" if str(cat).lower().startswith("other") else (
                ranks.get(j) or ("navy" if highlight == cat and len(series) == 1 else None))
            if col:
                pt = s_.points[j].format
                pt.fill.solid()
                pt.fill.fore_color.rgb = C[col]
    va = ch.value_axis
    va.visible, va.has_major_gridlines = False, False
    ca = ch.category_axis
    ca.tick_labels.font.name, ca.tick_labels.font.size = FONT, Pt(12)
    ca.tick_labels.font.color.rgb = C["body"]
    ca.format.line.fill.background()
    ca.major_tick_mark = XL_TICK_MARK.NONE
    ca.reverse_order = True  # first category at the top
    return gf


def doughnut(slide, x, y, size, slices, centre_value, centre_label, number_format="0%", min_label_share=0.035):
    """Native doughnut: darker blue = larger share, "Other" grey (design rule 8); each
    slice labelled with its share; total in the centre. slices: [{label, value}].
    Slices below min_label_share of the total get no label (they would overlap); show
    their shares in the table next to the chart."""
    order = sorted(range(len(slices)), key=lambda i: -slices[i]["value"])
    cd = CategoryChartData(number_format="#,##0")
    cd.categories = [s_["label"] for s_ in slices]
    cd.add_series("Value", [s_["value"] for s_ in slices])
    gf = slide.shapes.add_chart(XL_CHART_TYPE.DOUGHNUT, Inches(x), Inches(y), Inches(size), Inches(size), cd)
    ch = gf.chart
    _chart_text(ch)
    ch.has_title, ch.has_legend = False, False
    plot = ch.plots[0]
    plot.has_data_labels = True
    dl = plot.data_labels
    dl.show_value, dl.show_percentage, dl.show_category_name = False, True, False
    dl.number_format, dl.number_format_is_linked = number_format, False
    dl.font.name, dl.font.size, dl.font.bold = FONT, Pt(12), True
    dl.font.color.rgb = C["white"]
    rank = 0
    for i in order:
        pt = plot.series[0].points[i]
        pt.format.fill.solid()
        if slices[i]["label"].lower() == "other":
            col = "grey"
        else:
            col = ORDERED_BLUES[min(rank, 5)]
            rank += 1
        pt.format.fill.fore_color.rgb = C[col]
        pt.format.line.color.rgb = C["slide_bg"]
        if col in ("blue4", "blue5"):
            pt.data_label.font.color.rgb = C["navy"]
            pt.data_label.font.bold = True
            pt.data_label.font.size = Pt(12)
            pt.data_label.font.name = FONT
    total = sum(s_["value"] for s_ in slices) or 1
    for i, s_ in enumerate(slices):
        if s_["value"] / total < min_label_share:
            dlbl = plot.series[0].points[i].data_label._get_or_add_dLbl()
            for child in list(dlbl):
                if child.tag != qn("c:idx"):
                    dlbl.remove(child)
            # every show flag off (a per-point <c:delete> hides all labels in some renderers)
            for flag in ("showLegendKey", "showVal", "showCatName", "showSerName", "showPercent", "showBubbleSize"):
                etree.SubElement(dlbl, qn(f"c:{flag}")).set("val", "0")
    # A point-level label creates a series-level <c:dLbls> whose own flags (percent off)
    # override the plot-level ones: give it the plot-level settings, and make the other
    # point labels (navy text on light slices) show the percentage, not the value.
    ser_dlbls = plot.series[0]._element.find(qn("c:dLbls"))
    if ser_dlbls is not None:
        for child in list(ser_dlbls):
            if child.tag != qn("c:dLbl"):
                ser_dlbls.remove(child)
        for child in plot._element.find(qn("c:dLbls")):
            ser_dlbls.append(copy.deepcopy(child))
        for dlbl in ser_dlbls.findall(qn("c:dLbl")):
            pct = dlbl.find(qn("c:showPercent"))
            if pct is not None and dlbl.find(qn("c:showVal")) is not None and \
                    dlbl.find(qn("c:txPr")) is not None:  # a styled label, not a hidden one
                dlbl.find(qn("c:showVal")).set("val", "0")
                pct.set("val", "1")
                if dlbl.find(qn("c:numFmt")) is None:
                    nf = etree.Element(qn("c:numFmt"))
                    nf.set("formatCode", number_format)
                    nf.set("sourceLinked", "0")
                    dlbl.find(qn("c:idx")).addnext(nf)
    hole = plot._element.find(qn("c:holeSize"))
    if hole is None:
        hole = etree.SubElement(plot._element, qn("c:holeSize"))
    hole.set("val", "58")
    text(slide, x + size * 0.25, y + size * 0.40, size * 0.5, 0.4, centre_value, 20, bold=True, color="navy",
         align=PP_ALIGN.CENTER)
    text(slide, x + size * 0.2, y + size * 0.40 + 0.38, size * 0.6, 0.3, centre_label, 12, color="muted",
         align=PP_ALIGN.CENTER)
    return gf


def table(slide, x, y, w, header, rows, col_widths=None, row_h=0.36, size=12, bold_first_col=True):
    """Native table: Blue 5 header row, Blue 5 borders, body text 12pt, names in the first
    column bold (design rule 11)."""
    n_rows, n_cols = len(rows) + 1, len(header)
    gf = slide.shapes.add_table(n_rows, n_cols, Inches(x), Inches(y), Inches(w), Inches(row_h * n_rows))
    tbl = gf.table
    tblpr = tbl._tbl.find(qn("a:tblPr"))
    for attr in ("firstRow", "bandRow"):
        tblpr.set(attr, "0")
    style = tblpr.find(qn("a:tableStyleId"))
    if style is not None:
        tblpr.remove(style)
    widths = col_widths or [w / n_cols] * n_cols
    for j, cw in enumerate(widths):
        tbl.columns[j].width = Inches(cw)
    for i in range(n_rows):
        tbl.rows[i].height = Inches(row_h)
        for j in range(n_cols):
            cell = tbl.cell(i, j)
            val = header[j] if i == 0 else rows[i - 1][j]
            cell.text = ""
            tf = cell.text_frame
            tf.word_wrap = True
            cell.margin_left = cell.margin_right = Inches(0.06)
            cell.margin_top = cell.margin_bottom = Inches(0.03)
            r = tf.paragraphs[0].add_run()
            r.text = str(val)
            r.font.name, r.font.size = FONT, Pt(size)
            r.font.bold = i == 0 or (bold_first_col and j == 0)
            r.font.color.rgb = C["navy" if i == 0 or j == 0 else "body"]
            cell.fill.solid()
            cell.fill.fore_color.rgb = C["blue5" if i == 0 else "white"]
            tcpr = cell._tc.get_or_add_tcPr()
            # borders must come before the cell fill in tcPr, or PowerPoint ignores them
            for pos, side in enumerate(("a:lnL", "a:lnR", "a:lnT", "a:lnB")):
                ln = etree.Element(qn(side))
                ln.set("w", "9525")
                fill = etree.SubElement(ln, qn("a:solidFill"))
                etree.SubElement(fill, qn("a:srgbClr")).set("val", PALETTE["blue5"])
                tcpr.insert(pos, ln)
    return gf


def cards(slide, items, top=BODY_TOP, bottom=BODY_BOTTOM, cols=3):
    """KPI or trend cards: title (same number of lines in a row, design rule 12), big
    number (28pt navy), one line of text, optional rating at the bottom (design rule 13)."""
    rows_n = (len(items) + cols - 1) // cols
    gap = 0.2
    w = (BODY_RIGHT - LEFT - gap * (cols - 1)) / cols
    h = (bottom - top - gap * (rows_n - 1)) / rows_n
    for r in range(rows_n):
        row = items[r * cols:(r + 1) * cols]
        title_lines = max(it["title"].count("\n") + 1 for it in row)
        for c, it in enumerate(row):
            x, y = LEFT + c * (w + gap), top + r * (h + gap)
            rect(slide, x, y, w, h, fill="white", line="blue5")
            t = it["title"] + "\n" * (title_lines - it["title"].count("\n") - 1)
            text(slide, x + 0.15, y + 0.12, w - 0.3, 0.3 * title_lines, t, 14, bold=True, color="navy")
            yy = y + 0.15 + 0.3 * title_lines
            if it.get("big"):
                text(slide, x + 0.15, yy, w - 0.3, 0.5, it["big"], 28, bold=True, color="navy",
                     italic="Est." in it["big"])
                yy += 0.55
            if it.get("text"):
                text(slide, x + 0.15, yy, w - 0.3, h - (yy - y) - 0.45, it["text"], 12, color="body")
            if it.get("rating"):
                hi = it["rating"].lower().endswith("high")
                rect(slide, x + 0.15, y + h - 0.4, 1.6, 0.28, fill="teal" if hi else "blue5")
                text(slide, x + 0.15, y + h - 0.4, 1.6, 0.28, it["rating"], 12, bold=True,
                     color="white" if hi else "navy", align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)


LIGHT_FILLS = {"blue3", "blue4", "blue5", "light_teal"}


def value_chain(slide, steps, top=BODY_TOP, bottom=5.70):
    """Value chain (spec; design rule 9): left-to-right chevrons, a different colour for
    every step (darker = more profitable where margins are disclosed). Under each chevron:
    the disclosed margin (big, or "not disclosed"), what it measures, and the players.
    steps: [{name, colour, margin, margin_label, players}]. Ends above the footnote row."""
    n = len(steps)
    gap = 0.05
    w = (BODY_RIGHT - LEFT - gap * (n - 1)) / n
    ch_h = 0.62
    notch = 0.25 * ch_h  # chevron point depth (adjustment 0.25)
    box_top = top + ch_h + 0.1
    for i, st in enumerate(steps):
        x = LEFT + i * (w + gap)
        kind = MSO_SHAPE.PENTAGON if i == 0 else MSO_SHAPE.CHEVRON
        sh = slide.shapes.add_shape(kind, Inches(x), Inches(top), Inches(w + 0.12), Inches(ch_h))
        sh.adjustments[0] = 0.25
        sh.shadow.inherit = False
        sh.fill.solid()
        sh.fill.fore_color.rgb = C[st["colour"]]
        sh.line.fill.background()
        dark_text = st["colour"] in LIGHT_FILLS
        tx = x + (0.06 if i == 0 else notch + 0.04)
        tw = (w + 0.12) - notch - (tx - x) - 0.04
        text(slide, tx, top, tw, ch_h, st["name"], 12, bold=True, color="navy" if dark_text else "white",
             align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        rect(slide, x, box_top, w, bottom - box_top, fill="white", line="blue5")
        big = st.get("margin") or "not disclosed"
        text(slide, x + 0.08, box_top + 0.08, w - 0.16, 0.38, big, 20 if st.get("margin") else 12,
             bold=True, color="navy", italic="Est." in big)
        text(slide, x + 0.08, box_top + 0.5, w - 0.16, 1.1, st.get("margin_label", ""), 12, color="muted")
        hline(slide, x + 0.08, box_top + 1.64, w - 0.16, "blue5", 0.75)
        text(slide, x + 0.08, box_top + 1.72, w - 0.16, bottom - box_top - 1.76, st.get("players", ""), 12,
             color="body")


def risk_matrix(slide, risks, types, top=BODY_TOP, bottom=BODY_BOTTOM):
    """Risks (spec): likelihood x impact matrix with numbered risks coloured by type
    (4 to 5 types, blue and teal palette), legend of types above, and the numbered list
    with a one-line explanation (incl. exposed players) to the right.
    risks: [{n, likelihood: L|M|H, impact: L|M|H, type, text}]; types: [(name, colour)]."""
    colours = dict(types)
    # legend of types
    lx = LEFT
    for name, col in types:
        oval = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(lx), Inches(top + 0.03), Inches(0.2), Inches(0.2))
        oval.fill.solid(); oval.fill.fore_color.rgb = C[col]; oval.line.fill.background(); oval.shadow.inherit = False
        tw_ = 0.1 * len(name) + 0.2
        text(slide, lx + 0.26, top, tw_, 0.26, name, 12, color="body", wrap=False)
        lx += 0.26 + tw_ + 0.25
    # grid
    gx, gy, cell = LEFT + 0.95, top + 0.55, 0.9
    levels = ["L", "M", "H"]
    names = {"L": "Low", "M": "Medium", "H": "High"}
    for i, imp in enumerate(reversed(levels)):          # impact on the vertical axis, high at the top
        for j, lik in enumerate(levels):                  # likelihood on the horizontal axis
            fill = "blue5" if (i == 0 and j == 2) else "white"
            rect(slide, gx + j * cell, gy + i * cell, cell, cell, fill=fill, line="blue5")
            here = [r for r in risks if r["likelihood"] == lik and r["impact"] == imp]
            for k, r in enumerate(here):
                cx = gx + j * cell + 0.12 + (k % 2) * 0.34
                cy = gy + i * cell + 0.1 + (k // 2) * 0.36
                ov = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(cx), Inches(cy), Inches(0.3), Inches(0.3))
                ov.fill.solid(); ov.fill.fore_color.rgb = C[colours[r["type"]]]; ov.line.fill.background()
                ov.shadow.inherit = False
                tf = ov.text_frame
                for m in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
                    setattr(tf, m, 0)
                tf.vertical_anchor = MSO_ANCHOR.MIDDLE
                p = tf.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
                add_runs(p, str(r["n"]), 12, bold=True,
                         color="navy" if colours[r["type"]] in LIGHT_FILLS else "white")
        text(slide, gx - 0.75, gy + i * cell + cell / 2 - 0.12, 0.7, 0.26, names[imp], 12, color="muted",
             align=PP_ALIGN.RIGHT, wrap=False)
    for j, lik in enumerate(levels):
        text(slide, gx + j * cell, gy + 3 * cell + 0.04, cell, 0.26, names[lik], 12, color="muted", align=PP_ALIGN.CENTER)
    text(slide, gx, gy + 3 * cell + 0.3, 3 * cell, 0.26, "Likelihood", 12, bold=True, color="body", align=PP_ALIGN.CENTER)
    imp_lbl = text(slide, gx - 1.4, gy + 1.5 * cell - 0.13, 0.9, 0.26, "Impact", 12, bold=True, color="body",
                   align=PP_ALIGN.CENTER)
    imp_lbl.rotation = 270
    # numbered list
    tx = gx + 3 * cell + 0.3
    tw = BODY_RIGHT - tx
    lines = [f"{r['n']}. {r['text']}" for r in sorted(risks, key=lambda r: r["n"])]
    text(slide, tx, top + 0.55, tw, bottom - top - 0.6, "\n".join(lines), 12, color="body", para_space=4)


def cover(prs, title_text, date_text):
    """Cover (spec): white background, title and date on the left under a short teal bar;
    pale-blue panel on the right with a rising bar chart and a teal trend line. No other text."""
    s = blank_slide(prs, "cover_bg")
    rect(s, W * 0.55, 0, W * 0.45, H, fill="cover_panel")
    vline(s, W * 0.55, 0, H, color="light_teal", width=4.0)
    hline(s, 0.9, 2.1, 0.85, color="teal", width=5.0)
    # The date sits under the title's last line: estimate the wrapped line count
    # (Aptos bold, about 0.56 em a character) instead of a fixed position, so a
    # three-line title no longer runs into the date; shrink if over three lines.
    def _lines(t, size, width=6.2):
        per = max(1, int(width / (size * 0.56 / 72)))
        n, cur = 1, 0
        for w in t.split():
            add = len(w) if cur == 0 else cur + 1 + len(w)
            if add > per and cur:
                n, cur = n + 1, len(w)
            else:
                cur = add
        return n
    size = 52
    while _lines(title_text, size) > 3 and size > 36:
        size -= 4
    th = _lines(title_text, size) * size * 1.2 / 72
    text(s, 0.9, 2.45, 6.2, th, title_text, size, bold=True, color="navy")
    text(s, 0.9, 2.45 + th + 0.25, 6.2, 0.5, date_text, 22, bold=True, color="teal")
    base_y, x0, bw, gap = 6.25, W * 0.55 + 0.8, 0.42, 0.25
    heights = [2.2, 2.3, 2.6, 3.0, 3.1, 3.5, 3.9]
    cols = ["blue5", "blue5", "blue4", "blue4", "blue3", "blue2", "blue1"]
    pts = []
    for i, (hh, col) in enumerate(zip(heights, cols)):
        bx = x0 + i * (bw + gap)
        rect(s, bx, base_y - hh, bw, hh, fill=col)
        pts.append((bx + bw / 2, base_y - hh - 0.35))
    hline(s, x0 - 0.15, base_y, 7 * (bw + gap), color="blue3", width=1.5)
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        ln = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
        ln.line.color.rgb, ln.line.width = C["teal"], Pt(2.25)
    s.notes_slide.notes_text_frame.text = "Cover: title and date only (spec)."
    return s


def exec_summary(prs, spec, number):
    """Executive summary: one row per chapter (name, its so what, page link), then the
    bottom line in a navy box. spec: title, rows [{chapter, text, page}], bottom_line,
    sources (with the data cut-off), notes."""
    s = content_slide(prs, {**spec, "tracker": "Executive summary", "so_what": None}, number)
    y = BODY_TOP + 0.05
    for row in spec["rows"]:
        text(s, LEFT, y, 2.0, 0.3, row["chapter"], 14, bold=True, color="navy")
        text(s, LEFT + 2.1, y, 8.9, 0.3, row["text"], 14, color="body")
        text(s, RIGHT_EDGE - 0.8, y, 0.8, 0.3, f"p. {row['page']} \u2192", 12, color="muted", align=PP_ALIGN.RIGHT)
        hline(s, LEFT, y + 0.42, RIGHT_EDGE - LEFT, color="blue5", width=0.75)
        y += 0.52
    box_y = max(y + 0.15, 5.3)
    rect(s, LEFT, box_y, RIGHT_EDGE - LEFT, 0.85, fill="navy")
    text(s, LEFT + 0.25, box_y + 0.27, 1.6, 0.3, "Bottom line", 14, bold=True, color="light_teal")
    text(s, LEFT + 2.1, box_y + 0.12, RIGHT_EDGE - LEFT - 2.3, 0.65, spec["bottom_line"], 14, color="near_white",
         anchor=MSO_ANCHOR.MIDDLE)
    return s


def appendix_slide(prs, spec, number):
    """Appendix: light grey background, a table (sources with reliability, estimation
    methods, gaps); no So what box. spec: tracker, title, header, rows, col_widths, notes."""
    s = blank_slide(prs, "appendix_bg")
    text(s, LEFT, TRACKER_Y, RIGHT_EDGE - LEFT, 0.23, spec["tracker"].upper(), 12, bold=True, color="teal")
    text(s, LEFT, TITLE_Y, RIGHT_EDGE - LEFT, 0.67, spec["title"], 20, bold=True, color="navy")
    table(s, LEFT, BODY_TOP, RIGHT_EDGE - LEFT, spec["header"], spec["rows"], spec.get("col_widths"), row_h=0.34)
    if spec.get("footnote"):
        text(s, LEFT, SOURCES_Y, 10.87, 0.44, spec["footnote"], 12, color="muted")
    text(s, 11.83, 6.94, 0.61, 0.23, str(number), 12, bold=True, color="muted", align=PP_ALIGN.RIGHT)
    s.notes_slide.notes_text_frame.text = spec.get("notes", "Appendix")
    return s


# ---------------------------------------------------------------- in-place edits (updates)
def replace_text(shape, new_text):
    """Replaces a shape's text, keeping the first run's format (font, size, colour,
    bold, italic) for all of it. Lines in new_text become paragraphs."""
    tf = shape.text_frame
    first_p = tf.paragraphs[0]
    first_r = first_p.runs[0] if first_p.runs else None
    rpr = copy.deepcopy(first_r._r.find(qn("a:rPr"))) if first_r is not None else None
    ppr = first_p._p.find(qn("a:pPr"))
    ppr = copy.deepcopy(ppr) if ppr is not None else None
    txbody = tf._txBody
    for p in txbody.findall(qn("a:p")):
        txbody.remove(p)
    for line in new_text.split("\n"):
        p = etree.SubElement(txbody, qn("a:p"))
        if ppr is not None:
            p.append(copy.deepcopy(ppr))
        r = etree.SubElement(p, qn("a:r"))
        if rpr is not None:
            r.append(copy.deepcopy(rpr))
        t = etree.SubElement(r, qn("a:t"))
        t.text = line


def replace_in_runs(shape, old, new):
    """Replaces text inside runs (keeps each run's format); old must sit in one run.
    Returns how many replacements were made."""
    n = 0
    for p in shape.text_frame.paragraphs:
        for r in p.runs:
            if old in r.text:
                r.text = r.text.replace(old, new)
                n += 1
    return n


def set_theme_font(prs, font):
    """Theme major and minor Latin fonts (used where a run names no font)."""
    for master in prs.slide_masters:
        part = master.part.part_related_by(
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme")
        root = etree.fromstring(part.blob)
        for tag in ("a:majorFont", "a:minorFont"):
            for el in root.iter(qn(tag)):
                lat = el.find(qn("a:latin"))
                if lat is not None:
                    lat.set("typeface", font)
        part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def set_font_everywhere(prs, font=FONT):
    """Switches every Latin font in the deck to `font`: runs and paragraph defaults on
    slides, layouts and masters, tables, notes, charts and the theme. Returns the count
    of font settings changed."""
    n = 0

    def fix(root):
        # named fonts are switched; theme references (+mn-lt, +mj-lt) and runs with no
        # font inherit from the theme, which is set below
        nonlocal n
        for el in root.iter(qn("a:latin")):
            if el.get("typeface") != font and not el.get("typeface", "").startswith("+"):
                el.set("typeface", font)
                n += 1

    for slide in prs.slides:
        fix(slide._element)
        if slide.has_notes_slide:
            fix(slide.notes_slide._element)
        for sh in slide.shapes:
            if sh.has_chart:
                fix(sh.chart._chartSpace)
    for layout in prs.slide_layouts:
        fix(layout._element)
    for master in prs.slide_masters:
        fix(master._element)
    set_theme_font(prs, font)
    return n


def recolour(prs, mapping):
    """Replaces colours (hex, e.g. {"14263D": "0B2545"}) everywhere on the slides and in
    their charts. Returns {old colour: number of replacements}."""
    mapping = {k.upper(): v.upper() for k, v in mapping.items()}
    counts = {k: 0 for k in mapping}

    def fix(root):
        for el in root.iter(qn("a:srgbClr")):
            v = el.get("val", "").upper()
            if v in mapping:
                el.set("val", mapping[v])
                counts[v] += 1

    for slide in prs.slides:
        fix(slide._element)
        for sh in slide.shapes:
            if sh.has_chart:
                fix(sh.chart._chartSpace)
    return counts


def italicise_part(slide, part, within=None):
    """Makes `part` italic inside the one run that contains it (and `within`, if given,
    to pick the run), splitting the run in up to three runs with the same format."""
    hits = [(p, r) for sh in slide.shapes if sh.has_text_frame
            for p in sh.text_frame.paragraphs for r in p.runs
            if part in r.text and (within is None or within in r.text)]
    if len(hits) != 1:
        raise ValueError(f"'{part}' found in {len(hits)} runs (must be exactly one)")
    _, run = hits[0]
    before, _, after = run.text.partition(part)
    r_el = run._r
    pieces = [(before, False), (part, True), (after, False)]
    new = []
    for txt, ital in pieces:
        if not txt:
            continue
        el = copy.deepcopy(r_el)
        el.find(qn("a:t")).text = txt
        rpr = el.find(qn("a:rPr"))
        if rpr is None:
            rpr = etree.SubElement(el, qn("a:rPr"))
            el.remove(rpr)
            el.insert(0, rpr)
        rpr.set("i", "1" if ital else rpr.get("i", "0"))
        new.append(el)
    for el in new:
        r_el.addprevious(el)
    r_el.getparent().remove(r_el)
    return 1


def shapes_with_text(slide, needle):
    """Shapes on a slide whose text contains `needle`."""
    return [sh for sh in slide.shapes if sh.has_text_frame and needle in sh.text_frame.text]


def normalise_spaces(s):
    return re.sub(r"\s+", " ", s).strip()
