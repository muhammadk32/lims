"""Temporary demo graph section for report layout review."""
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import Flowable


class _DemoGraphFlowable(Flowable):
    def __init__(self, width, height=62 * mm):
        super().__init__()
        self._preferred_width = width
        self.width = width
        self.height = height

    def wrap(self, availWidth, availHeight):
        self.width = min(self._preferred_width, availWidth)
        return (self.width, self.height)

    def draw(self):
        c = self.canv
        w = self.width
        h = self.height

        c.setFillColor(colors.black)
        c.setFont('Helvetica-Bold', 9)
        c.drawCentredString(w / 2, h - 9, 'GRAPH INTERPRETATION  (DEMO)')
        c.setFillColor(colors.HexColor('#6c757d'))
        c.setFont('Helvetica', 7)
        c.drawCentredString(
            w / 2, h - 17,
            'Sample numeric trend vs reference range — layout preview only'
        )

        box_x, box_y = 8, 12
        box_w, box_h = w - 16, h - 38
        c.setStrokeColor(colors.HexColor('#adb5bd'))
        c.setLineWidth(0.8)
        c.rect(box_x, box_y, box_w, box_h)

        left = box_x + 34
        right = box_x + box_w - 12
        bottom = box_y + 18
        top = box_y + box_h - 10
        plot_w = right - left
        plot_h = top - bottom
        vmin, vmax = 10.0, 18.0

        def yv(v):
            return bottom + ((v - vmin) / (vmax - vmin)) * plot_h

        c.setFillColor(colors.HexColor('#d1e7dd'))
        c.rect(left, yv(12), plot_w, yv(16) - yv(12), stroke=0, fill=1)

        c.setStrokeColor(colors.HexColor('#198754'))
        c.setDash([3, 2])
        c.setLineWidth(0.7)
        c.line(left, yv(12), right, yv(12))
        c.line(left, yv(16), right, yv(16))
        c.setDash([])

        c.setStrokeColor(colors.black)
        c.setLineWidth(0.8)
        c.line(left, bottom, left, top)
        c.line(left, bottom, right, bottom)

        points = [
            (left + plot_w * 0.22, yv(12.4), 'Prev 1', '12.4'),
            (left + plot_w * 0.50, yv(12.9), 'Prev 2', '12.9'),
            (left + plot_w * 0.78, yv(13.8), 'Current', '13.8'),
        ]

        c.setStrokeColor(colors.HexColor('#0d6efd'))
        c.setLineWidth(1.4)
        c.line(points[0][0], points[0][1], points[1][0], points[1][1])
        c.line(points[1][0], points[1][1], points[2][0], points[2][1])

        c.setFont('Helvetica', 6.5)
        for i, (x, y, label, val) in enumerate(points):
            if i < 2:
                c.setFillColor(colors.HexColor('#6c757d'))
                c.circle(x, y, 2.1, stroke=0, fill=1)
            else:
                c.setFillColor(colors.HexColor('#0d6efd'))
                c.circle(x, y, 3.0, stroke=0, fill=1)
                c.setFont('Helvetica-Bold', 6.5)
            c.setFillColor(colors.black)
            c.drawCentredString(x, bottom - 10, label)
            c.drawCentredString(x, y + 5, val)
            c.setFont('Helvetica', 6.5)

        c.setFont('Helvetica', 6.5)
        c.drawRightString(left - 3, bottom - 4, '10')
        c.drawRightString(left - 3, yv(12) - 3, '12')
        c.drawRightString(left - 3, yv(16) - 3, '16')
        c.drawRightString(left - 3, top - 4, '18')
        c.drawString(left, bottom + plot_h + 2, 'Result value')


class _MiniGraphFlowable(Flowable):
    def __init__(self, width=12 * mm, height=5 * mm):
        super().__init__()
        self._preferred_width = width
        self._preferred_height = height
        self.width = width
        self.height = height

    def wrap(self, availWidth, availHeight):
        self.width = min(self._preferred_width, availWidth)
        self.height = min(self._preferred_height, availHeight)
        return (self.width, self.height)

    def draw(self):
        c = self.canv
        w, h = self.width, self.height
        x0, x1 = 3.0, w - 3.0
        y0, y1 = 3.0, h - 3.0
        band_y0 = y0 + (h - 6.0) * 0.34
        band_y1 = y0 + (h - 6.0) * 0.66
        c.setFillColor(colors.HexColor('#d1e7dd'))
        c.rect(x0, band_y0, x1 - x0, band_y1 - band_y0, stroke=0, fill=1)

        p1 = (x0 + 1.5, y0 + (h - 6.0) * 0.78)
        p2 = (x0 + (x1 - x0) * 0.46, y0 + (h - 6.0) * 0.56)
        p3 = (x1 - 1.5, y0 + (h - 6.0) * 0.24)

        c.setStrokeColor(colors.HexColor('#0d6efd'))
        c.setLineWidth(1.0)
        c.line(p1[0], p1[1], p2[0], p2[1])
        c.line(p2[0], p2[1], p3[0], p3[1])

        c.setFillColor(colors.HexColor('#6c757d'))
        c.circle(p1[0], p1[1], 0.9, stroke=0, fill=1)
        c.circle(p2[0], p2[1], 0.9, stroke=0, fill=1)
        c.setFillColor(colors.HexColor('#0d6efd'))
        c.circle(p3[0], p3[1], 1.2, stroke=0, fill=1)


class _TrendGraphFlowable(Flowable):
    """Data-driven longitudinal trend chart for the PDF results table."""

    def __init__(self, tr, width=16 * mm, height=6 * mm):
        super().__init__()
        self.tr = tr or {}
        self._preferred_width = width
        self._preferred_height = height
        self.width = width
        self.height = height

    def wrap(self, availWidth, availHeight):
        self.width = min(self._preferred_width, availWidth)
        self.height = min(self._preferred_height, availHeight)
        return (self.width, self.height)

    def draw(self):
        c = self.canv
        pts = self.tr.get('points') or []
        n = len(pts)
        if not n:
            return
        w, h = self.width, self.height
        ml, mr, mt, mb = 8.0, 3.0, 3.0, 4.0
        pw = max(w - ml - mr, 1.0)
        ph = max(h - mt - mb, 1.0)
        vmin = self.tr.get('vmin', 0)
        vmax = self.tr.get('vmax', 1)
        span = (vmax - vmin) or 1.0

        def _x(i):
            return ml + (i * pw / (n - 1) if n > 1 else pw / 2)

        def _y(v):
            # canvas origin is bottom-left: low values near bottom
            return mb + ((v - vmin) / span) * ph

        lo, hi = self.tr.get('lo'), self.tr.get('hi')
        if lo is not None and hi is not None:
            c.setFillColor(colors.HexColor('#d1e7dd'))
            c.rect(ml, _y(lo), pw, max(_y(hi) - _y(lo), 0.1), stroke=0, fill=1)

        c.setStrokeColor(colors.HexColor('#adb5bd'))
        c.setLineWidth(0.4)
        c.line(ml, mb, ml, h - mt)
        c.line(ml, mb, w - mr, mb)

        coords = [(_x(i), _y(v)) for i, v in enumerate(pts)]
        if n > 1:
            c.setStrokeColor(colors.HexColor('#0d6efd'))
            c.setLineWidth(0.9)
            for i in range(n - 1):
                c.line(coords[i][0], coords[i][1], coords[i + 1][0], coords[i + 1][1])

        for i, (x, y) in enumerate(coords):
            if i == n - 1:
                c.setFillColor(colors.HexColor('#0d6efd'))
                c.circle(x, y, 1.1, stroke=0, fill=1)
            else:
                c.setFillColor(colors.HexColor('#6c757d'))
                c.circle(x, y, 0.8, stroke=0, fill=1)


def demo_graph_flowable(width):
    return _DemoGraphFlowable(width)


def mini_graph_flowable(width=12 * mm, height=5 * mm):
    return _MiniGraphFlowable(width, height)


def trend_graph_flowable(tr, width=16 * mm, height=6 * mm):
    return _TrendGraphFlowable(tr, width, height)
