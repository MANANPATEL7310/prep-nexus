"""Academic PDF renderer using ReportLab Platypus (pure Python, Modal CPU & Render 512MB safe)."""

from io import BytesIO
import re
import textwrap
from xml.sax.saxutils import escape

from reportlab.lib import colors  # type: ignore[import-untyped]
from reportlab.lib.pagesizes import A4  # type: ignore[import-untyped]
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # type: ignore[import-untyped]
from reportlab.lib.units import cm, inch  # type: ignore[import-untyped]
from reportlab.pdfgen import canvas as pdf_canvas  # type: ignore[import-untyped]
from reportlab.platypus import (  # type: ignore[import-untyped]
    HRFlowable,
    Image as RLImage,
    KeepTogether,
    PageBreak,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from backend.app.rendering.document_assembler import AssembledDocument, AssembledFigure, ContentBlock

_INLINE_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_INLINE_ITALIC_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")

_PRIMARY = colors.HexColor("#3730A3")
_PRIMARY_SOFT = colors.HexColor("#EEF2FF")
_SLATE_900 = colors.HexColor("#0F172A")
_SLATE_700 = colors.HexColor("#334155")
_SLATE_500 = colors.HexColor("#64748B")
_BORDER = colors.HexColor("#CBD5E1")
_CODE_BG = colors.HexColor("#F8FAFC")
_CALLOUT_BG = colors.HexColor("#FFFBEB")
_CALLOUT_BORDER = colors.HexColor("#D97706")


def _md_inline_to_rl(text: str) -> str:
    """Escape XML safely and convert simple bold/italic/code spans for ReportLab Paragraph."""
    safe = escape(text)
    safe = _INLINE_CODE_RE.sub(r'<font face="Courier" color="#312E81">\1</font>', safe)
    safe = _INLINE_BOLD_RE.sub(r"<b>\1</b>", safe)
    safe = _INLINE_ITALIC_RE.sub(r"<i>\1</i>", safe)
    return safe


def _wrap_code_lines(text: str, max_cols: int = 86) -> str:
    out: list[str] = []
    for raw in text.splitlines() or [""]:
        if len(raw) <= max_cols:
            out.append(raw)
        else:
            out.extend(textwrap.wrap(raw, width=max_cols, break_long_words=True, break_on_hyphens=False))
    return "\n".join(out)


class _NumberedCanvas(pdf_canvas.Canvas):
    """Two-pass canvas rendering clean running headers and 'Page X of Y' footers (skipped on cover)."""

    def __init__(self, *args, doc_title: str = "PrepNexus Study Guide", **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict] = []
        self._doc_title = doc_title[:75]

    def showPage(self) -> None:
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()  # type: ignore[attr-defined]

    def save(self) -> None:
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_header_footer(total_pages)
            super().showPage()
        super().save()

    def _draw_header_footer(self, total_pages: int) -> None:
        page_num = self.getPageNumber()
        if page_num == 1:
            return
        w, h = A4
        self.saveState()
        # Running header
        self.setStrokeColor(_BORDER)
        self.setLineWidth(0.5)
        self.line(1.8 * cm, h - 1.35 * cm, w - 1.8 * cm, h - 1.35 * cm)
        self.setFont("Helvetica", 8)
        self.setFillColor(_SLATE_500)
        self.drawString(1.8 * cm, h - 1.15 * cm, self._doc_title)
        # Running footer
        self.line(1.8 * cm, 1.35 * cm, w - 1.8 * cm, 1.35 * cm)
        self.drawString(1.8 * cm, 0.9 * cm, "PrepNexus · Grounded Exam Preparation")
        self.drawRightString(w - 1.8 * cm, 0.9 * cm, f"Page {page_num} of {total_pages}")
        self.restoreState()


def _scale_figure(fig: AssembledFigure, max_w: float, max_h: float) -> tuple[float, float]:
    w = float(fig.width_px or 600)
    h = float(fig.height_px or 360)
    ratio = min(max_w / w, max_h / h, 1.0)
    return max(40.0, w * ratio), max(30.0, h * ratio)


def render_pdf_bytes(assembled: AssembledDocument) -> bytes:
    """Render an AssembledDocument into print-ready PDF bytes via ReportLab Platypus."""
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
        topMargin=1.9 * cm,
        bottomMargin=1.9 * cm,
        title=assembled.title,
        author="PrepNexus",
    )

    styles = getSampleStyleSheet()
    s_eyebrow = ParagraphStyle(
        "Eyebrow", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=10,
        textColor=_PRIMARY, spaceAfter=10, leading=14,
    )
    s_cover_title = ParagraphStyle(
        "CoverTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=26,
        textColor=_SLATE_900, alignment=0, leading=32, spaceAfter=10,
    )
    s_cover_sub = ParagraphStyle(
        "CoverSub", parent=styles["Normal"], fontName="Helvetica", fontSize=13,
        textColor=_SLATE_500, leading=18, spaceAfter=22,
    )
    s_meta = ParagraphStyle(
        "Meta", parent=styles["Normal"], fontName="Helvetica", fontSize=9.5,
        textColor=_SLATE_700, leading=14, spaceAfter=3,
    )
    s_unit = ParagraphStyle(
        "UnitBanner", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=14,
        textColor=_PRIMARY, spaceBefore=14, spaceAfter=6, leading=18, keepWithNext=True,
    )
    s_topic = ParagraphStyle(
        "TopicTitle", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=13,
        textColor=_SLATE_900, spaceBefore=12, spaceAfter=5, leading=17, keepWithNext=True,
    )
    s_h3 = ParagraphStyle(
        "SubH3", parent=styles["Heading3"], fontName="Helvetica-Bold", fontSize=10.5,
        textColor=_PRIMARY, spaceBefore=8, spaceAfter=3, leading=14, keepWithNext=True,
    )
    s_body = ParagraphStyle(
        "Body", parent=styles["Normal"], fontName="Helvetica", fontSize=9.5,
        textColor=_SLATE_700, leading=14, spaceAfter=5,
    )
    s_bullet = ParagraphStyle(
        "Bullet", parent=s_body, leftIndent=14, bulletIndent=6, spaceAfter=3,
    )
    s_callout = ParagraphStyle(
        "Callout", parent=styles["Normal"], fontName="Helvetica", fontSize=8.8,
        textColor=colors.HexColor("#78350F"), leading=12.5,
    )
    s_code = ParagraphStyle(
        "Code", fontName="Courier", fontSize=8, leading=10.5, textColor=_SLATE_900,
    )
    s_math = ParagraphStyle(
        "Math", fontName="Courier-Oblique", fontSize=9.5, leading=13, textColor=_PRIMARY,
        alignment=1,
    )
    s_caption = ParagraphStyle(
        "Caption", parent=styles["Normal"], fontName="Helvetica-Oblique", fontSize=8.3,
        textColor=_SLATE_500, alignment=1, spaceBefore=4, spaceAfter=8,
    )
    s_tbl_hdr = ParagraphStyle(
        "TblHdr", fontName="Helvetica-Bold", fontSize=8.5, leading=11, textColor=colors.HexColor("#1E1B4B"),
    )
    s_tbl_cell = ParagraphStyle(
        "TblCell", fontName="Helvetica", fontSize=8.3, leading=11, textColor=_SLATE_700,
    )

    story: list = []

    # ── Cover Page ──
    story.append(Spacer(1, 2.2 * inch))
    story.append(HRFlowable(width="25%", thickness=3, color=_PRIMARY, hAlign="LEFT", spaceAfter=14))
    story.append(Paragraph("PREPNEXUS ACADEMIC STUDY GUIDE", s_eyebrow))
    story.append(Paragraph(escape(assembled.title), s_cover_title))
    story.append(Paragraph(escape(assembled.subtitle), s_cover_sub))
    meta_paras = [Paragraph(escape(line), s_meta) for line in assembled.metadata_lines]
    meta_tbl = Table([[meta_paras]], colWidths=[doc.width])
    meta_tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), _PRIMARY_SOFT),
            ("BOX", (0, 0), (-1, -1), 0.75, _PRIMARY),
            ("LEFTPADDING", (0, 0), (-1, -1), 14),
            ("RIGHTPADDING", (0, 0), (-1, -1), 14),
            ("TOPPADDING", (0, 0), (-1, -1), 12),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ])
    )
    story.append(meta_tbl)
    story.append(PageBreak())

    # ── Table of Contents ──
    if assembled.toc_entries:
        story.append(Paragraph("Table of Contents", s_cover_title))
        story.append(HRFlowable(width="100%", thickness=1, color=_BORDER, spaceAfter=10))
        toc_rows = [
            [
                Paragraph(f"<b>{idx}.</b>", s_tbl_cell),
                Paragraph(f"<b>{escape(unit)}</b>", s_tbl_cell),
                Paragraph(escape(topic), s_tbl_cell),
            ]
            for idx, (unit, topic) in enumerate(assembled.toc_entries, start=1)
        ]
        toc_tbl = Table(
            [[Paragraph("<b>#</b>", s_tbl_hdr), Paragraph("<b>Unit</b>", s_tbl_hdr), Paragraph("<b>Topic</b>", s_tbl_hdr)]]
            + toc_rows,
            colWidths=[1.0 * cm, 4.6 * cm, doc.width - 5.6 * cm],
            repeatRows=1,
        )
        toc_tbl.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), _PRIMARY_SOFT),
                ("GRID", (0, 0), (-1, -1), 0.4, _BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ])
        )
        story.append(toc_tbl)
        story.append(PageBreak())

    # ── Main Content (Unit -> Topic -> Blocks -> Figures) ──
    current_unit: str | None = None
    for sec_idx, sec in enumerate(assembled.sections):
        if sec.unit_name != current_unit:
            if current_unit is not None:
                story.append(Spacer(1, 8))
            current_unit = sec.unit_name
            unit_bar = Table([[Paragraph(escape(current_unit), s_unit)]], colWidths=[doc.width])
            unit_bar.setStyle(
                TableStyle([
                    ("BACKGROUND", (0, 0), (-1, -1), _PRIMARY_SOFT),
                    ("LINEBEFORE", (0, 0), (0, -1), 3, _PRIMARY),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ])
            )
            story.append(KeepTogether([unit_bar, Spacer(1, 6)]))

        story.append(Paragraph(f"{sec_idx + 1}. {escape(sec.topic_name)}", s_topic))

        for block in sec.blocks:
            if block.kind == "figure":
                if 1 <= block.figure_index <= len(sec.figures):
                    fig = sec.figures[block.figure_index - 1]
                    if fig.png_bytes is not None:
                        fw, fh = _scale_figure(fig, max_w=doc.width * 0.90, max_h=3.4 * inch)
                        rl_img = RLImage(BytesIO(fig.png_bytes), width=fw, height=fh)
                        rl_img.hAlign = "CENTER"
                        story.append(
                            KeepTogether([
                                Spacer(1, 5),
                                rl_img,
                                Paragraph(escape(fig.caption), s_caption),
                            ])
                        )
                    elif fig.fallback_text:
                        fb_tbl = Table([[Paragraph(escape(fig.fallback_text), s_callout)]], colWidths=[doc.width])
                        fb_tbl.setStyle(
                            TableStyle([
                                ("BACKGROUND", (0, 0), (-1, -1), _CODE_BG),
                                ("BOX", (0, 0), (-1, -1), 0.6, _BORDER),
                                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                                ("TOPPADDING", (0, 0), (-1, -1), 6),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                            ])
                        )
                        story.append(KeepTogether([Spacer(1, 4), fb_tbl, Spacer(1, 6)]))
                continue
            _append_block(story, block, doc.width, s_h3, s_body, s_bullet, s_callout, s_code, s_math, s_tbl_hdr, s_tbl_cell)

        story.append(Spacer(1, 6))

    # ── References ──
    if assembled.references:
        story.append(PageBreak())
        story.append(Paragraph("References", s_cover_title))
        story.append(HRFlowable(width="100%", thickness=1, color=_BORDER, spaceAfter=10))
        for ref in assembled.references:
            story.append(
                Paragraph(
                    f"<b>[Source {ref.ref_number}]</b> {escape(ref.citation_label)}",
                    s_body,
                )
            )

    doc.build(
        story,
        canvasmaker=lambda *args, **kwargs: _NumberedCanvas(
            *args, doc_title=assembled.title, **kwargs
        ),
    )
    return buf.getvalue()


def _append_block(
    story: list,
    block: ContentBlock,
    doc_width: float,
    s_h3: ParagraphStyle,
    s_body: ParagraphStyle,
    s_bullet: ParagraphStyle,
    s_callout: ParagraphStyle,
    s_code: ParagraphStyle,
    s_math: ParagraphStyle,
    s_tbl_hdr: ParagraphStyle,
    s_tbl_cell: ParagraphStyle,
) -> None:
    if block.kind == "heading":
        story.append(Paragraph(_md_inline_to_rl(block.text), s_h3))
    elif block.kind == "paragraph":
        story.append(Paragraph(_md_inline_to_rl(block.text), s_body))
    elif block.kind == "bullet":
        story.append(Paragraph(_md_inline_to_rl(block.text), s_bullet, bulletText="•"))
    elif block.kind == "callout":
        tbl = Table([[Paragraph(_md_inline_to_rl(block.text), s_callout)]], colWidths=[doc_width])
        tbl.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), _CALLOUT_BG),
                ("LINEBEFORE", (0, 0), (0, -1), 3, _CALLOUT_BORDER),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ])
        )
        story.append(KeepTogether([Spacer(1, 3), tbl, Spacer(1, 5)]))
    elif block.kind == "code":
        wrapped = _wrap_code_lines(block.text, max_cols=86)
        tbl = Table([[Preformatted(wrapped, s_code)]], colWidths=[doc_width])
        tbl.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), _CODE_BG),
                ("BOX", (0, 0), (-1, -1), 0.6, _BORDER),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ])
        )
        story.append(Spacer(1, 3))
        story.append(tbl)
        story.append(Spacer(1, 5))
    elif block.kind == "math":
        tbl = Table([[Paragraph(escape(block.text), s_math)]], colWidths=[doc_width])
        tbl.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), _PRIMARY_SOFT),
                ("BOX", (0, 0), (-1, -1), 0.5, _BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ])
        )
        story.append(KeepTogether([Spacer(1, 3), tbl, Spacer(1, 5)]))
    elif block.kind == "table" and block.headers:
        n_cols = len(block.headers)
        col_w = doc_width / max(1, n_cols)
        data = [[Paragraph(_md_inline_to_rl(h), s_tbl_hdr) for h in block.headers]]
        for row in block.rows:
            padded = row + [""] * max(0, n_cols - len(row))
            data.append([Paragraph(_md_inline_to_rl(c), s_tbl_cell) for c in padded[:n_cols]])
        tbl = Table(data, colWidths=[col_w] * n_cols, repeatRows=1)
        tbl.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), _PRIMARY_SOFT),
                ("GRID", (0, 0), (-1, -1), 0.5, _BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ])
        )
        story.append(Spacer(1, 4))
        story.append(tbl)
        story.append(Spacer(1, 6))
