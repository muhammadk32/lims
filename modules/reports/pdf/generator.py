"""Entry point — assembles the PDF from header, patient box, results, footer."""
import io
import os

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.pagesizes import A4
from reportlab.platypus import (
    BaseDocTemplate, PageTemplate, Frame, NextPageTemplate, Spacer,
    HRFlowable, Flowable, KeepTogether, PageBreak,
)

from .header import _header_table, draw_continuation_header
from .patient_box import _patient_info_table
from .results_table import _results_table
from .footer import _draw_page_bottom, _footer_flowables, BOTTOM_PANEL_HEIGHT
from .branding import _get_lab, _hex


def _report_page_setup():
    """Shared page geometry + branding toggles for report PDFs.

    Returns (_ps, _lab_s, _hdr_on, PAGE, LM, RM, TM, BOT).
    """
    from reportlab.lib.pagesizes import LETTER, LEGAL
    from core.models import LabSettings
    _ps = LabSettings.get()
    _lab_s = _ps
    _hdr_on = bool(getattr(_ps, 'header_enabled', True)) if _ps else True

    def _flt(attr, default):
        v = getattr(_ps, attr, None) if _ps else None
        try:
            return float(v) if v is not None else default
        except (TypeError, ValueError):
            return default

    page_name = (getattr(_ps, 'report_page_size', 'A4') or 'A4') if _ps else 'A4'
    PAGE = {'A4': A4, 'Letter': LETTER, 'Legal': LEGAL,
            'A5': (A4[0] / 2, A4[1] / 2)}.get(page_name, A4)
    if (getattr(_ps, 'report_orientation', 'portrait') or 'portrait').lower() == 'landscape':
        PAGE = (PAGE[1], PAGE[0])

    LM = _flt('report_margin_left', 0.8)   * 72   # inches -> points
    RM = _flt('report_margin_right', 0.8)  * 72
    TM = _flt('report_margin_top', 0.6)    * 72
    BM = 0  # footer handles its own bottom spacing (y=5.9pt is the lowest element)
    BOT = BM + BOTTOM_PANEL_HEIGHT
    return _ps, _lab_s, _hdr_on, PAGE, LM, RM, TM, BOT


def _signature_dept_ids(items):
    """Department ids for signature filtering (name-match)."""
    try:
        from modules.tests.models import TestCategory, LabDepartment
        _dept_by_name = {d.name.lower(): d.id for d in LabDepartment.query.all()}
        _dept_ids = set()
        for _it in items:
            _test = getattr(_it, 'test', None)
            if not _test:
                continue
            _cat_id = getattr(_test, 'category_id', None)
            if not _cat_id:
                continue
            _cat = TestCategory.query.get(_cat_id)
            if not _cat:
                continue
            _did = _dept_by_name.get((_cat.name or '').lower())
            if _did:
                _dept_ids.add(_did)
        return _dept_ids
    except Exception:
        return set()


class _EdgeMarker(Flowable):
    """Zero-size flowable that records (idx, tag, page, y) when drawn.

    Used by the two-pass batch builder: 'top'/'bottom' markers wrap each
    report's header block so we learn which page it starts on, whether it
    sits at the frame top, and its exact height.
    """

    def __init__(self, idx, tag, rec):
        Flowable.__init__(self)
        self.width = 0
        self.height = 0
        self._idx = idx
        self._tag = tag
        self._rec = rec

    def wrap(self, avail_width, avail_height):
        return (0, 0)

    def draw(self):
        try:
            canvas = self.canv
            _x, y = canvas.absolutePosition(0, 0)
            self._rec.append((self._idx, self._tag,
                              canvas.getPageNumber(), y))
        except Exception:
            pass


def generate_report_pdf(order, item_id=None, extra_story=None, skip_footer=False) -> io.BytesIO:
    """Generate a professional PDF report for an order."""
    lab = _get_lab()
    buffer = io.BytesIO()

    # ---- Read page setup from LabSettings ----
    _ps, _lab_s, _hdr_on, PAGE, LM, RM, TM, BOT = _report_page_setup()

    TOP_PAGE1 = TM
    TOP_LATER = max(TM, 55 * mm)  # header+divider+patient box + gap
    content_w = PAGE[0] - LM - RM
    _story_w = content_w - 12  # 6pt frame padding on each side

    # Measure the continuation header (letterhead + patient box) so the
    # later-page frame starts below it — otherwise the results table paints
    # over the patient box on pages 2+.
    try:
        _hdr_h = _header_table(_story_w).wrap(_story_w, PAGE[1])[1] if _hdr_on else 0
        _pbox_h = _patient_info_table(order, _story_w).wrap(_story_w, PAGE[1])[1]
        # cursor starts 4mm below page top; +1mm spacer + ~1.4mm divider + 1mm spacer + 3mm gap
        _hdr_extra = (_hdr_h + 2 * mm + 1.4 * mm + 1 * mm) if _hdr_on else 0
        TOP_LATER = max(TOP_LATER, 4 * mm + _hdr_extra + _pbox_h + 3 * mm)
    except Exception as e:
        print(f'[pdf.generator] continuation header measure failed: {e}')

    doc = BaseDocTemplate(
        buffer,
        pagesize=PAGE,
        leftMargin=LM,
        rightMargin=RM,
        topMargin=TOP_PAGE1,
        bottomMargin=BOT,
        title=f'Lab Report — {order.order_code}',
        author=lab['name'],
    )

    frame_first = Frame(LM, BOT, content_w, PAGE[1] - TOP_PAGE1 - BOT, id='first')
    frame_later = Frame(LM, BOT, content_w, PAGE[1] - TOP_LATER - BOT, id='later')

    primary = _hex(lab['primary_color'])

    story = []


    # Adjust top margin when header is off
    if not _hdr_on and _lab_s is not None:
        _top_mm = int(getattr(_lab_s, 'header_top_margin_mm', 15) or 15)
        doc.topMargin = _top_mm * mm

    if _hdr_on:
        story.append(_header_table(_story_w))
        story.append(Spacer(1, 1 * mm))
        if getattr(_lab_s, 'header_show_divider', True) if _lab_s else True:
            story.append(HRFlowable(width='100%', thickness=1.5, color=primary))
        story.append(Spacer(1, 1 * mm))

    story.append(KeepTogether([_patient_info_table(order, _story_w)]))
    story.append(NextPageTemplate('Later'))    # page 2+ uses 'Later' template
    story.append(Spacer(1, 0.8 * mm))

    # Build previous-results map for this patient (last 2 prior visits)
    previous_map = {}
    date_labels = []
    try:
        from modules.reports.queries import build_previous_map
        previous_map, date_labels = build_previous_map(order.patient_id, order.id, limit=2)
    except Exception as e:
        print(f'[pdf.generator] previous_map failed: {e}')

    # ---- Item filter: single test print (?item=<id>) ----
    if item_id is not None:
        target = [t for t in order.top_level_items if t.id == item_id]
        items_for_pdf = target or order.top_level_items
        pending = []
    else:
        # ---- PARTIAL REPORT: only verified top-level items are printed ----
        all_top    = order.top_level_items
        verified   = [t for t in all_top if t.is_verified]
        pending    = [t for t in all_top if not t.is_verified]
        items_for_pdf = verified if verified else all_top

    # ---- Department ids for signature filtering (name-match) ----
    _dept_ids = _signature_dept_ids(items_for_pdf)

    results_flow, _notes_flow, abnormal_count, critical_count = _results_table(
        order,
        previous_map=previous_map,
        date_labels=date_labels,
        items_override=items_for_pdf,
        content_width=_story_w,
    )
    
    # results_flow could be a single Table or a list of Tables+Spacers
    if isinstance(results_flow, list):
        for _block in results_flow:
            story.append(_block)
    else:
        story.append(results_flow)

    for _p in _notes_flow:
        story.append(_p)

    story.extend(_footer_flowables(abnormal_count))

    def _on_first(canvas, doc):
        _draw_page_bottom(canvas, doc, _dept_ids if _dept_ids else None)

    def _on_later(canvas, doc):
        draw_continuation_header(
            canvas, doc, order, show_header=_hdr_on,
            content_top_pt=PAGE[1] - TOP_LATER - 6)  # 6pt frame top padding
        _draw_page_bottom(canvas, doc, _dept_ids if _dept_ids else None)

    doc.addPageTemplates([
        PageTemplate(id='First', frames=[frame_first], onPage=_on_first),
        PageTemplate(id='Later', frames=[frame_later], onPage=_on_later),
    ])

    if extra_story:
        for s in extra_story:
            story.append(s)
    doc.build(story)
    buffer.seek(0)
    return buffer

def _build_report_buffer(order, items_override):
    """Build one PDF with all items stacked; header+patient box+footer repeat per page."""
    # We import the inner generator by refactoring: call generate_report_pdf with a
    # temporary shim on order.top_level_items.
    from .generator import generate_report_pdf  # self-import is fine

    # Monkey-patch order to expose only chosen items as top_level_items
    original = type(order).top_level_items
    try:
        type(order).top_level_items = property(lambda self: items_override)
        return generate_report_pdf(order, item_id=None)
    finally:
        type(order).top_level_items = original


# Report formats that must always occupy their own page(s) in batch
# printing — never share a page with another report.
_SPECIAL_PAGE_FORMATS = {
    'pcr', 'pcr_quant', 'molecular',
    'culture', 'culture_sensitivity',
    'histopath', 'histopathology', 'histo',
}


def _is_special_page_item(item):
    """True for PCR / culture / histopath items — they always print on
    their own page(s) in batch mode."""
    test = getattr(item, 'test', None)
    fmt = ((getattr(test, 'result_format', '') or '')).lower()
    if fmt in _SPECIAL_PAGE_FORMATS:
        return True
    # PCR tests are sometimes stored with a generic format —
    # a PcrTemplate row is the reliable marker.
    if test is not None:
        try:
            from modules.tests.models import PcrTemplate
            if PcrTemplate.query.filter_by(test_id=test.id).first():
                return True
        except Exception:
            pass
    return False


# ============================================================
# Continuous batch PDF — many reports packed onto shared pages
# ============================================================
def generate_batch_pdf(order_items) -> io.BytesIO:
    """One continuous PDF containing many report blocks.

    order_items: list of (order, items) — each entry becomes one report
    block (letterhead + patient box + results) that flows onto shared
    pages, so a report that ends mid-page leaves room for the next one.

    Two phases are used:
      1. Measure passes rebuild the story with zero-size edge markers until
         the set of reports landing at a page top stabilises. PCR /
         culture / histopath blocks are split out first so they always
         occupy their own page(s).
      2. Final build: blocks at a page top get a token spacer (the
         letterhead + patient box is painted on the canvas instead), and
         every page's onPage draws the owning report's continuation
         header + the shared footer.
    """
    lab = _get_lab()
    _ps, _lab_s, _hdr_on, PAGE, LM, RM, TM, BOT = _report_page_setup()
    content_w = PAGE[0] - LM - RM
    _story_w = content_w - 12  # 6pt frame padding on each side

    # Split mixed blocks: PCR / culture / histopath items always get their
    # own page, so they become standalone single-item blocks even when the
    # caller grouped several tests of one patient together.
    expanded = []
    for order, items in order_items:
        special = [it for it in items if _is_special_page_item(it)]
        normal = [it for it in items if not _is_special_page_item(it)]
        if special and normal:
            expanded.append((order, normal))
            expanded.extend((order, [it]) for it in special)
        else:
            expanded.append((order, items))
    order_items = expanded

    # The top strip must fit the canvas-drawn letterhead + patient box.
    try:
        _hdr_h = _header_table(_story_w).wrap(_story_w, PAGE[1])[1] if _hdr_on else 0
        _pbox_h = max(
            (_patient_info_table(o, _story_w).wrap(_story_w, PAGE[1])[1]
             for o, _its in order_items),
            default=0,
        )
        _hdr_extra = (_hdr_h + 2 * mm + 1.4 * mm) if _hdr_on else 0
        TOP = max(TM, 4 * mm + _hdr_extra + _pbox_h + 2 * mm)
    except Exception as e:
        print(f'[pdf.batch] top measure failed: {e}')
        TOP = max(TM, 55 * mm)

    # Frame content top (frame has default 6pt padding on every side).
    _probe_frame = Frame(LM, BOT, content_w, PAGE[1] - TOP - BOT, id='probe')
    content_top_y = PAGE[1] - TOP - getattr(_probe_frame, '_topPadding', 6)
    primary = _hex(lab['primary_color'])

    all_items = [it for _o, its in order_items for it in its]
    dept_ids = _signature_dept_ids(all_items)

    def _report_block(order, items, idx, is_placeholder, markers):
        out = []

        # ---- header block: letterhead + divider + patient box ----
        hdr = []
        if _hdr_on:
            hdr.append(_header_table(_story_w))
            hdr.append(Spacer(1, 1 * mm))
            if getattr(_lab_s, 'header_show_divider', True) if _lab_s else True:
                hdr.append(HRFlowable(width='100%', thickness=1.5, color=primary))
            hdr.append(Spacer(1, 1 * mm))
        hdr.append(_patient_info_table(order, _story_w))

        if is_placeholder:
            # Header is painted on the canvas in the top strip — the story
            # only needs a token spacer so results start right below it.
            inner = []
            if markers is not None:
                inner.append(_EdgeMarker(idx, 'top', markers))
            inner.append(Spacer(1, 1 * mm))
            out.append(KeepTogether(inner))
        else:
            inner = []
            if markers is not None:
                inner.append(_EdgeMarker(idx, 'top', markers))
            inner.extend(hdr)
            out.append(KeepTogether(inner))
        out.append(Spacer(1, 0.8 * mm))

        # ---- previous-results map (last 2 prior visits) ----
        previous_map, date_labels = {}, []
        try:
            from modules.reports.queries import build_previous_map
            previous_map, date_labels = build_previous_map(
                order.patient_id, order.id, limit=2)
        except Exception as e:
            print(f'[pdf.batch] previous_map failed: {e}')

        results_flow, notes_flow, _ab, _cr = _results_table(
            order,
            previous_map=previous_map,
            date_labels=date_labels,
            items_override=items,
            content_width=_story_w,
        )
        if isinstance(results_flow, list):
            out.extend(results_flow)
        else:
            out.append(results_flow)
        out.extend(notes_flow)
        return out

    def _is_fixed_page_block(items):
        return any(_is_special_page_item(it) for it in items)

    def _build_story(placeholders, markers):
        story = []
        prev_fixed = False
        for idx, (order, items) in enumerate(order_items):
            fixed = _is_fixed_page_block(items)
            if idx:
                if fixed or prev_fixed:
                    # PCR / culture / histopath reports always start on a
                    # fresh page, and the next report starts fresh too.
                    story.append(PageBreak())
                else:
                    # short visual break between reports
                    story.append(Spacer(1, 2 * mm))
                    story.append(HRFlowable(
                        width='100%', thickness=0.6,
                        color=colors.HexColor('#adb5bd'),
                        spaceBefore=0.5 * mm, spaceAfter=0.5 * mm))
            story.extend(_report_block(
                order, items, idx, idx in placeholders, markers))
            prev_fixed = fixed
        return story

    def _make_doc(buf):
        return BaseDocTemplate(
            buf,
            pagesize=PAGE,
            leftMargin=LM,
            rightMargin=RM,
            topMargin=TOP,
            bottomMargin=BOT,
            title='Lab Reports',
            author=lab['name'],
        )

    # ---- Measure passes: iterate until the at-top set stabilises ----
    # A report that starts at a page top gets its letterhead + patient box
    # painted on the canvas (tiny spacer in the story), which shrinks the
    # block and can push later reports onto page tops — so we rebuild until
    # the set of at-top reports stops changing.
    placeholders = set()
    starts, owner, n_pages = [], {}, 0
    for _attempt in range(8):
        markers = []
        buf = io.BytesIO()
        doc = _make_doc(buf)
        fr = Frame(LM, BOT, content_w, PAGE[1] - TOP - BOT, id='all')
        doc.addPageTemplates([PageTemplate(id='All', frames=[fr])])
        doc.build(_build_story(placeholders, markers))
        n_pages = doc.page

        info = {}
        for idx, tag, page, y in markers:
            info.setdefault(idx, {})[tag] = (page, y)

        new_set = set()
        starts = []
        for idx in range(len(order_items)):
            t = info.get(idx, {}).get('top')
            if not t:
                continue
            page, yt = t
            at_top = abs(yt - content_top_y) < 2.0
            starts.append({'idx': idx, 'page': page, 'seq': idx,
                           'at_top': at_top})
            if at_top:
                new_set.add(idx)
        if new_set == placeholders:
            break
        placeholders = new_set

    # Which report owns the top of each page?
    by_page = {}
    for s in starts:
        by_page.setdefault(s['page'], []).append(s)
    active = None
    for p in range(1, n_pages + 1):
        ss = by_page.get(p, [])
        at = next((s for s in ss if s['at_top']), None)
        owner[p] = at['idx'] if at else active
        if ss:
            active = ss[-1]['idx']

    if os.environ.get('LIMS_DEBUG_PDF'):
        print(f'[pdf.batch] pages={n_pages} attempts={_attempt + 1} '
              f'content_top_y={content_top_y:.1f} TOP={TOP / mm:.1f}mm')
        for s in starts:
            print(f"  report {s['idx']} ({order_items[s['idx']][0].order_code}) "
                  f"page={s['page']} at_top={s['at_top']} "
                  f"placeholder={s['idx'] in placeholders}")
        print('  owner:', owner)

    # ---- Pass 2: final build with canvas headers ----
    # Signature filtering must match the single-test report: each page's
    # footer shows the signatures for the departments of the report that
    # owns that page — not the union of every selected item (which can
    # overflow the 4-column signature grid and clip off the page).
    _dept_cache = {}

    def _dept_ids_for(idx):
        if idx not in _dept_cache:
            try:
                _dept_cache[idx] = _signature_dept_ids(order_items[idx][1])
            except Exception:
                _dept_cache[idx] = set()
        return _dept_cache[idx] or None

    def _on_page(canvas, doc):
        idx = owner.get(canvas.getPageNumber())
        if idx is not None:
            draw_continuation_header(
                canvas, doc, order_items[idx][0], show_header=_hdr_on,
                content_top_pt=content_top_y)
        # The measure pass used the identical story (markers are zero-size),
        # so its page count is the final one — lets the footer print
        # "Page X of Y" correctly.
        canvas._total_pages = n_pages
        _draw_page_bottom(
            canvas, doc,
            _dept_ids_for(idx) if idx is not None else (dept_ids or None))

    buffer = io.BytesIO()
    doc2 = _make_doc(buffer)
    frame2 = Frame(LM, BOT, content_w, PAGE[1] - TOP - BOT, id='all')
    doc2.addPageTemplates([PageTemplate(
        id='All',
        frames=[frame2],
        onPage=_on_page,
    )])
    doc2.build(_build_story(placeholders, None))
    buffer.seek(0)
    return buffer

