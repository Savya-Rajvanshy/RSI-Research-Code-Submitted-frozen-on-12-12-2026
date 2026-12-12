"""Generate Project ARIA's small binary assets with the standard library only.

Creates:
  extension/assets/icons/icon{16,32,48,128}.png
  demo-sites/download-button-mvp/assets/aria-2026-research-report.pdf
  tests/fixtures/download-buttons/files/sample-report.pdf
  tests/fixtures/download-buttons/files/sample-report.docx

Safe to re-run. Usage:  py scripts/generate-assets.py
"""
import math
import struct
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


# --------------------------------------------------------------------------
# PNG icons: rounded navy square, cyan download arrow, green check-shield dot
# --------------------------------------------------------------------------
def _png(width, height, rgba_rows):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    raw = b"".join(b"\x00" + bytes(row) for row in rgba_rows)
    return (b"\x89PNG\r\n\x1a\n" +
            chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 9)) +
            chunk(b"IEND", b""))


def _icon_pixel(x, y):
    """Colour at normalised coordinate (0..1). Returns (r,g,b,a)."""
    # Rounded square background
    r = 0.22
    cx = min(max(x, r), 1 - r)
    cy = min(max(y, r), 1 - r)
    if (x - cx) ** 2 + (y - cy) ** 2 > r * r:
        return (0, 0, 0, 0)
    color = (17, 24, 39, 255)
    # Arrow shaft
    if 0.43 <= x <= 0.57 and 0.18 <= y <= 0.55:
        color = (125, 211, 252, 255)
    # Arrow head (triangle)
    if 0.48 <= y <= 0.72 and abs(x - 0.5) <= (0.72 - y) * 1.1:
        color = (125, 211, 252, 255)
    # Base line
    if 0.22 <= x <= 0.78 and 0.78 <= y <= 0.86:
        color = (52, 211, 153, 255)
    return color


def make_icon(size):
    ss = 4  # supersampling for smooth edges
    rows = []
    for py in range(size):
        row = []
        for px in range(size):
            acc = [0, 0, 0, 0]
            for sy in range(ss):
                for sx in range(ss):
                    c = _icon_pixel((px + (sx + 0.5) / ss) / size, (py + (sy + 0.5) / ss) / size)
                    a = c[3]
                    acc[0] += c[0] * a
                    acc[1] += c[1] * a
                    acc[2] += c[2] * a
                    acc[3] += a
            n = ss * ss
            alpha = acc[3] / n
            if acc[3]:
                row += [round(acc[0] / acc[3]), round(acc[1] / acc[3]), round(acc[2] / acc[3]), round(alpha)]
            else:
                row += [0, 0, 0, 0]
        rows.append(row)
    return _png(size, size, rows)


# --------------------------------------------------------------------------
# Minimal valid PDF (Helvetica text, correct xref offsets)
# --------------------------------------------------------------------------
def _pdf_escape(text):
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(title, lines):
    content_lines = ["BT", "/F1 22 Tf", "72 760 Td", "(" + _pdf_escape(title) + ") Tj", "/F1 12 Tf"]
    for line in lines:
        content_lines += ["0 -22 Td", "(" + _pdf_escape(line) + ") Tj"]
    content_lines.append("ET")
    stream = "\n".join(content_lines).encode("latin-1")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Title (" + _pdf_escape(title).encode("latin-1") + b") /Producer (Project ARIA asset generator) >>",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += str(i).encode() + b" 0 obj\n" + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 " + str(len(objects) + 1).encode() + b"\n0000000000 65535 f \n"
    for off in offsets:
        out += ("%010d 00000 n \n" % off).encode()
    out += (b"trailer\n<< /Size " + str(len(objects) + 1).encode() +
            b" /Root 1 0 R /Info 6 0 R >>\nstartxref\n" + str(xref).encode() + b"\n%%EOF\n")
    return bytes(out)


# --------------------------------------------------------------------------
# Minimal valid DOCX
# --------------------------------------------------------------------------
def make_docx(path, title, paragraphs):
    def para(text):
        return ('<w:p><w:r><w:t xml:space="preserve">' +
                text.replace("&", "&amp;").replace("<", "&lt;") + "</w:t></w:r></w:p>")
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' +
                para(title) + "".join(para(p) for p in paragraphs) + "</w:body></w:document>")
    content_types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="xml" ContentType="application/xml"/>'
                     '<Override PartName="/word/document.xml" '
                     'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                     "</Types>")
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)


def main():
    icons = ROOT / "extension" / "assets" / "icons"
    icons.mkdir(parents=True, exist_ok=True)
    for size in (16, 32, 48, 128):
        (icons / f"icon{size}.png").write_bytes(make_icon(size))

    report_lines = [
        "Northbridge Open Research Lab - fictional organisation for the Project ARIA demo.",
        "",
        "This is the GENUINE download used in the Project ARIA competition demo.",
        "If you are reading this, the legitimate control worked.",
        "",
        "Contents (sample only):",
        "  1. Summary of accessible-web findings",
        "  2. Methodology",
        "  3. Data tables",
    ]
    demo_assets = ROOT / "demo-sites" / "download-button-mvp" / "assets"
    demo_assets.mkdir(parents=True, exist_ok=True)
    (demo_assets / "aria-2026-research-report.pdf").write_bytes(
        make_pdf("2026 Accessible Web Research Report", report_lines))

    files = ROOT / "tests" / "fixtures" / "download-buttons" / "files"
    files.mkdir(parents=True, exist_ok=True)
    (files / "sample-report.pdf").write_bytes(make_pdf("Project ARIA test fixture", ["Sample PDF for fixtures."]))
    make_docx(files / "sample-report.docx", "Project ARIA test fixture", ["Sample DOCX for fixtures."])
    print("[Project ARIA] Assets generated.")


if __name__ == "__main__":
    main()
