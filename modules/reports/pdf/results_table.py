"""Results table — grouped by panel, with abnormal highlighting."""
import re
from reportlab.lib import colors
from modules.tests.ranges import (
    resolve_range_for_order as _rrfo_raw,
    critical_for_order as _cfo,
    evaluate_for_order as _efo,
    pick_range_for_patient as _prfp,
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Table, TableStyle, HRFlowable, Spacer, KeepTogether

from .branding import _get_lab, _hex
from .culture_table import _culture_block as _culture_flowables
from .rt_helpers import (
    _sorted_children, _rrfo, _sanitize_para, _norm_pdf_color, _flag_result,
    _QUALITATIVE_TERMS, _NON_TABULAR_FORMATS, _qualitative_norm,
    _is_qualitative_value, _emptyish_report_value, _is_qualitative_panel,
    footnote_blocks_for, footnote_paragraphs, footnote_cell_flowable,
)
from .rt_histopath import _collect_histopath
from .rt_pcr import (
    _pcr_clean_html, _PcrBlockParser, _pcr_parse, _pcr_px,
    _pcr_block_style, _pcr_table_flowable, _pcr_flowables, _pcr_section,
)


def _results_table(order, previous_map=None, date_labels=None, items_override=None, content_width=None):
    """Results table with panel grouping + previous results columns.

    previous_map: {test_name_lower: [(date, value), ...]}
    date_labels:  [datetime, datetime]  -- for column headers
    Returns (Table, notes_flowables, abnormal_count, critical_count).
    """
    previous_map = previous_map or {}
    date_labels = date_labels or []
    n_prev = len(date_labels)

    # PCR full-page takeover: single PCR item
    if items_override and len(items_override) == 1:
        _only = items_override[0]
        _fmt = (_only.test.result_format or '').lower()
        if _fmt in ('pcr', 'molecular', 'pcr_quant'):
            return _pcr_section(_only, order, content_width)

    lab = _get_lab()
    primary = _hex(lab['primary_color'])

    styles = getSampleStyleSheet()
    header_style = ParagraphStyle(
        'Hdr', parent=styles['Normal'], fontSize=9.5,
        textColor=colors.white, fontName='Helvetica-Bold',
    )
    cell_style = ParagraphStyle('Cell', parent=styles['Normal'], fontSize=9.5)
    cell_bold = ParagraphStyle(
        'CellBold', parent=styles['Normal'], fontSize=9.5, fontName='Helvetica-Bold',
    )
    cell_prev = ParagraphStyle(
        'CellPrev', parent=styles['Normal'], fontSize=9.5, alignment=1,
        textColor=colors.HexColor('#6c757d'),
    )
    cell_ctr = ParagraphStyle(
        'CellCtr', parent=styles['Normal'], fontSize=9.5, alignment=1,
    )
    cell_ctr_bold = ParagraphStyle(
        'CellCtrB', parent=styles['Normal'], fontSize=9.5,
        alignment=1, fontName='Helvetica-Bold',
    )

    def _range_cell(range_text, test=None):
        txt = _sanitize_para(range_text or '-') or '-'
        if txt in ('-', '') and test is not None and \
                (getattr(test, 'interpretation_note', None) or '').strip():
            txt = 'See Below'
        return Paragraph(txt, cell_ctr)

    def _result_cell(result_value, result_notes=None):
        from xml.sax.saxutils import escape as _esc
        txt = _esc(str(result_value).strip()) if result_value else '-'
        notes = str(result_notes).strip() if result_notes else ''
        if notes:
            txt += '<br/><font size="8" color="#6c757d"><i>%s</i></font>' % _esc(notes)
        return Paragraph(txt, cell_ctr_bold)

    def _remarks_row(text, ncols):
        from xml.sax.saxutils import escape as _esc
        return [Paragraph('<b>Remarks:</b> ' + _esc(str(text).strip()),
                          panel_sub_style)] + \
               [Paragraph('', cell_style)] * (ncols - 1)

    panel_header_style = ParagraphStyle(
        'PanelHdr', parent=styles['Normal'], fontSize=10,
        fontName='Helvetica-Bold', textColor=colors.HexColor('#1e40af'),
    )
    notes_style = ParagraphStyle(
        'RangeNotes', parent=styles['Normal'], fontSize=8.5,
        textColor=colors.HexColor('#495057'), leftIndent=10, spaceBefore=2,
    )
    panel_sub_style = ParagraphStyle(
        'PanelSub', parent=styles['Normal'], fontSize=9.5,
        textColor=colors.HexColor('#212529'), leftIndent=10,
    )
    panel_test_style = ParagraphStyle(
        'PanelTest', parent=styles['Normal'], fontSize=9.5,
        fontName='Helvetica-Bold',
        textColor=colors.HexColor('#212529'), leftIndent=10,
    )
    section_header_style = ParagraphStyle(
        'SectionHdr', parent=styles['Normal'], fontSize=11,
        fontName='Helvetica-Bold', textColor=colors.black,
    )
    col_header_style = ParagraphStyle(
        'ColHdr', parent=styles['Normal'], fontSize=9.5,
        fontName='Helvetica-Bold', textColor=colors.black, alignment=1,
    )
    col_header_style_left = ParagraphStyle(
        'ColHdrL', parent=styles['Normal'], fontSize=9.5,
        fontName='Helvetica-Bold', textColor=colors.black, alignment=0,
    )
    dept_head_style = ParagraphStyle(
        'DeptHead', parent=styles['Normal'], fontSize=12,
        fontName='Helvetica-Bold', textColor=colors.black, alignment=1,
    )
    footnote_style = ParagraphStyle(
        'Footnote', parent=styles['Normal'], fontSize=8.5,
        textColor=colors.HexColor('#495057'), leftIndent=12,
        spaceBefore=1, leading=11,
    )

    def _nl_to_br(text):
        from xml.sax.saxutils import escape as _esc
        lines = str(text or '').replace('\r\n', '\n').replace('\r', '\n').split('\n')
        out = []
        for line in lines:
            esc = _esc(line)
            esc = re.sub(r'^( +)', lambda m: '&nbsp;' * len(m.group(1)), esc)
            esc = esc.replace('\t', '&nbsp;&nbsp;&nbsp;&nbsp;')
            out.append(esc)
        return '<br/>'.join(out)

    _fn_inner_w = (content_width or 170 * mm) - 14

    def _footnote_cells(test, ncols):
        fl = footnote_cell_flowable(
            footnote_blocks_for(test), footnote_style, _fn_inner_w)
        if fl is None:
            return None
        return [fl] + [Paragraph('', cell_style)] * (ncols - 1)

    def _footnote_flowables(test):
        paras = footnote_paragraphs(
            footnote_blocks_for(test), footnote_style)
        if not paras:
            return []
        return [Spacer(1, 2 * mm)] + paras

    def _department_note_flowables(cat):
        note = (getattr(cat, 'report_note', '') or '').strip()
        if not note or not getattr(cat, 'report_note_apply_all', False):
            return []
        return [Spacer(1, 2 * mm), Paragraph(_nl_to_br(note), footnote_style)]

    def _param_footnote_cells(test, ncols):
        """Full-width sub-row beneath a panel parameter carrying its
        Interpretation / Methodology / Remarks notes."""
        fl = footnote_cell_flowable(
            footnote_blocks_for(test, 'Remarks'), footnote_style, _fn_inner_w)
        if fl is None:
            return None
        return [fl] + [Paragraph('', cell_style)] * (ncols - 1)

    # Header row (used only if no categories exist)
    def fmt_date(d):
        from .base import _fmt_dt as _tz_fmt
        try:
            return _tz_fmt(d, '%d-%b-%y')
        except Exception:
            return '-'

    def _res_colhdr(date_str):
        # Two-line header: RESULT on top, date underneath in smaller type.
        return f'RESULT<br/><font size="7">{date_str}</font>'

    _cur_date_lbl = fmt_date(order.created_at) if order.created_at else '-'


    header_cells = [
        Paragraph('Test', header_style),
        Paragraph(fmt_date(order.created_at) if order.created_at else 'Result', header_style),
        Paragraph('Unit', header_style),
        Paragraph('Normal Range', header_style),
    ]
    for d in date_labels:
        header_cells.append(Paragraph(fmt_date(d), header_style))

    _last_test_id = None
    _sep_rows = []
    data = []
    _data_rep = []  # parallel to data: 1 = row belongs to a block WITH a REPEAT column
    notes_flowables = []
    notes_row_indices = []
    abnormal_rows = []
    critical_rows = []
    row_idx = 0
    _qual_rows = set()
    _qual_span_rows = set()
    _panel_rows = set()
    _banner_rows = set()
    _param_bg = {}        # row_idx -> alternating parameter-block background
    _param_border = set() # row_idx -> crisp bottom border (block's last row)
    _param_join = set()   # row_idx -> no divider above its footnote sub-row

    def prev_values_for(name, count=None):
        priors = previous_map.get((name or '').lower(), [])
        n = n_prev if count is None else count
        out = []
        for i in range(n):
            if i < len(priors):
                out.append(priors[i][1])
            else:
                out.append(None)
        return out

    def _prev_info_for(it):
        """(n_cols, [date_per_col]) for THIS item only.

        A historical RESULT column is only rendered when at least one
        parameter row in this panel/test actually has a prior result —
        panels with no history show just the current RESULT column.
        """
        if getattr(it, 'has_children', False):
            names = [c.test.name for c in _sorted_children(it)
                     if getattr(c, 'test', None)]
        else:
            names = [it.test.name if getattr(it, 'test', None) else '']
        n = 0
        dates = []
        for nm in names:
            priors = previous_map.get((nm or '').lower(), [])
            for i, (d, _v) in enumerate(priors[:n_prev]):
                if i + 1 > n:
                    n = i + 1
                while len(dates) <= i:
                    dates.append(None)
                if dates[i] is None:
                    dates[i] = d
        return n, dates[:n]

    def _collect_note(bucket, test, order_):
        # The normal range is already shown in the REFERENCE RANGE column —
        # do not repeat it as a note below the table.
        return

    def _collect_culture(bucket, item, order_):
        fmt = (item.test.result_format or '').lower()
        if fmt not in ('culture', 'culture_sensitivity'):
            return
        from modules.results.models import Result
        from core.models import CultureAntibiotic
        r = Result.query.filter_by(order_item_id=item.id).first()
        ab_rows = CultureAntibiotic.query.filter_by(order_item_id=item.id).all()

        # If antibiotic rows exist but Result parent is missing, render a synthetic Result
        # object so the culture table can still build (organism/specimen will be blank).
        if not r and ab_rows:
            class _SynthResult:
                # All culture fields the PDF block may reference
                culture_specimen = None
                culture_organism = None
                culture_direct_text = None
                culture_direct_note = None
                culture_zn_text = None
                culture_zn_note = None
                culture_gram_text = None
                culture_gram_note = None
                culture_comments_dd = None
                culture_comments_txt = None
                culture_bacteria_ids = None
                culture_no_sensitive = None
                culture_no_growth = None
                culture_mixed_growth = None
                culture_colony_count = None
                culture_incubation = None
                culture_notes = None
                entered_at = None
                result_value = None
                def __getattr__(self, name):
                    # Any other unknown attribute -> None instead of crashing
                    return None
            r = _SynthResult()

        if not r:
            # No result and no antibiotics — show the pending block.
            from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
            from reportlab.lib import colors
            from reportlab.lib.units import mm
            st = getSampleStyleSheet()
            hdr = ParagraphStyle('CultHdr', parent=st['Normal'],
                                 fontSize=11, fontName='Helvetica-Bold',
                                 textColor=colors.white)
            pending = ParagraphStyle('CultP', parent=st['Normal'], fontSize=10)
            _pw = content_width if content_width else (170 * mm)
            tbl = Table(
                [[Paragraph('CULTURE & SENSITIVITY', hdr)],
                 [Paragraph(f'<b>{item.test.name}</b> — results pending.', pending)]],
                colWidths=[_pw]
            )
            tbl.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1e40af')),
                ('BACKGROUND', (0, 1), (-1, 1), colors.white),
                ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#adb5bd')),
                ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cccccc')),
                ('LEFTPADDING', (0, 0), (-1, -1), 6),
                ('RIGHTPADDING', (0, 0), (-1, -1), 6),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ]))
            bucket.append(tbl)
            bucket.append(Spacer(1, 4 * mm))
            return
        try:
            for f in _culture_flowables(item, r, ab_rows, content_width, order):
                bucket.append(f)
        except Exception as e:
            print(f'[culture_table] failed: {e}')
            import traceback; traceback.print_exc()

    def _collect_pcr_details(bucket, item, order_):
        # Hard gate: this function must only run for PCR / molecular tests
        _fmt = (getattr(getattr(item, 'test', None), 'result_format', '') or '').lower()
        if _fmt not in ('pcr', 'pcr_quant', 'molecular'):
            return
        from modules.results.models import Result
        r = Result.query.filter_by(order_item_id=item.id).first()
        tpl = None
        try:
            from modules.tests.models import PcrTemplate
            tpl = PcrTemplate.query.filter_by(test_id=item.test_id).first()
        except Exception:
            tpl = None

        def _pick(a, b):
            return _sanitize_para(a if a else b)

        specimen    = (r.specimen if r and r.specimen else item.sample_type) or None
        result_type = ((r.result_type or r.value) if r else item.result_value) or None
        viral_load  = r.viral_load_type if r else None
        interpretation = _pick(r.interpretation_html if r else None,
                               tpl.interpretation_html if tpl else None)
        methodology = _pick(r.method_html if r else None,
                            tpl.methodology_html if tpl else None)
        suggestion  = _pick(r.suggestion_html if r else None,
                            tpl.suggestion_html if tpl else None)
        comments    = _pick(r.comments_html if r else None,
                            tpl.comments_html if tpl else None)

        if not any([specimen, result_type, viral_load, interpretation,
                    methodology, suggestion, comments]):
            return

        body_style = ParagraphStyle('PcrBody', parent=styles['Normal'],
                                    fontSize=8, leading=10)
        head_style = ParagraphStyle('PcrHead', parent=styles['Normal'],
                                    fontSize=9, fontName='Helvetica-Bold')

        # --- MOLECULAR REPORT heading + test name ---
        mol_hdr_style = ParagraphStyle('MolHdr', parent=styles['Normal'],
                                       fontSize=11, fontName='Helvetica-Bold',
                                       textColor=colors.black)
        test_name_style = ParagraphStyle('MolTestName', parent=styles['Normal'],
                                         fontSize=10, fontName='Helvetica-Bold',
                                         textColor=colors.black)

        bucket.append(Spacer(1, 3 * mm))
        # Underlined header box like other sections — section titles with
        # Collection/Reporting dates stacked on the right, matching the
        # routine panel banners and culture/histopath headers.
        from ._shared_style import resolve_section_titles as _rst
        _mol_titles = _rst(getattr(item, 'test', None), default_label='MOLECULAR REPORT')
        try:
            from .base import _fmt_dt_pretty as _fdt_m, _reporting_dt as _rdt_m
            _mc = _fdt_m(getattr(order_, 'sample_collected_at', None)
                         or getattr(order_, 'created_at', None)) or '-'
            _mr = _fdt_m(_rdt_m(order_, [item])) or '-'
            _mol_dt_para = Paragraph(
                f'<b>Collection Date:</b> {_mc}<br/><b>Reporting Date:</b> {_mr}',
                ParagraphStyle('MolDt', parent=styles['Normal'], alignment=2,
                               fontSize=7, leading=9,
                               textColor=colors.HexColor('#495057')))
        except Exception:
            _mol_dt_para = None
        _mol_w = content_width if content_width else (170 * mm)
        for _mi, _mt in enumerate(_mol_titles):
            if _mi == 0 and _mol_dt_para is not None:
                _mol_hdr_tbl = Table(
                    [[Paragraph(_mt, mol_hdr_style), _mol_dt_para]],
                    colWidths=[_mol_w * 0.72, _mol_w * 0.28])
            else:
                _mol_hdr_tbl = Table([[Paragraph(_mt, mol_hdr_style)]],
                                     colWidths=[_mol_w])
            _mol_hdr_tbl.setStyle(TableStyle([
                ('LINEABOVE', (0, 0), (-1, 0), 1.2, primary),
                ('LINEBELOW', (0, 0), (-1, 0), 1.2, primary),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                ('TOPPADDING', (0, 0), (-1, -1), 3),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ]))
            bucket.append(_mol_hdr_tbl)
            bucket.append(Spacer(1, 1 * mm))
        bucket.append(Paragraph(item.test.name, test_name_style))

        # SPECIMEN / RESULT / VIRAL LOAD
        if specimen:
            bucket.append(Paragraph(f'<b>SPECIMEN:</b> {specimen}', body_style))
        if result_type:
            bucket.append(Paragraph(f'<b>RESULT:</b> {result_type}', body_style))
        if viral_load:
            bucket.append(Paragraph(f'<b>VIRAL LOAD:</b> {viral_load}', body_style))

        for label, body in [('Interpretation', interpretation),
                            ('Methodologies', methodology),
                            ('Suggestions', suggestion),
                            ('Comments', comments)]:
            fl = _pcr_flowables(body, body_style)
            if fl:
                bucket.append(Spacer(1, 2 * mm))
                bucket.append(HRFlowable(width='100%', thickness=0.4,
                                         color=colors.HexColor('#adb5bd')))
                bucket.append(Paragraph(f'<u><b>{label}:</b></u>', head_style))
                bucket.extend(fl)

    _iter_items = items_override if items_override is not None else order.top_level_items

    # Repeat counts live on Result.no_of_repeat — prefetch for all items
    _repeat_map = {}
    _notes_map = {}
    try:
        from modules.results.models import Result as _Res
        _rids = []
        for _i in _iter_items:
            if getattr(_i, 'id', None):
                _rids.append(_i.id)
            for _c in (getattr(_i, 'children', None) or []):
                if getattr(_c, 'id', None):
                    _rids.append(_c.id)
        _rids = list(set(_rids))
        if _rids:
            _res_rows = _Res.query.filter(_Res.order_item_id.in_(_rids)).all()
            _repeat_map = {
                r.order_item_id: r.no_of_repeat
                for r in _res_rows
                if r.no_of_repeat
            }
            _notes_map = {
                r.order_item_id: r.notes
                for r in _res_rows
                if r.notes
            }
    except Exception:
        _repeat_map = {}
        _notes_map = {}

    def _item_has_rep(it):
        """True when this top-level item (or a panel child) has repeat > 0."""
        iid = getattr(it, 'id', None)
        if iid and _repeat_map.get(iid):
            return True
        return any(_repeat_map.get(getattr(c, 'id', None))
                   for c in (getattr(it, 'children', None) or []))

    def _banner_cell_for(it):
        """Light-blue banner cell: '> name' left, this item's own
        Collection/Reporting dates stacked right — identical for panels
        and single-parameter tests."""
        _avail_w = content_width if content_width else (170 * mm)
        from .base import _fmt_dt_pretty as _fdt, _reporting_dt as _rdt
        _coll = _fdt(getattr(order, 'sample_collected_at', None)
                     or getattr(order, 'created_at', None)) or '-'
        _rep = _fdt(_rdt(order, [it])) or '-'
        _dates = Paragraph(
            f'<b>Collection Date:</b> {_coll}<br/>'
            f'<b>Reporting Date:</b> {_rep}',
            ParagraphStyle('PanelBannerDates', parent=styles['Normal'],
                           alignment=2, fontSize=7, leading=9,
                           textColor=colors.HexColor('#495057')))
        _bt = Table(
            [[Paragraph('> ' + it.test.name, panel_header_style), _dates]],
            colWidths=[(_avail_w - 10) * 0.60, (_avail_w - 10) * 0.40])
        _bt.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 0),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ]))
        return _bt

    # ---- Group items by category in clinical/department order ----
    # Configured LabDepartment.code wins when the category name matches a
    # department; otherwise a clinical keyword rank, then name. Uncategorized
    # items always sort last.
    try:
        from modules.tests.models import LabDepartment as _LD
        _dept_code = {}
        for _d in _LD.query.all():
            _dept_code.setdefault(
                (_d.name or '').strip().lower(),
                _d.code if _d.code is not None else 9000)
    except Exception:
        _dept_code = {}

    _SEC_KEYWORDS = [
        ('hemato', 10), ('haemat', 10),
        ('bioch', 20),
        ('routine chem', 25), ('chem', 30),
        ('serolog', 40), ('immuno', 45),
        ('microb', 50),
        ('histo', 60),
        ('mol', 70), ('molec', 70),
    ]

    def _kw_rank(name):
        n = (name or '').lower()
        for kw, r in _SEC_KEYWORDS:
            if kw in n:
                return r
        return 90

    class _SectionMarker:
        __slots__ = ('name', 'test', 'has_children', 'children', 'result_value', 'report_name', 'report_name_mode', 'category')
        def __init__(self, name, report_name='', report_name_mode='C', category=None):
            self.name = name
            self.report_name = report_name
            self.report_name_mode = report_name_mode
            self.category = category
            self.test = None
            self.has_children = False
            self.children = []
            self.result_value = None

    def _cat_key(it):
        c = it.test.category_ref if getattr(it, 'test', None) else None
        if c is None:
            return (1, 0, '')
        dn = (c.name or '').strip().lower()
        code = _dept_code.get(dn)
        rank = code if code is not None else (500 + _kw_rank(dn))
        return (0, rank, dn)

    _sorted_items = sorted([i for i in _iter_items if getattr(i, 'test', None)],
                           key=_cat_key)

    _with_headers = []
    _last_cat = object()
    for _it in _sorted_items:
        _c = _it.test.category_ref if _it.test else None
        _cn = _c.name if _c else None
        if _cn != _last_cat:
            _last_cat = _cn
            if _cn:
                _with_headers.append(_SectionMarker(_cn, report_name=(getattr(_it.test, 'report_name', None) or ''), report_name_mode=(getattr(_it.test, 'report_name_mode', 'C') or 'C'), category=_c))
        _with_headers.append(_it)

    _section_header_rows = []
    _section_hdr_row_indices = []
    _heading_rows = set()   # 'heading'-format parameter rows (blue tint)
    _colhdr_rows = []
    _needs_colhdr = False  # default; will flip on for the first section
    _pending_sec_title = None   # title of the section awaiting its first printable item
    _last_sec_head = None       # title of the last section heading emitted

    _with_headers = list(_with_headers)

    _active_category = None
    _active_has_rows = False
    _last_qual = False
    _last_rep = 0
    _last_nprev = 0
    _dept_note_done = set()

    def _append_span_row(cells, rep, nprev, qual=False):
        nonlocal row_idx
        data.append(cells)
        _data_rep.append((rep, nprev))
        _qual_span_rows.add(row_idx)
        if qual:
            _qual_rows.add(row_idx)
        row_idx += 1

    def _flush_department_note():
        nonlocal _active_category, _active_has_rows
        cat = _active_category
        had_rows = _active_has_rows
        _active_category = None
        _active_has_rows = False
        if not cat:
            return
        cid = getattr(cat, 'id', id(cat))
        if cid in _dept_note_done:
            return
        _dept_note_done.add(cid)
        note = (getattr(cat, 'report_note', '') or '').strip()
        if not note or not getattr(cat, 'report_note_apply_all', False):
            return
        if not had_rows:
            notes_flowables.extend(_department_note_flowables(cat))
            return
        ncols = 2 if _last_qual else 4 + _last_nprev + _last_rep
        cells = [Paragraph(_nl_to_br(note), footnote_style)] + \
                [Paragraph('', cell_style)] * (ncols - 1)
        _append_span_row(cells, _last_rep, _last_nprev, _last_qual)

    for item in _with_headers:
        if isinstance(item, _SectionMarker):
            _flush_department_note()
            # Skip section if every item under it is PCR (they render standalone below)
            _idx = _with_headers.index(item)
            _upcoming = []
            for _x in _with_headers[_idx + 1:]:
                if isinstance(_x, _SectionMarker):
                    break
                _upcoming.append(_x)
            _has_printable = any(
                (i.test.result_format or '').lower() not in ('pcr', 'pcr_quant', 'molecular', 'culture', 'culture_sensitivity', 'histopath', 'histopathology', 'histo')
                for i in _upcoming if getattr(i, 'test', None)
            )
            if not _has_printable:
                _active_category = item.category
                _active_has_rows = False
                continue

            _active_category = item.category
            _active_has_rows = False

            # Section title row — skip MOLECULAR (handled inside PCR blocks)
            _is_molecular_section = (item.name or '').strip().upper() == 'MOLECULAR'
            if not _is_molecular_section:
                _mode = (item.report_name_mode or 'C').upper()
                _rn = (item.report_name or '').strip()
                _dept = (item.name or '').strip()
                _dept_title = (_dept.upper() + ' REPORT') if _dept else ''

                _sec_texts = []
                if _mode == 'A' and _rn:
                    _sec_texts = [_rn.upper()]
                elif _mode == 'B' and _dept_title:
                    _sec_texts = [_dept_title]
                elif _mode == 'C':
                    _sec_texts = ([_rn.upper()] if _rn else []) + ([_dept_title] if _dept_title else [])
                elif _mode != 'D' and _dept_title:
                    _sec_texts = [_dept_title]
                # The heading is emitted once, directly above this section's
                # first printable test — never dumped at the top of the report.
                _pending_sec_title = '<br/>'.join(_sec_texts) if _sec_texts else None

                # Do NOT print column headers here. Wait for the first item to print them
            # so that panels can print their own name above the columns.
            _needs_colhdr = True
            continue

        # Uncategorized items have no section marker; flush the previous
        # category's department note before they begin so it stays inside
        # that department's block.
        _it_cat_obj = getattr(getattr(item, 'test', None), 'category_ref', None)
        if _it_cat_obj is None and _active_category is not None:
            _flush_department_note()

        # Every top-level item (panel or standalone) prints its own gray
        # column-header row beneath its banner — batch reports contain
        # several items per section, each needing its own header.
        _needs_colhdr = True

        # Department heading: emitted once, directly above the first
        # printable test of each section. Uncategorized items get none.
        _item_cat = getattr(getattr(item, 'test', None), 'category_ref', None)
        _item_sec = _pending_sec_title if _item_cat is not None else None
        _need_sec_head = bool(_item_sec) and _item_sec != _last_sec_head

        if item.has_children:
            # Culture / PCR panels render via their dedicated block, not the numeric grid.
            _panel_fmt = (getattr(item.test, 'result_format', '') or '').lower()
            if _panel_fmt in ('culture', 'culture_sensitivity'):
                _collect_culture(notes_flowables, item, order)
                notes_flowables.extend(_footnote_flowables(item.test))
                _last_test_id = item.test.id
                continue
            if _panel_fmt in ('pcr', 'pcr_quant', 'molecular'):
                _collect_pcr_details(notes_flowables, item, order)
                notes_flowables.extend(_footnote_flowables(item.test))
                _last_test_id = item.test.id
                continue

            rep_panel = 1 if _item_has_rep(item) else 0
            nprev_p, dates_p = _prev_info_for(item)
            _panel_qual = _is_qualitative_panel(item, order)
            _last_qual = _panel_qual
            _last_rep = rep_panel
            _last_nprev = nprev_p
            _active_has_rows = True

            # Pre-compute graphical blocks for graph-enabled children —
            # reused by the column-header decision and the row loop.
            _graph_children = {}
            if not _panel_qual:
                try:
                    from modules.reports.graph import graph_params as _gf_params
                    from modules.reports.trends import trend_for as _g_trend
                    for _ch in _sorted_children(item):
                        if getattr(_ch.test, 'is_heading', False):
                            continue
                        _cfmt = (_ch.test.result_format or '').lower()
                        if _cfmt in ('pcr', 'pcr_quant', 'molecular'):
                            continue
                        if not getattr(_ch.test, 'show_result_graph', False):
                            continue
                        if getattr(_ch, 'result_value', None) in (None, ''):
                            continue
                        try:
                            _ctr = _g_trend(_ch.test, order,
                                            _ch.result_value, previous_map)
                            _cg = _gf_params(_ch.test, _ch.result_value,
                                             order, _ch, _ctr)
                        except Exception:
                            _cg = None
                        if _cg is not None:
                            _graph_children[_ch.id] = _cg
                except Exception:
                    _graph_children = {}
            _printable_children = [c for c in _sorted_children(item)
                                   if not getattr(c.test, 'is_heading', False)]
            _all_graph = bool(_printable_children) and all(
                c.id in _graph_children for c in _printable_children)

            # Insert a gap row before this panel begins (unless it's the very first item)
            if _last_test_id is not None and _last_test_id != item.test.id:
                _gap = [Paragraph('', cell_style)] * (4 + nprev_p + rep_panel)
                data.append(_gap)
                _data_rep.append((rep_panel, nprev_p))
                _sep_rows.append(row_idx)
                row_idx += 1
            _last_test_id = item.test.id

            # Department heading row — first row of this section's first chunk
            if _need_sec_head:
                _hn = 2 if _panel_qual else (4 + nprev_p + rep_panel)
                data.append([Paragraph(_item_sec, dept_head_style)] +
                            [Paragraph('', cell_style)] * (_hn - 1))
                _data_rep.append((rep_panel, nprev_p))
                _section_header_rows.append(row_idx)
                if _panel_qual:
                    _qual_rows.add(row_idx)
                row_idx += 1
                _last_sec_head = _item_sec

            # Banner: bold blue test name on the left, Collection/Reporting
            # dates stacked on the right — the single unified date placement
            # for every report (single-test and batch alike).
            _banner_cell = _banner_cell_for(item)
            if _panel_qual:
                panel_cells = [
                    _banner_cell,
                    Paragraph('', cell_style),
                ]
            else:
                panel_cells = [_banner_cell]
                panel_cells += [Paragraph('', cell_style)] * (3 + nprev_p + rep_panel)
            data.append(panel_cells)
            _data_rep.append((rep_panel, nprev_p))
            _panel_row = row_idx
            row_idx += 1
            _banner_rows.add(_panel_row)
            if _panel_qual:
                _qual_rows.add(_panel_row)
                _qual_span_rows.add(_panel_row)
            else:
                _panel_rows.add(_panel_row)
                # All-graph panel: no grey header follows the banner, so add
                # a small gap row for clean top spacing above the first
                # parameter card.
                if _all_graph:
                    _sp = [Paragraph('', cell_style)] * (4 + nprev_p + rep_panel)
                    data.append(_sp)
                    _data_rep.append((rep_panel, nprev_p))
                    row_idx += 1

            # Print column headers right below the panel name — skipped
            # entirely when every printable child renders as a graph block
            # (each parameter card carries its own name/chart/result).
            if '_needs_colhdr' in dir() and _needs_colhdr:
                if _panel_qual:
                    _colhdr = [
                        Paragraph('TEST', col_header_style_left),
                        Paragraph(_res_colhdr(_cur_date_lbl), col_header_style),
                    ]
                elif _all_graph:
                    _colhdr = None
                else:
                    _colhdr = [
                        Paragraph('TEST', col_header_style_left),
                        Paragraph('REFERENCE RANGE', col_header_style),
                        Paragraph('UNIT', col_header_style),
                        Paragraph(_res_colhdr(_cur_date_lbl), col_header_style),
                    ]
                    for _d in dates_p:
                        _colhdr.append(Paragraph(_res_colhdr(fmt_date(_d)), col_header_style))
                    if rep_panel:
                        _colhdr.append(Paragraph('REPEAT', col_header_style))
                if _colhdr is not None:
                    data.append(_colhdr)
                    _data_rep.append((rep_panel, nprev_p))
                    _colhdr_rows.append(row_idx)
                    if _panel_qual:
                        _qual_rows.add(row_idx)
                    row_idx += 1
                _needs_colhdr = False

            # Group children by section — keep original order, group headings
            _seen = set()
            _ordered_sections = []
            for _ch in _sorted_children(item):
                _sec = (getattr(_ch.test, 'panel_section', None) or '').strip()
                if _sec not in _seen:
                    _seen.add(_sec)
                    _ordered_sections.append(_sec)

            heading_hdr_style = ParagraphStyle(
                'PanelHeadingHdr', parent=styles['Normal'], fontSize=10,
                fontName='Helvetica-Bold', textColor=colors.HexColor('#0f172a'),
            )
            section_hdr_style = ParagraphStyle(
                'PanelSectionHdr', parent=styles['Normal'], fontSize=9.5,
                fontName='Helvetica-Bold', textColor=colors.HexColor('#212529'),
            )

            _param_pos = 0

            for _sec in _ordered_sections:
                # Emit section header row (spans all columns)
                if _sec:
                    if _panel_qual:
                        _sh = [Paragraph(_sec, section_hdr_style), Paragraph('', cell_style)]
                    else:
                        _sh = [Paragraph(_sec, section_hdr_style)]
                        _sh += [Paragraph('', cell_style)] * (3 + nprev_p + rep_panel)
                    data.append(_sh)
                    _data_rep.append((rep_panel, nprev_p))
                    _section_hdr_row_indices.append(row_idx)
                    if _panel_qual:
                        _qual_rows.add(row_idx)
                        _qual_span_rows.add(row_idx)
                    row_idx += 1

                for child in [c for c in _sorted_children(item)
                              if (getattr(c.test, 'panel_section', None) or '').strip() == _sec]:
                    # 'heading' format children are section markers — render
                    # as a bold spanning sub-header, never a data row.
                    if getattr(child.test, 'is_heading', False):
                        _hn = 2 if _panel_qual else (4 + nprev_p + rep_panel)
                        _sh = [Paragraph((child.test.name or '').upper(), heading_hdr_style)]
                        _sh += [Paragraph('', cell_style)] * (_hn - 1)
                        data.append(_sh)
                        _data_rep.append((rep_panel, nprev_p))
                        _section_hdr_row_indices.append(row_idx)
                        _heading_rows.add(row_idx)
                        if _panel_qual:
                            _qual_rows.add(row_idx)
                            _qual_span_rows.add(row_idx)
                        row_idx += 1
                        continue

                    flag, _crit = _efo(child.test, child.result_value, order, child)
                    if flag == 'abnormal':
                        abnormal_rows.append(row_idx)
                        if _crit:
                            critical_rows.append(row_idx)

                    child_is_pcr = (child.test.result_format or '').lower() in ('pcr', 'pcr_quant', 'molecular')
                    _param_pos += 1

                    # Graphical per-parameter block — replaces the normal
                    # child row (pre-computed in _graph_children above).
                    _cgp = _graph_children.get(child.id)
                    if _cgp is not None:
                        _hn = 4 + nprev_p + rep_panel
                        from modules.reports.pdf.result_graph import (
                            graph_block_flowable)
                        _gf = graph_block_flowable(
                            _cgp, order,
                            (content_width or (170 * mm)) - 14)
                        _append_span_row(
                            [_gf] + [Paragraph('', cell_style)] * (_hn - 1),
                            rep_panel, nprev_p, _panel_qual)
                        _cnotes = (_notes_map.get(child.id)
                                   or getattr(child, 'result_notes', None))
                        if _cnotes:
                            data.append(_remarks_row(_cnotes, _hn))
                            _data_rep.append((rep_panel, nprev_p))
                            _qual_span_rows.add(row_idx)
                            row_idx += 1
                        _fc = _param_footnote_cells(child.test, _hn)
                        if _fc:
                            _append_span_row(_fc, rep_panel, nprev_p, _panel_qual)
                        _collect_note(notes_flowables, child.test, order)
                        _child_fmt = (child.test.result_format or '').lower()
                        if _child_fmt in ('pcr', 'pcr_quant', 'molecular'):
                            _collect_pcr_details(notes_flowables, child, order)
                        if _child_fmt in ('culture', 'culture_sensitivity'):
                            _collect_culture(notes_flowables, child, order)
                        continue

                    _name_cell = Paragraph(child.test.name, panel_test_style)
                    if _panel_qual:
                        row = [
                            _name_cell,
                            Paragraph('', cell_ctr) if child_is_pcr else _result_cell(child.result_value, getattr(child, 'result_notes', None)),
                        ]
                    else:
                        row = [
                            _name_cell,
                            Paragraph('', cell_ctr) if child_is_pcr else _range_cell(_rrfo(child.test, order, child), child.test),
                            Paragraph('' if child_is_pcr else (child.test.unit or '-'), cell_ctr),
                            Paragraph('', cell_ctr) if child_is_pcr else _result_cell(child.result_value, getattr(child, 'result_notes', None)),
                        ]
                        for pv in prev_values_for(child.test.name, nprev_p):
                            row.append(Paragraph(pv or '-', cell_prev))
                        if rep_panel:
                            row.append(Paragraph(str(_repeat_map.get(child.id) or '-'), cell_ctr))
                    data.append(row)
                    _data_rep.append((rep_panel, nprev_p))
                    _name_row = row_idx
                    if _panel_qual:
                        _qual_rows.add(row_idx)
                    row_idx += 1
                    _block_rows = [_name_row]
                    _fc = _param_footnote_cells(
                        child.test,
                        2 if _panel_qual else 4 + nprev_p + rep_panel,
                    )
                    if _fc:
                        _block_rows.append(row_idx)
                        _append_span_row(_fc, rep_panel, nprev_p, _panel_qual)
                    if flag == 'abnormal':
                        _pbg = '#f5b7b1' if _crit else '#fee2e2'
                    else:
                        _pbg = '#e8edf3' if (_param_pos % 2 == 0) else '#ffffff'
                    for _br in _block_rows:
                        _param_bg[_br] = _pbg
                    if len(_block_rows) > 1:
                        _param_join.add(_name_row)
                    _param_border.add(_block_rows[-1])
                    _collect_note(notes_flowables, child.test, order)
                    _child_fmt = (child.test.result_format or '').lower() if child.test else ''
                    if _child_fmt in ('pcr', 'pcr_quant', 'molecular'):
                        _collect_pcr_details(notes_flowables, child, order)
                    if _child_fmt in ('culture', 'culture_sensitivity'):
                        _collect_culture(notes_flowables, child, order)

            # Overall test remarks row at the bottom of the panel section
            _onotes = _notes_map.get(item.id)
            if _onotes:
                if _panel_qual:
                    data.append(_remarks_row(_onotes, 2))
                    _data_rep.append((rep_panel, nprev_p))
                    _qual_rows.add(row_idx)
                    _qual_span_rows.add(row_idx)
                else:
                    data.append(_remarks_row(_onotes, 4 + nprev_p + rep_panel))
                    _data_rep.append((rep_panel, nprev_p))
                    _qual_span_rows.add(row_idx)
                row_idx += 1
            _fc = _footnote_cells(
                item.test,
                2 if _panel_qual else 4 + nprev_p + rep_panel,
            )
            if _fc:
                _append_span_row(_fc, rep_panel, nprev_p, _panel_qual)
        else:
            flag, _crit = _efo(item.test, item.result_value, order, item)

            is_pcr = (item.test.result_format or '').lower() in ('pcr', 'pcr_quant', 'molecular')
            is_culture = (item.test.result_format or '').lower() in ('culture', 'culture_sensitivity')
            is_histopath = (item.test.result_format or '').lower() in ('histopath', 'histopathology', 'histo')

            # Graphical result block (clinical-chemistry style) — replaces
            # the standard table row for tests with show_result_graph=ON.
            _gp = None
            if getattr(item.test, 'show_result_graph', False):
                try:
                    from modules.reports.graph import graph_params as _gparams
                    from modules.reports.trends import trend_for as _st_for
                    _str = _st_for(item.test, order, item.result_value,
                                   previous_map)
                    _gp = _gparams(item.test, item.result_value, order,
                                   item, _str)
                except Exception:
                    _gp = None
            if _gp is not None:
                rep_item = 1 if _item_has_rep(item) else 0
                nprev_i, dates_i = _prev_info_for(item)
                _last_qual = False
                _last_rep = rep_item
                _last_nprev = nprev_i
                _active_has_rows = True
                # Spacing row between different tests
                if _last_test_id is not None and _last_test_id != item.test.id:
                    _sep = [Paragraph('', cell_style)] * (4 + nprev_i + rep_item)
                    data.append(_sep)
                    _data_rep.append((rep_item, nprev_i))
                    _sep_rows.append(row_idx)
                    row_idx += 1
                _last_test_id = item.test.id
                # Department heading row — first row of this section's chunk
                if _need_sec_head:
                    _hn = 4 + nprev_i + rep_item
                    data.append([Paragraph(_item_sec, dept_head_style)] +
                                [Paragraph('', cell_style)] * (_hn - 1))
                    _data_rep.append((rep_item, nprev_i))
                    _section_header_rows.append(row_idx)
                    row_idx += 1
                    _last_sec_head = _item_sec
                from modules.reports.pdf.result_graph import graph_block_flowable
                _ncols = 4 + nprev_i + rep_item
                _gf = graph_block_flowable(_gp, order,
                                           (content_width or (170 * mm)) - 14)
                _append_span_row(
                    [_gf] + [Paragraph('', cell_style)] * (_ncols - 1),
                    rep_item, nprev_i)
                _onotes = _notes_map.get(item.id)
                if _onotes:
                    data.append(_remarks_row(_onotes, _ncols))
                    _data_rep.append((rep_item, nprev_i))
                    _qual_span_rows.add(row_idx)
                    row_idx += 1
                _fc = _footnote_cells(item.test, _ncols)
                if _fc:
                    _append_span_row(_fc, rep_item, nprev_i)
                _collect_note(notes_flowables, item.test, order)
                continue

            if is_culture:
                _collect_culture(notes_flowables, item, order)
                notes_flowables.extend(_footnote_flowables(item.test))
            elif is_pcr:
                _collect_pcr_details(notes_flowables, item, order)
                notes_flowables.extend(_footnote_flowables(item.test))
            elif is_histopath:
                _collect_histopath(notes_flowables, item, order, content_width)
                notes_flowables.extend(_footnote_flowables(item.test))
            else:
                rep_item = 1 if _item_has_rep(item) else 0
                nprev_i, dates_i = _prev_info_for(item)
                _last_qual = False
                _last_rep = rep_item
                _last_nprev = nprev_i
                _active_has_rows = True
                # Spacing row between different tests
                if _last_test_id is not None and _last_test_id != item.test.id:
                    _sep = [Paragraph('', cell_style)] * (4 + nprev_i + rep_item)
                    data.append(_sep)
                    _data_rep.append((rep_item, nprev_i))
                    _sep_rows.append(row_idx)
                    row_idx += 1
                _last_test_id = item.test.id

                # Force a block break for every new test
                if _last_test_id is not None and _last_test_id != item.test.id:
                    _sep = [Paragraph('', cell_style)] * (4 + nprev_i + rep_item)
                    data.append(_sep)
                    _data_rep.append((rep_item, nprev_i))
                    _sep_rows.append(row_idx)
                    row_idx += 1
                _last_test_id = item.test.id

                # Department heading row — first row of this section's chunk
                if _need_sec_head:
                    _hn = 4 + nprev_i + rep_item
                    data.append([Paragraph(_item_sec, dept_head_style)] +
                                [Paragraph('', cell_style)] * (_hn - 1))
                    _data_rep.append((rep_item, nprev_i))
                    _section_header_rows.append(row_idx)
                    row_idx += 1
                    _last_sec_head = _item_sec

                # Same light-blue banner as multi-parameter panels:
                # '> name' on the left, this item's Collection/Reporting
                # dates stacked on the right.
                _bn = [_banner_cell_for(item)]
                _bn += [Paragraph('', cell_style)] * (3 + nprev_i + rep_item)
                data.append(_bn)
                _data_rep.append((rep_item, nprev_i))
                _banner_rows.add(row_idx)
                _qual_span_rows.add(row_idx)
                row_idx += 1

                # Print column headers right before the first flat test row
                if '_needs_colhdr' in dir() and _needs_colhdr:
                    _colhdr = [
                        Paragraph('TEST', col_header_style_left),
                        Paragraph('REFERENCE RANGE', col_header_style),
                        Paragraph('UNIT', col_header_style),
                        Paragraph(_res_colhdr(_cur_date_lbl), col_header_style),
                    ]
                    for _d in dates_i:
                        _colhdr.append(Paragraph(_res_colhdr(fmt_date(_d)), col_header_style))
                    if rep_item:
                        _colhdr.append(Paragraph('REPEAT', col_header_style))
                    data.append(_colhdr)
                    _data_rep.append((rep_item, nprev_i))
                    _colhdr_rows.append(row_idx)
                    row_idx += 1
                    _needs_colhdr = False

                row = [
                    Paragraph(item.test.name, cell_bold),
                    _range_cell(_rrfo(item.test, order, item), item.test),
                    Paragraph(item.test.unit or '-', cell_ctr),
                    _result_cell(item.result_value, getattr(item, 'result_notes', None)),
                ]
                for pv in prev_values_for(item.test.name, nprev_i):
                    row.append(Paragraph(pv or '-', cell_prev))
                if rep_item:
                    row.append(Paragraph(str(_repeat_map.get(item.id) or '-'), cell_ctr))
                data.append(row)
                _data_rep.append((rep_item, nprev_i))
                # Flag the result row itself — header/banner/colhdr rows
                # were appended above and must not inherit the tint.
                if flag == 'abnormal':
                    abnormal_rows.append(row_idx)
                    if _crit:
                        critical_rows.append(row_idx)
                row_idx += 1

                # Overall test remarks row under the standalone result
                _onotes = _notes_map.get(item.id)
                if _onotes:
                    data.append(_remarks_row(_onotes, 4 + nprev_i + rep_item))
                    _data_rep.append((rep_item, nprev_i))
                    _qual_span_rows.add(row_idx)
                    row_idx += 1
                _fc = _footnote_cells(item.test, 4 + nprev_i + rep_item)
                if _fc:
                    _append_span_row(_fc, rep_item, nprev_i)
                _collect_note(notes_flowables, item.test, order)

    _flush_department_note()

    # Column widths — scale to fill the available content width.
    # Fallback to A4 content width (170mm) if not supplied.
    _avail = content_width if content_width else (170 * mm)
    # TEST | REF RANGE | UNIT | RESULT | prev1 | prev2 | ... [| REPEAT]
    # TEST is pinned at 25% of the FULL width; every other column
    # (REF RANGE, UNIT, RESULT, and each dated prev column) shares
    # the remaining 75% equally. REPEAT is appended per-block only
    # when that block's test actually has a repeat count.
    _test_w = _avail * 0.25

    def _widths_for(rp):
        rep_cnt, nprev_cnt = rp
        _cl = (_avail - _test_w) / (3 + nprev_cnt + rep_cnt)
        return [_test_w] + [_cl] * (3 + nprev_cnt + rep_cnt)
    _qual_col_widths = [_avail * 0.62, _avail * 0.38]

    # Department headings are emitted inline, once per section, directly
    # above that section's first test — there is no top summary block.
    _hdr_pre = []

    if len(data) <= 1:
        empty = Table([['']], colWidths=[1])
        empty.setStyle(TableStyle([
            ('TOPPADDING', (0, 0), (-1, -1), 0),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ]))
        # For culture / PCR tests, data[] is empty but notes_flowables holds the report body.
        # Return an empty table + those flowables so the caller renders them.
        return ((_hdr_pre + [empty]) if _hdr_pre else empty), notes_flowables, len(abnormal_rows), len(critical_rows)

    # --- SPLIT INTO SEPARATE BLOCKS (one per test) ---
    # Build a set of "first row of a new test" indices:
    # only result rows that follow a section-header block or a previous test's last row.
    if _sep_rows:
        blocks = []
        _group = []

        def _flush_group():
            # KeepTogether = break-inside avoid: a whole department block
            # moves to the next page as a unit instead of splitting, but
            # still flows onto the current page when it fits.
            if _group:
                blocks.append(KeepTogether(list(_group)))
                _group.clear()

        start_idx = 0
        for sep_idx in _sep_rows:
            # Build a table up to the separator row
            chunk_data = data[start_idx:sep_idx]
            if chunk_data:
                _chunk_is_qual = any(i in _qual_rows for i in range(start_idx, sep_idx))
                _chunk_widths = (_qual_col_widths if _chunk_is_qual
                                 else _widths_for(_data_rep[start_idx]))
                t = Table(chunk_data, colWidths=_chunk_widths, repeatRows=0)
                zebra_cmds = [('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]
                for _i in range(len(chunk_data)):
                    if _i % 2 == 1:
                        zebra_cmds.append(('BACKGROUND', (0, _i), (-1, _i), colors.HexColor('#f8f9fa')))
                zebra_cmds.extend([
                    ('LINEBELOW', (0, 0), (-1, -1), 0.4, colors.HexColor('#dee2e6')),
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f8f9fa')), # Header row background
                    ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#adb5bd')),
                    ('ROUNDEDCORNERS', [8, 8, 8, 8]),
                    ('LEFTPADDING', (0, 0), (-1, -1), 5),
                    ('RIGHTPADDING', (0, 0), (-1, -1), 5),
                    ('TOPPADDING', (0, 0), (-1, -1), 3),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                ])
                for _r in _section_header_rows:
                    if start_idx <= _r < sep_idx:
                        local_r = _r - start_idx
                        zebra_cmds.extend([
                            ('BACKGROUND', (0, local_r), (-1, local_r), colors.HexColor('#f8d7da')),
                            ('SPAN', (0, local_r), (-1, local_r)),
                            ('LINEABOVE', (0, local_r), (-1, local_r), 1.0, colors.HexColor('#adb5bd')),
                            ('LINEBELOW', (0, local_r), (-1, local_r), 0.8, colors.HexColor('#adb5bd')),
                        ])
                for _r in _section_hdr_row_indices:
                    if start_idx <= _r < sep_idx:
                        local_r = _r - start_idx
                        zebra_cmds.extend([
                            ('SPAN', (0, local_r), (-1, local_r)),
                            ('BACKGROUND', (0, local_r), (-1, local_r), colors.HexColor('#dee2e6')),
                            ('LINEBELOW', (0, local_r), (-1, local_r), 0.5, colors.HexColor('#adb5bd')),
                        ])
                for _r in _heading_rows:
                    if start_idx <= _r < sep_idx:
                        local_r = _r - start_idx
                        zebra_cmds.append(('BACKGROUND', (0, local_r), (-1, local_r), colors.HexColor('#dbeafe')))
                for _r in _qual_span_rows:
                    if start_idx <= _r < sep_idx:
                        local_r = _r - start_idx
                        zebra_cmds.append(('SPAN', (0, local_r), (-1, local_r)))
                for _r in _colhdr_rows:
                    if start_idx <= _r < sep_idx:
                        local_r = _r - start_idx
                        zebra_cmds.append(('BACKGROUND', (0, local_r), (-1, local_r), colors.HexColor('#dee2e6')))
                        zebra_cmds.append(('TOPPADDING', (0, local_r), (-1, local_r), 1))
                for _r in _panel_rows:
                    if start_idx <= _r < sep_idx:
                        local_r = _r - start_idx
                        zebra_cmds.append(('SPAN', (0, local_r), (-1, local_r)))
                        zebra_cmds.append(('BACKGROUND', (0, local_r), (-1, local_r), colors.HexColor('#dbeafe')))
                        zebra_cmds.append(('LINEBELOW', (0, local_r), (-1, local_r), 0.8, colors.HexColor('#adb5bd')))
                for _r in _banner_rows:
                    if start_idx <= _r < sep_idx:
                        _lr = _r - start_idx
                        zebra_cmds.append(('BACKGROUND', (0, _lr), (-1, _lr), colors.HexColor('#dbeafe')))
                        zebra_cmds.append(('LINEBELOW', (0, _lr), (-1, _lr), 0.8, colors.HexColor('#adb5bd')))
                        zebra_cmds.append(('TOPPADDING', (0, _lr), (-1, _lr), 1))
                for _r in _param_border:
                    if start_idx <= _r < sep_idx:
                        _lr = _r - start_idx
                        zebra_cmds.append(('LINEBELOW', (0, _lr), (-1, _lr), 0.8, colors.HexColor('#e2e8f0')))
                for _r in _param_join:
                    if start_idx <= _r < sep_idx:
                        _lr = _r - start_idx
                        zebra_cmds.append(('LINEBELOW', (0, _lr), (-1, _lr), 0, colors.white))
                _res_col = 1 if _chunk_is_qual else 3
                for _r in abnormal_rows:
                    if start_idx <= _r < sep_idx:
                        _lr = _r - start_idx
                        zebra_cmds.append(('BACKGROUND', (0, _lr), (-1, _lr), colors.HexColor('#f8d7da')))
                        zebra_cmds.append(('TEXTCOLOR', (_res_col, _lr), (_res_col, _lr), colors.HexColor('#b02a37')))
                for _r in critical_rows:
                    if start_idx <= _r < sep_idx:
                        _lr = _r - start_idx
                        zebra_cmds.append(('BACKGROUND', (0, _lr), (-1, _lr), colors.HexColor('#f5b7b1')))
                        zebra_cmds.append(('TEXTCOLOR', (_res_col, _lr), (_res_col, _lr), colors.HexColor('#7f1d1d')))
                # Parameter-block shading last so zebra/alert tints win on
                # both the result row and its footnote sub-row.
                for _r, _bgc in _param_bg.items():
                    if start_idx <= _r < sep_idx:
                        _lr = _r - start_idx
                        zebra_cmds.append(('BACKGROUND', (0, _lr), (-1, _lr), colors.HexColor(_bgc)))
                t.setStyle(TableStyle(zebra_cmds))
                # A chunk opening with a department heading closes the
                # previous department group — departments now flow onto
                # the same page instead of forcing a page break.
                if start_idx in _section_header_rows:
                    _flush_group()
                _group.append(t)
                _group.append(Spacer(1, 25))
            start_idx = sep_idx + 1

        # Last block
        chunk_data = data[start_idx:]
        if chunk_data:
            _chunk_is_qual = any(i in _qual_rows for i in range(start_idx, len(data)))
            _chunk_widths = (_qual_col_widths if _chunk_is_qual
                             else _widths_for(_data_rep[start_idx]))
            t = Table(chunk_data, colWidths=_chunk_widths, repeatRows=0)
            zebra_cmds = [('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]
            for _i in range(len(chunk_data)):
                if _i % 2 == 1:
                    zebra_cmds.append(('BACKGROUND', (0, _i), (-1, _i), colors.HexColor('#f8f9fa')))
            zebra_cmds.extend([
                ('LINEBELOW', (0, 0), (-1, -1), 0.4, colors.HexColor('#dee2e6')),
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f8f9fa')), # Header row background
                ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#adb5bd')),
                ('ROUNDEDCORNERS', [8, 8, 8, 8]),
                ('LEFTPADDING', (0, 0), (-1, -1), 5),
                ('RIGHTPADDING', (0, 0), (-1, -1), 5),
                ('TOPPADDING', (0, 0), (-1, -1), 3),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ])
            for _r in _section_header_rows:
                if start_idx <= _r:
                    local_r = _r - start_idx
                    zebra_cmds.extend([
                        ('BACKGROUND', (0, local_r), (-1, local_r), colors.HexColor('#f8d7da')),
                        ('SPAN', (0, local_r), (-1, local_r)),
                        ('LINEABOVE', (0, local_r), (-1, local_r), 1.0, colors.HexColor('#adb5bd')),
                        ('LINEBELOW', (0, local_r), (-1, local_r), 0.8, colors.HexColor('#adb5bd')),
                    ])
            for _r in _section_hdr_row_indices:
                if start_idx <= _r < len(data):
                    local_r = _r - start_idx
                    zebra_cmds.extend([
                        ('SPAN', (0, local_r), (-1, local_r)),
                        ('BACKGROUND', (0, local_r), (-1, local_r), colors.HexColor('#dee2e6')),
                        ('LINEBELOW', (0, local_r), (-1, local_r), 0.5, colors.HexColor('#adb5bd')),
                    ])
            for _r in _heading_rows:
                if start_idx <= _r < len(data):
                    local_r = _r - start_idx
                    zebra_cmds.append(('BACKGROUND', (0, local_r), (-1, local_r), colors.HexColor('#dbeafe')))
            for _r in _qual_span_rows:
                if start_idx <= _r:
                    local_r = _r - start_idx
                    zebra_cmds.append(('SPAN', (0, local_r), (-1, local_r)))
            for _r in _colhdr_rows:
                if start_idx <= _r < len(data):
                    local_r = _r - start_idx
                    zebra_cmds.append(('BACKGROUND', (0, local_r), (-1, local_r), colors.HexColor('#dee2e6')))
                    zebra_cmds.append(('TOPPADDING', (0, local_r), (-1, local_r), 1))
            for _r in _panel_rows:
                if start_idx <= _r < len(data):
                    local_r = _r - start_idx
                    zebra_cmds.append(('SPAN', (0, local_r), (-1, local_r)))
                    zebra_cmds.append(('BACKGROUND', (0, local_r), (-1, local_r), colors.HexColor('#dbeafe')))
                    zebra_cmds.append(('LINEBELOW', (0, local_r), (-1, local_r), 0.8, colors.HexColor('#adb5bd')))
            for _r in _banner_rows:
                if start_idx <= _r < len(data):
                    _lr = _r - start_idx
                    zebra_cmds.append(('BACKGROUND', (0, _lr), (-1, _lr), colors.HexColor('#dbeafe')))
                    zebra_cmds.append(('LINEBELOW', (0, _lr), (-1, _lr), 0.8, colors.HexColor('#adb5bd')))
                    zebra_cmds.append(('TOPPADDING', (0, _lr), (-1, _lr), 1))
            for _r in _param_border:
                if start_idx <= _r < len(data):
                    _lr = _r - start_idx
                    zebra_cmds.append(('LINEBELOW', (0, _lr), (-1, _lr), 0.8, colors.HexColor('#e2e8f0')))
            for _r in _param_join:
                if start_idx <= _r < len(data):
                    _lr = _r - start_idx
                    zebra_cmds.append(('LINEBELOW', (0, _lr), (-1, _lr), 0, colors.white))
            _res_col = 1 if _chunk_is_qual else 3
            for _r in abnormal_rows:
                if start_idx <= _r:
                    _lr = _r - start_idx
                    zebra_cmds.append(('BACKGROUND', (0, _lr), (-1, _lr), colors.HexColor('#f8d7da')))
                    zebra_cmds.append(('TEXTCOLOR', (_res_col, _lr), (_res_col, _lr), colors.HexColor('#b02a37')))
            for _r in critical_rows:
                if start_idx <= _r:
                    _lr = _r - start_idx
                    zebra_cmds.append(('BACKGROUND', (0, _lr), (-1, _lr), colors.HexColor('#f5b7b1')))
                    zebra_cmds.append(('TEXTCOLOR', (_res_col, _lr), (_res_col, _lr), colors.HexColor('#7f1d1d')))
            # Parameter-block shading last so zebra/alert tints win on
            # both the result row and its footnote sub-row.
            for _r, _bgc in _param_bg.items():
                if start_idx <= _r < len(data):
                    _lr = _r - start_idx
                    zebra_cmds.append(('BACKGROUND', (0, _lr), (-1, _lr), colors.HexColor(_bgc)))
            t.setStyle(TableStyle(zebra_cmds))
            if start_idx in _section_header_rows:
                _flush_group()
            _group.append(t)
            _flush_group()

        return ((_hdr_pre + blocks) if _hdr_pre else blocks), notes_flowables, len(abnormal_rows), len(critical_rows)

    # Fallback if no separators were found (just one block)
    _fallback_is_qual = _qual_rows and len(_qual_rows) == len(data)
    _fb_rep = 0 if _fallback_is_qual else (1 if any(r for r, _n in _data_rep) else 0)
    _fb_nprev = (max((n for _r, n in _data_rep), default=n_prev)
                 if not _fallback_is_qual else 0)
    _fb_ncols = 2 if _fallback_is_qual else 4 + _fb_nprev + _fb_rep
    for _row in data:
        while len(_row) < _fb_ncols:
            _row.append(Paragraph('', cell_ctr))
    _fallback_widths = (_qual_col_widths if _fallback_is_qual
                        else _widths_for((_fb_rep, _fb_nprev)))
    t = Table(data, colWidths=_fallback_widths, repeatRows=0)

    style = [
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LINEBELOW', (0, 0), (-1, -1), 0.4, colors.HexColor('#dee2e6')),
        ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#adb5bd')), # Outer border
        ('ROUNDEDCORNERS', [8, 8, 8, 8]),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
    ]

    # Section title rows: black underline above + below, full span
    # Per-test separators: 60pt blank gap with no borders
    for _r in _sep_rows:
        style.append(('SPAN', (0, _r), (-1, _r)))
        style.append(('BACKGROUND', (0, _r), (-1, _r), colors.white))
        style.append(('LINEBELOW', (0, _r), (-1, _r), 0, colors.white))
        style.append(('LINEABOVE', (0, _r), (-1, _r), 0, colors.white))
        style.append(('INNERGRID', (0, _r), (-1, _r), 0, colors.white))
        style.append(('TOPPADDING', (0, _r), (-1, _r), 0))
        style.append(('BOTTOMPADDING', (0, _r), (-1, _r), 60))

    for _r in _section_header_rows:
        # Thick separator ABOVE section header (marks boundary of previous test)
        style.append(('LINEABOVE', (0, _r), (-1, _r), 1.0, colors.HexColor('#adb5bd')))
        style.append(('LINEBELOW', (0, _r), (-1, _r), 0.8, colors.HexColor('#adb5bd')))
        style.append(('BACKGROUND', (0, _r), (-1, _r), colors.HexColor('#f8d7da')))
        style.append(('SPAN', (0, _r), (-1, _r)))

    for _r in _qual_span_rows:
        if _r in _section_hdr_row_indices:
            continue
        style.append(('SPAN', (0, _r), (-1, _r)))

    for _r in _panel_rows:
        style.append(('SPAN', (0, _r), (-1, _r)))
        style.append(('LINEBELOW', (0, _r), (-1, _r), 0.8, colors.HexColor('#adb5bd')))

    # Panel sub-section header rows (grey background, spans all columns)
    for _r in _section_hdr_row_indices:
        style.append(('SPAN', (0, _r), (-1, _r)))
        style.append(('BACKGROUND', (0, _r), (-1, _r), colors.HexColor('#dee2e6')))
        style.append(('LINEBELOW', (0, _r), (-1, _r), 0.5, colors.HexColor('#adb5bd')))

    # 'Heading / Section Header' parameter rows — stronger blue tint
    for _r in _heading_rows:
        style.append(('BACKGROUND', (0, _r), (-1, _r), colors.HexColor('#dbeafe')))

    # Column header rows: thin underline below + soft gray background
    for _r in _colhdr_rows:
        style.append(('LINEBELOW', (0, _r), (-1, _r), 0.6, colors.HexColor('#adb5bd')))
        style.append(('BACKGROUND', (0, _r), (-1, _r), colors.HexColor('#dee2e6')))
        style.append(('TOPPADDING', (0, _r), (-1, _r), 1))

    # Panel header rows (blue)
    for _r in _banner_rows:
        style.append(('BACKGROUND', (0, _r), (-1, _r), colors.HexColor('#dbeafe')))
        style.append(('LINEBELOW', (0, _r), (-1, _r), 0.8, colors.HexColor('#adb5bd')))
        style.append(('TOPPADDING', (0, _r), (-1, _r), 1))

    # Panel parameter block dividers (borders applied below, shading last)
    for _r in _param_border:
        style.append(('LINEBELOW', (0, _r), (-1, _r), 0.8, colors.HexColor('#e2e8f0')))
    for _r in _param_join:
        style.append(('LINEBELOW', (0, _r), (-1, _r), 0, colors.white))

    # Abnormal rows (light pink) — RESULT column is index 3 in the
    # quantitative layout (TEST, REF RANGE, UNIT, RESULT) and index 1 in
    # the 2-column qualitative layout (TEST, RESULT).
    _res_col = 1 if _fallback_is_qual else 3
    for r in abnormal_rows:
        style.append(('BACKGROUND', (0, r), (-1, r), colors.HexColor('#f8d7da')))
        style.append(('TEXTCOLOR', (_res_col, r), (_res_col, r), colors.HexColor('#b02a37')))

    # Critical rows
    for r in critical_rows:
        style.append(('BACKGROUND', (0, r), (-1, r), colors.HexColor('#f5b7b1')))
        style.append(('TEXTCOLOR', (_res_col, r), (_res_col, r), colors.HexColor('#7f1d1d')))

    # Parameter-block shading last so zebra/alert tints win on both the
    # result row and its footnote sub-row.
    for _r, _bgc in _param_bg.items():
        style.append(('BACKGROUND', (0, _r), (-1, _r), colors.HexColor(_bgc)))

    for r in notes_row_indices:
        style.append(('LINEABOVE', (0, r), (-1, r), 0, colors.white))
        style.append(('LINEBELOW', (0, r), (-1, r), 0, colors.white))
        style.append(('LINEBEFORE', (0, r), (0, r), 0, colors.white))
        style.append(('LINEAFTER', (-1, r), (-1, r), 0, colors.white))
        style.append(('BACKGROUND', (0, r), (-1, r), colors.white))

    t.setStyle(TableStyle(style))
    return (_hdr_pre + [t]), notes_flowables, len(abnormal_rows), len(critical_rows)
