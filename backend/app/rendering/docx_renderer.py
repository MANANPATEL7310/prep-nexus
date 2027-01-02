"""Editable academic DOCX renderer using python-docx from the shared AssembledDocument."""

from io import BytesIO
import re

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor

from backend.app.rendering.document_assembler import AssembledDocument

_INLINE_BOLD_RE = re.compile(r"(\*\*[^*]+\*\*)")


def _set_cell_shading(cell, fill_hex: str) -> None:
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def _add_page_number_field(paragraph) -> None:
    run = paragraph.add_run("Page ")
    run.font.size = Pt(8)
    run.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    r = paragraph.add_run()
    r.font.size = Pt(8)
    r._r.append(fld_begin)
    r._r.append(instr)
    r._r.append(fld_end)


def _add_md_runs(paragraph, text: str) -> None:
    for part in _INLINE_BOLD_RE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2])
            run.bold = True
        else:
            paragraph.add_run(part.replace("`", ""))


def _set_repeat_table_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    tr_pr.append(OxmlElement("w:tblHeader"))


def render_docx_bytes(assembled: AssembledDocument) -> bytes:
    """Render an AssembledDocument into editable DOCX bytes via python-docx."""
    doc = DocxDocument()

    # Configure clean page margins & running header/footer
    section = doc.sections[0]
    section.different_first_page_header_footer = True
    section.top_margin = Inches(0.8)
    section.bottom_margin = Inches(0.8)
    section.left_margin = Inches(0.8)
    section.right_margin = Inches(0.8)

    hdr_p = section.header.paragraphs[0]
    hdr_run = hdr_p.add_run(assembled.title[:80])
    hdr_run.font.size = Pt(8.5)
    hdr_run.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

    ftr_p = section.footer.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _add_page_number_field(ftr_p)

    # ── Cover Page ──
    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(110)
    eye = doc.add_paragraph()
    er = eye.add_run("PREPNEXUS ACADEMIC STUDY GUIDE")
    er.bold = True
    er.font.size = Pt(10)
    er.font.color.rgb = RGBColor(0x37, 0x30, 0xA3)

    title_p = doc.add_paragraph()
    tr = title_p.add_run(assembled.title)
    tr.bold = True
    tr.font.size = Pt(26)
    tr.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

    sub_p = doc.add_paragraph()
    sr = sub_p.add_run(assembled.subtitle)
    sr.font.size = Pt(13)
    sr.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

    meta_tbl = doc.add_table(rows=1, cols=1)
    cell = meta_tbl.cell(0, 0)
    _set_cell_shading(cell, "EEF2FF")
    cell.paragraphs[0].text = ""
    for line in assembled.metadata_lines:
        mp = cell.add_paragraph(line)
        mp.paragraph_format.space_after = Pt(2)
    doc.add_page_break()

    # ── Table of Contents ──
    if assembled.toc_entries:
        doc.add_heading("Table of Contents", level=1)
        toc_tbl = doc.add_table(rows=1, cols=3)
        toc_tbl.style = "Table Grid"
        _set_repeat_table_header(toc_tbl.rows[0])
        for ci, label in enumerate(("#", "Unit", "Topic")):
            c = toc_tbl.rows[0].cells[ci]
            _set_cell_shading(c, "EEF2FF")
            r = c.paragraphs[0].add_run(label)
            r.bold = True
        for idx, (unit_lbl, topic_title) in enumerate(assembled.toc_entries, start=1):
            row = toc_tbl.add_row()
            row.cells[0].text = str(idx)
            row.cells[1].text = unit_lbl
            row.cells[2].text = topic_title
        doc.add_page_break()

    # ── Main Content ──
    current_unit: str | None = None
    for idx, sec in enumerate(assembled.sections, start=1):
        if sec.unit_name != current_unit:
            current_unit = sec.unit_name
            doc.add_heading(current_unit, level=1)

        doc.add_heading(f"{idx}. {sec.topic_name}", level=2)

        for block in sec.blocks:
            if block.kind == "heading":
                doc.add_heading(block.text, level=3)
            elif block.kind == "paragraph":
                p = doc.add_paragraph()
                _add_md_runs(p, block.text)
            elif block.kind == "bullet":
                p = doc.add_paragraph(style="List Bullet")
                _add_md_runs(p, block.text)
            elif block.kind == "callout":
                tbl = doc.add_table(rows=1, cols=1)
                c = tbl.cell(0, 0)
                _set_cell_shading(c, "FFFBEB")
                p = c.paragraphs[0]
                _add_md_runs(p, block.text)
                doc.add_paragraph().paragraph_format.space_after = Pt(2)
            elif block.kind == "code":
                tbl = doc.add_table(rows=1, cols=1)
                c = tbl.cell(0, 0)
                _set_cell_shading(c, "F8FAFC")
                p = c.paragraphs[0]
                r = p.add_run(block.text)
                r.font.name = "Courier New"
                r.font.size = Pt(8.5)
                doc.add_paragraph().paragraph_format.space_after = Pt(2)
            elif block.kind == "math":
                tbl = doc.add_table(rows=1, cols=1)
                c = tbl.cell(0, 0)
                _set_cell_shading(c, "EEF2FF")
                p = c.paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                r = p.add_run(block.text)
                r.italic = True
                r.font.name = "Courier New"
                r.font.size = Pt(9.5)
            elif block.kind == "table" and block.headers:
                n_cols = len(block.headers)
                tbl = doc.add_table(rows=1, cols=n_cols)
                tbl.style = "Table Grid"
                _set_repeat_table_header(tbl.rows[0])
                for ci, h in enumerate(block.headers):
                    c = tbl.rows[0].cells[ci]
                    _set_cell_shading(c, "EEF2FF")
                    r = c.paragraphs[0].add_run(h)
                    r.bold = True
                for row_vals in block.rows:
                    row = tbl.add_row()
                    for ci in range(n_cols):
                        row.cells[ci].text = row_vals[ci] if ci < len(row_vals) else ""
                doc.add_paragraph().paragraph_format.space_after = Pt(3)

            elif block.kind == "figure":
                if 1 <= block.figure_index <= len(sec.figures):
                    fig = sec.figures[block.figure_index - 1]
                    if fig.png_bytes is not None:
                        p_img = doc.add_paragraph()
                        p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        p_img.paragraph_format.keep_with_next = True
                        width_in = 5.6
                        if fig.width_px and fig.height_px and fig.height_px > fig.width_px:
                            width_in = min(5.0, 3.8 * (fig.width_px / fig.height_px))
                        p_img.add_run().add_picture(BytesIO(fig.png_bytes), width=Inches(width_in))
                        p_cap = doc.add_paragraph()
                        p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        cr = p_cap.add_run(fig.caption)
                        cr.italic = True
                        cr.font.size = Pt(8.5)
                        cr.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
                    elif fig.fallback_text:
                        p_fb = doc.add_paragraph()
                        fr = p_fb.add_run(fig.fallback_text)
                        fr.italic = True
                        fr.font.size = Pt(9)

    # ── References ──
    if assembled.references:
        doc.add_page_break()
        doc.add_heading("References", level=1)
        for ref in assembled.references:
            p = doc.add_paragraph()
            br = p.add_run(f"[Source {ref.ref_number}] ")
            br.bold = True
            p.add_run(ref.citation_label)

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
