#!/usr/bin/env python3
"""
Build unified DOCX-first master suite (+ LibreOffice PDF exports) from the
current verified Markdown sources, keeping originals intact (Rule 16).
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
import argparse
import pymupdf  # PyMuPDF
import psycopg2

PANDOC = r"C:\Users\eluithi\AppData\Local\Pandoc\pandoc.EXE"
SOFFICE = r"C:\Program Files\LibreOffice\program\soffice.com"
REF_DOCX = r"E:\SUITE\docs\POLYDIM_MASTER_REFERENCE.docx"
HISTORICO_DIR = r"E:\SUITE\docs\_HISTORICO"

JOBS = [
    {
        "id": "tesis_doctoral",
        "src_md": r"E:\SUITE\docs\TESIS_DOCTORAL_TOMO_COMPLETO.md",
        "out_docx": r"E:\SUITE\docs\TESIS_DOCTORAL_TOMO_COMPLETO.docx",
        "out_pdf": r"E:\SUITE\docs\TESIS_DOCTORAL_TOMO_COMPLETO.pdf",
        "title": "Tesis Doctoral — Sistemas Tensoriales, Variedad de Stiefel y POLYDIM-EinsofOS",
        "lang": "es",
        "toc": True,
        "backup_pdf": False,
    },
    {
        "id": "whitebook_v1550",
        "src_md": r"E:\SUITE\docs\POLYDIM_EINSOFOS_ENTERPRISE_WHITEBOOK_V1550.md",
        "out_docx": r"E:\SUITE\docs\POLYDIM_EINSOFOS_ENTERPRISE_WHITEBOOK_V1550.docx",
        "out_pdf": r"E:\SUITE\docs\POLYDIM_EINSOFOS_ENTERPRISE_WHITEBOOK_V1550.pdf",
        "title": "POLYDIM-EinsofOS Enterprise Whitebook V1550",
        "lang": "es",
        "toc": True,
        "backup_pdf": True,
    },
    {
        "id": "paper_v1550",
        "src_md": r"E:\SUITE\docs\Paper_V1550_POLYDIM.md",
        "out_docx": r"E:\SUITE\docs\Paper_V1550_POLYDIM.docx",
        "out_pdf": r"E:\SUITE\docs\Paper_V1550_POLYDIM.pdf",
        "title": "POLYDIM V1550 — Continuous Geometric Reasoning & Zero-Copy Tensor Substrate",
        "lang": "en",
        "toc": True,
        "backup_pdf": False,
    },
    {
        "id": "paper_v2027",
        "src_md": r"E:\SUITE\docs\paper_V2027_Polydim_Einsof.md",
        "out_docx": r"E:\SUITE\docs\paper_V2027_Polydim_Einsof.docx",
        "out_pdf": r"E:\SUITE\docs\paper_V2027_Polydim_Einsof.pdf",
        "title": "POLYDIM-EinsofOS V2027 — Overflow-Safe Stiefel Geometry & Evidence-Anchored Protocols",
        "lang": "en",
        "toc": False,
        "backup_pdf": True,
    },
    {
        "id": "teoria_talos_einsof3",
        "src_md": r"E:\PMTP\docs\TEORIA_TALOS_ISA_V2_EINSOF3_2026_12.md",
        "out_docx": r"E:\PMTP\docs\TEORIA_TALOS_ISA_V2_EINSOF3_2026_12.docx",
        "out_pdf": r"E:\PMTP\docs\TEORIA_TALOS_ISA_V2_EINSOF3_2026_12.pdf",
        "title": "Teoría — TALOS-ISA v2, Retracción Polar-Gauge y EINSOF-3 OPTION Y",
        "lang": "es",
        "toc": True,
        "backup_pdf": False,
    },
    {
        "id": "practica_talos_einsof3",
        "src_md": r"E:\PMTP\docs\PRACTICA_TALOS_ISA_V2_EINSOF3_2026_12.md",
        "out_docx": r"E:\PMTP\docs\PRACTICA_TALOS_ISA_V2_EINSOF3_2026_12.docx",
        "out_pdf": r"E:\PMTP\docs\PRACTICA_TALOS_ISA_V2_EINSOF3_2026_12.pdf",
        "title": "Práctica — TALOS-ISA v2, stiefel_hardened.py y Flota Kaggle EINSOF-3 OPTION Y",
        "lang": "es",
        "toc": True,
        "backup_pdf": False,
    },
]

NAVY = RGBColor(0x0F, 0x17, 0x2A)
BLUE = RGBColor(0x03, 0x69, 0xA1)
SLATE = RGBColor(0x33, 0x41, 0x55)
MUTED = RGBColor(0x64, 0x74, 0x8B)
FONT = "Segoe UI"


def add_page_number_field(paragraph):
    run = paragraph.add_run()
    run.font.name = FONT
    run.font.size = Pt(8.5)
    run.font.color.rgb = MUTED
    fld_begin = parse_xml(r'<w:fldChar %s w:fldCharType="begin"/>' % nsdecls("w"))
    instr = parse_xml(r'<w:instrText %s xml:space="preserve"> PAGE </w:instrText>' % nsdecls("w"))
    fld_sep = parse_xml(r'<w:fldChar %s w:fldCharType="separate"/>' % nsdecls("w"))
    fld_end = parse_xml(r'<w:fldChar %s w:fldCharType="end"/>' % nsdecls("w"))
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_sep)
    run._r.append(fld_end)


def set_para_bottom_border(para, color_hex="0369A1", sz="8"):
    pPr = para._p.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'  <w:bottom w:val="single" w:sz="{sz}" w:space="4" w:color="{color_hex}"/>'
        f'</w:pBdr>'
    )
    pPr.append(pBdr)


def build_reference_docx(path: str) -> None:
    doc = docx.Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(2.0)
    sec.bottom_margin = Cm(2.0)
    sec.left_margin = Cm(2.0)
    sec.right_margin = Cm(2.0)

    hdr = sec.header.paragraphs[0]
    hdr.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    rh = hdr.add_run("Independent Research · POLYDIM-EinsofOS Research Initiative")
    rh.font.name = FONT
    rh.font.size = Pt(8.5)
    rh.font.color.rgb = MUTED

    ftr = sec.footer.paragraphs[0]
    ftr.alignment = WD_ALIGN_PARAGRAPH.CENTER
    rf = ftr.add_run("Documento maestro DOCX · Página ")
    rf.font.name = FONT
    rf.font.size = Pt(8.5)
    rf.font.color.rgb = MUTED
    add_page_number_field(ftr)

    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(10.0)
    normal.font.color.rgb = NAVY
    normal.paragraph_format.space_after = Pt(5)
    normal.paragraph_format.line_spacing = 1.16

    for lvl, sz, col, sb, sa, border in [
        ("Heading 1", 17.5, NAVY, 16, 6, True),
        ("Heading 2", 13.5, BLUE, 13, 4, True),
        ("Heading 3", 11.2, SLATE, 10, 3, False),
        ("Heading 4", 10.2, SLATE, 8, 2, False),
    ]:
        st = styles[lvl]
        st.font.name = FONT
        st.font.size = Pt(sz)
        st.font.bold = True
        st.font.color.rgb = col
        st.paragraph_format.space_before = Pt(sb)
        st.paragraph_format.space_after = Pt(sa)
        st.paragraph_format.keep_with_next = True
        if border:
            # Add bottom border to Heading 1/2 style XML
            pPr = st._element.get_or_add_pPr()
            hex_c = "0F172A" if lvl == "Heading 1" else "0369A1"
            pBdr = parse_xml(
                f'<w:pBdr {nsdecls("w")}>'
                f'  <w:bottom w:val="single" w:sz="{"12" if lvl == "Heading 1" else "6"}" w:space="3" w:color="{hex_c}"/>'
                f'</w:pBdr>'
            )
            pPr.append(pBdr)

    if "Source Code" in styles:
        sc = styles["Source Code"]
        sc.font.name = "Consolas"
        sc.font.size = Pt(8.3)
        sc.font.color.rgb = NAVY

    # Ensure core styles exist cleanly
    doc.add_paragraph("Template", style="Normal")
    doc.save(path)


def preprocess_markdown(src_md: str, lang: str) -> str:
    txt = open(src_md, "rb").read().decode("utf-8", errors="replace")
    txt = txt.replace("\r\n", "\n")

    # Sanitize pre-existing XML-illegal control bytes (e.g., \x07pprox -> \approx)
    txt = txt.replace("\x07pprox", "\\approx")
    txt = txt.replace("\x07", "\\a")
    txt = txt.replace("\x08", "\\b")
    txt = txt.replace("\x0c", "\\f")
    txt = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", txt)

    # Render \begin{proof}...\end{proof} cleanly for Pandoc DOCX output
    proof_lbl = "**Demostración.**" if lang == "es" else "**Proof.**"
    txt = re.sub(r"(?m)^\s*\\begin\{proof\}\s*$", f"\n> {proof_lbl}\n>", txt)
    txt = re.sub(r"(?m)^\s*\\end\{proof\}\s*$", "\n> ∎\n", txt)

    # Clean stray inline \begin{proof} or \end{proof}
    txt = txt.replace("\\begin{proof}", proof_lbl).replace("\\end{proof}", "∎")

    # Ensure unindented single-line display math $$...$$ is surrounded by blank lines
    # and convert \tag{...} only inside real display-math lines (never inside prose/code spans).
    out_lines = []
    in_lines = txt.split("\n")
    in_fence = False
    for i, line in enumerate(in_lines):
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            out_lines.append(line)
            continue
        is_display_single = (
            not in_fence
            and stripped.startswith("$$")
            and stripped.endswith("$$")
            and len(stripped) > 4
        )
        if is_display_single and "\\tag{" in line:
            line = re.sub(r"\s*\\tag\{([^}]*)\}", r" \\qquad \\text{(\1)}", line)
            stripped = line.strip()
        if is_display_single and line == stripped:
            if out_lines and out_lines[-1].strip() != "":
                out_lines.append("")
            out_lines.append(line)
            if i + 1 < len(in_lines) and in_lines[i + 1].strip() != "":
                out_lines.append("")
        else:
            out_lines.append(line)
    txt = "\n".join(out_lines)
    return txt


def set_cell_shading(cell, fill_hex: str):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tcPr.append(shd)


def set_cell_margins(cell, top=60, bottom=60, left=90, right=90):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = parse_xml(
        f'<w:tcMar {nsdecls("w")}>'
        f'  <w:top w:w="{top}" w:type="dxa"/>'
        f'  <w:bottom w:w="{bottom}" w:type="dxa"/>'
        f'  <w:left w:w="{left}" w:type="dxa"/>'
        f'  <w:right w:w="{right}" w:type="dxa"/>'
        f'</w:tcMar>'
    )
    tcPr.append(tcMar)


def style_table(tbl):
    tblPr = tbl._tbl.tblPr
    # Add subtle crisp borders and full width
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'  <w:top w:val="single" w:sz="6" w:space="0" w:color="94A3B8"/>'
        f'  <w:bottom w:val="single" w:sz="8" w:space="0" w:color="0F172A"/>'
        f'  <w:left w:val="none"/>'
        f'  <w:right w:val="none"/>'
        f'  <w:insideH w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        f'  <w:insideV w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
        f'</w:tblBorders>'
    )
    existing = tblPr.find(qn("w:tblBorders"))
    if existing is not None:
        tblPr.remove(existing)
    tblPr.append(borders)

    tblW = parse_xml(f'<w:tblW {nsdecls("w")} w:w="5000" w:type="pct"/>')
    oldW = tblPr.find(qn("w:tblW"))
    if oldW is not None:
        tblPr.remove(oldW)
    tblPr.append(tblW)

    for r_idx, row in enumerate(tbl.rows):
        trPr = row._tr.get_or_add_trPr()
        if trPr.find(qn("w:cantSplit")) is None:
            trPr.append(OxmlElement("w:cantSplit"))
        if r_idx == 0:
            if trPr.find(qn("w:tblHeader")) is None:
                trPr.append(OxmlElement("w:tblHeader"))
            for cell in row.cells:
                set_cell_shading(cell, "0F172A")
                set_cell_margins(cell, 75, 75, 85, 85)
                for p in cell.paragraphs:
                    p.paragraph_format.space_before = Pt(0)
                    p.paragraph_format.space_after = Pt(0)
                    for r in p.runs:
                        r.font.name = FONT
                        r.font.size = Pt(8.8)
                        r.font.bold = True
                        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        else:
            bg = "F8FAFC" if r_idx % 2 == 1 else "FFFFFF"
            for cell in row.cells:
                set_cell_shading(cell, bg)
                set_cell_margins(cell, 50, 50, 80, 80)
                for p in cell.paragraphs:
                    p.paragraph_format.space_before = Pt(0)
                    p.paragraph_format.space_after = Pt(0)
                    p.paragraph_format.line_spacing = 1.08
                    for r in p.runs:
                        r.font.name = FONT
                        r.font.size = Pt(8.3)


def polish_docx(path: str, title: str, lang: str) -> dict:
    doc = docx.Document(path)
    doc.core_properties.title = title
    doc.core_properties.author = "Ariel García Traba (Independent Research / POLYDIM-EinsofOS)"
    doc.core_properties.subject = "POLYDIM-EinsofOS DOCX Master Suite (2026-12-24)"
    doc.core_properties.language = "es-AR" if lang == "es" else "en-US"

    for tbl in doc.tables:
        style_table(tbl)

    # Slightly tighten code block font if styled Verbatim/Source
    for p in doc.paragraphs:
        if "Verbatim" in p.style.name or "Source" in p.style.name:
            for r in p.runs:
                r.font.name = "Consolas"
                r.font.size = Pt(7.8)

    doc.save(path)
    raw = open(path, "rb").read()
    return {
        "paragraphs": len(doc.paragraphs),
        "tables": len(doc.tables),
        "bytes": len(raw),
        "sha12": hashlib.sha256(raw).hexdigest()[:12],
    }


def convert_docx_to_pdf(docx_path: str, out_pdf: str, lo_profile_dir: str) -> dict:
    out_dir = os.path.dirname(out_pdf)
    os.makedirs(out_dir, exist_ok=True)
    profile_uri = "file:///" + lo_profile_dir.replace("\\", "/")
    cmd = [
        SOFFICE,
        f"-env:UserInstallation={profile_uri}",
        "--headless",
        "--convert-to", "pdf",
        "--outdir", out_dir,
        docx_path,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if r.returncode != 0 or not os.path.exists(out_pdf):
        raise RuntimeError(f"LibreOffice failed rc={r.returncode} for {docx_path}: {r.stdout}\n{r.stderr}")

    pdf = pymupdf.open(out_pdf)
    pages = len(pdf)
    uri_count = 0
    for pg in pdf:
        for lnk in pg.get_links():
            if lnk.get("uri"):
                uri_count += 1
    raw_dd = 0
    for pg in pdf:
        if "$$" in pg.get_text():
            raw_dd += len(re.findall(r"\$\$", pg.get_text()))
    pdf.close()
    raw = open(out_pdf, "rb").read()
    return {
        "pages": pages,
        "uris": uri_count,
        "raw_dd": raw_dd,
        "bytes": len(raw),
        "sha12": hashlib.sha256(raw).hexdigest()[:12],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="Comma-separated job IDs to rebuild")
    ap.add_argument("--conv-id", default="c5dda04c-4d67-4c11-ae9b-378f3ddf7f24")
    args = ap.parse_args()
    only_set = {x.strip() for x in args.only.split(",") if x.strip()}
    os.makedirs(HISTORICO_DIR, exist_ok=True)
    if not only_set or not os.path.exists(REF_DOCX):
        build_reference_docx(REF_DOCX)
    print(f"REF_DOCX_OK: {REF_DOCX} ({os.path.getsize(REF_DOCX)} B)")

    tmpdir = tempfile.mkdtemp(prefix="polydim_docx_build_")
    lo_profile = os.path.join(tmpdir, "lo_profile")
    os.makedirs(lo_profile, exist_ok=True)

    summary = {}
    try:
        for job in JOBS:
            jid = job["id"]
            if only_set and jid not in only_set:
                continue
            src = job["src_md"]
            out_docx = job["out_docx"]
            out_pdf = job["out_pdf"]

            if job["backup_pdf"] and os.path.exists(out_pdf):
                ts = datetime.datetime.fromtimestamp(os.stat(out_pdf).st_mtime).strftime("%Y%m%d_%H%M")
                bkp = os.path.join(HISTORICO_DIR, f"{os.path.splitext(os.path.basename(out_pdf))[0]}_{ts}.pdf")
                if not os.path.exists(bkp):
                    shutil.copy2(out_pdf, bkp)
                    print(f"  BACKUP: {bkp}")

            pre_md = os.path.join(tmpdir, f"{jid}.md")
            with open(pre_md, "w", encoding="utf-8", newline="\n") as f:
                f.write(preprocess_markdown(src, job["lang"]))

            cmd = [
                PANDOC,
                pre_md,
                "-f", "markdown+tex_math_dollars+pipe_tables+fenced_code_blocks+backtick_code_blocks+autolink_bare_uris",
                "-t", "docx",
                f"--reference-doc={REF_DOCX}",
                "-o", out_docx,
            ]
            if job["toc"]:
                cmd.extend(["--toc", "--toc-depth=2"])
            rp = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if rp.returncode != 0 or not os.path.exists(out_docx):
                raise RuntimeError(f"Pandoc failed rc={rp.returncode} for {jid}: {rp.stderr}")

            d_meta = polish_docx(out_docx, job["title"], job["lang"])
            p_meta = convert_docx_to_pdf(out_docx, out_pdf, lo_profile)
            summary[jid] = {
                "src_md": src,
                "docx": out_docx,
                "pdf": out_pdf,
                "docx_meta": d_meta,
                "pdf_meta": p_meta,
                "pandoc_warnings": len(rp.stderr.splitlines()) if rp.stderr else 0,
            }
            print(
                f"OK {jid:23s} | DOCX={d_meta['bytes']:>8} B ({d_meta['paragraphs']:>4}p, {d_meta['tables']:>2}t, {d_meta['sha12']}) "
                f"| PDF={p_meta['bytes']:>8} B ({p_meta['pages']:>3} pg, {p_meta['uris']:>3} uris, raw_$$={p_meta['raw_dd']}, {p_meta['sha12']})"
            )
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    # Persist in PG16
    conn = psycopg2.connect(dbname="polydim_active_db", user="postgres", host="localhost")
    cur = conn.cursor()
    payload = {
        "verified_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "conv_id": args.conv_id,
        "toolchain": {
            "pandoc": "3.10",
            "libreoffice": "26.8.3.1",
            "python_docx": docx.__version__,
            "pymupdf": pymupdf.__version__,
            "reference_docx": REF_DOCX,
        },
        "documents": summary,
    }
    cur.execute("SELECT value FROM active_vault WHERE category='publications' AND key_name='DOCX_MASTER_SUITE_20261224'")
    prev_row = cur.fetchone()
    if prev_row and only_set:
        prev_payload = json.loads(prev_row[0])
        prev_payload.setdefault("documents", {}).update(summary)
        prev_payload["verified_utc"] = payload["verified_utc"]
        prev_payload["conv_id"] = payload["conv_id"]
        prev_payload["toolchain"] = payload["toolchain"]
        payload = prev_payload
    cur.execute(
        """
        INSERT INTO active_vault (category, key_name, value, updated_at)
        VALUES (%s, %s, %s, NOW())
        ON CONFLICT (category, key_name) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
        """,
        ("publications", "DOCX_MASTER_SUITE_20261224", json.dumps(payload, ensure_ascii=False)),
    )
    conn.commit()
    conn.close()
    print("PERSISTED PG16: publications / DOCX_MASTER_SUITE_20261224")
    return 0


if __name__ == "__main__":
    sys.exit(main())
