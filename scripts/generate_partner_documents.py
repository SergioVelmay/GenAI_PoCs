"""Documentos de partners para el claim-check y el parsing (pasada 3.P): PDF, HTML y Markdown.

Genera `data/documents/<doc_type>/<id>.<ext>` con su sidecar `.metadata.json` (los metadatos que
en la nube irían en el objeto). Son pocos y pequeños, pero con lo que rompe un troceo ingenuo:
**tablas** (precios por zona, comisiones por nivel), títulos y un PDF de dos páginas.

El PDF se escribe a mano (PDF 1.4, Helvetica con WinAnsiEncoding, sin dependencias ni fechas):
la salida es determinista y el test comprueba que lo versionado coincide con lo generado.

Uso:
    uv run python scripts/generate_partner_documents.py           # escribe data/documents/
    uv run python scripts/generate_partner_documents.py --check   # falla si algo no coincide
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "data" / "documents"

# --- PDF mínimo ------------------------------------------------------------------------------

PAGE_W, PAGE_H, MARGIN = 595, 842, 56  # A4 en puntos


def _pdf_text(value: str) -> str:
    raw = value.encode("cp1252")  # WinAnsiEncoding: tildes, eñes y el euro caben en un byte.
    escaped = raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
    return escaped.decode("latin-1")


@dataclass
class _Page:
    ops: list[str] = field(default_factory=list)
    y: float = PAGE_H - MARGIN

    def text(self, x: float, value: str, *, size: int = 11, bold: bool = False) -> None:
        font = "F2" if bold else "F1"
        self.ops.append(f"BT /{font} {size} Tf {x:.0f} {self.y:.0f} Td ({_pdf_text(value)}) Tj ET")

    def line(self, x1: float, y1: float, x2: float, y2: float) -> None:
        self.ops.append(f"{x1:.0f} {y1:.0f} m {x2:.0f} {y2:.0f} l S")

    def heading(self, value: str, size: int = 16) -> None:
        self.y -= size + 6
        self.text(MARGIN, value, size=size, bold=True)
        self.y -= 8

    def paragraph(self, value: str) -> None:
        for row in textwrap.wrap(value, 88):
            self.y -= 15
            self.text(MARGIN, row)
        self.y -= 8

    def table(self, rows: list[list[str]], widths: list[int]) -> None:
        """Rejilla con líneas: el parser con layout la reconoce como tabla; el de texto, no."""
        row_h, left = 20, MARGIN
        right = left + sum(widths)
        top = self.y - 6
        for index, row in enumerate(rows):
            self.y -= row_h
            x = left
            for cell, width in zip(row, widths, strict=True):
                self.text(x + 5, cell, size=10, bold=index == 0)
                x += width
        bottom = top - row_h * len(rows)
        for i in range(len(rows) + 1):
            self.line(left, top - i * row_h, right, top - i * row_h)
        x = left
        for width in [0, *widths]:
            x += width
            self.line(x, top, x, bottom)
        self.y = bottom - 18


def render_pdf(pages: list[_Page], title: str) -> bytes:
    objects: list[bytes] = []
    page_ids = [5 + 2 * i for i in range(len(pages))]
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    for base in ("Helvetica", "Helvetica-Bold"):
        font = f"/Type /Font /Subtype /Type1 /BaseFont /{base} /Encoding /WinAnsiEncoding"
        objects.append(f"<< {font} >>".encode())
    for pid, page in zip(page_ids, pages, strict=True):
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {pid + 1} 0 R >>".encode()
        )
        stream = "\n".join(page.ops).encode("latin-1")
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    info_id = len(objects) + 1
    objects.append(f"<< /Title ({_pdf_text(title)}) /Producer (Genaipocs) >>".encode("latin-1"))

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\n" % (len(objects) + 1, info_id)
    out += b"startxref\n%d\n%%%%EOF\n" % xref
    return bytes(out)


# --- Contenido ---------------------------------------------------------------------------------


def venue_guide_pdf() -> bytes:
    title = "Guía del recinto: Teatro de la Ribera (Sevilla)"
    first = _Page()
    first.heading(title)
    first.paragraph(
        "Ficha técnica que el partner entrega a Genaipocs antes de publicar sesiones. Las zonas, "
        "el aforo y el precio de referencia los fija el partner; el precio final de cada sesión "
        "se muestra en la ficha del evento."
    )
    first.heading("Zonas, aforo y precio de referencia", size=13)
    first.table(
        [
            ["Zona", "Aforo", "Precio", "Accesible"],
            ["Platea", "420", "38 €", "Sí (filas 1-3)"],
            ["Anfiteatro", "180", "29 €", "No"],
            ["Palco lateral", "24", "55 €", "Sí (palco 2)"],
            ["Grada alta", "96", "19 €", "No"],
        ],
        [140, 80, 80, 160],
    )
    first.paragraph(
        "Las sillas de ruedas acceden por la puerta norte, con ascensor hasta la platea. El "
        "acompañante de una persona con movilidad reducida entra gratis en la misma zona."
    )
    second = _Page()
    second.heading("Accesos y horarios", size=13)
    second.table(
        [
            ["Puerta", "Apertura", "Uso"],
            ["Norte", "60 min antes", "Accesible y taquilla"],
            ["Sur", "45 min antes", "Platea y anfiteatro"],
            ["Calle Betis", "30 min antes", "Palcos y grada alta"],
        ],
        [140, 120, 200],
    )
    second.paragraph(
        "No se permite el acceso una vez iniciada la función salvo en el descanso. El "
        "guardarropa cierra 15 minutos después del final."
    )
    return render_pdf([first, second], title)


PARTNER_COMMISSIONS_HTML = """<!DOCTYPE html>
<html lang="es">
<head><meta charset="utf-8"><title>Comisiones para partners</title>
<style>table { border-collapse: collapse; }</style></head>
<body>
<nav>Portal de partners · Genaipocs</nav>
<h1>Comisiones para partners</h1>
<p>La comisión se calcula sobre el importe de cada entrada vendida, sin gastos de gestión.
El nivel se revisa cada trimestre con las ventas del trimestre anterior.</p>
<h2>Niveles</h2>
<table>
  <tr><th>Nivel</th><th>Entradas por trimestre</th><th>Comisión</th><th>Pago</th></tr>
  <tr><td>Inicial</td><td>0 - 999</td><td>12 %</td><td>Mensual</td></tr>
  <tr><td>Plata</td><td>1.000 - 9.999</td><td>10 %</td><td>Quincenal</td></tr>
  <tr><td>Oro</td><td>10.000 o más</td><td>8 %</td><td>Semanal</td></tr>
</table>
<h2>Excepciones</h2>
<ul>
  <li>Las sesiones canceladas por el partner no generan comisión.</li>
  <li>Los reembolsos descuentan la comisión en la liquidación siguiente.</li>
</ul>
<script>console.log("analítica del portal");</script>
</body>
</html>
"""

ACCESSIBILITY_FAQ_MD = """# Accessibility FAQ

Answers for customers who need step-free access or assistance at Genaipocs events.

## Can I bring a companion for free?

Yes, at venues that offer a free companion ticket. Check the venue guide before booking.

## Which venues offer what?

| Venue | Step-free access | Free companion | Hearing loop |
|---|---|---|---|
| Teatro de la Ribera | Yes (north door) | Yes | No |
| Riverside Hall | Yes | No | Yes |
| Old Market Stage | No | Yes | No |

## How do I request assistance?

Write to support at least 48 hours before the session with your order number.
"""


@dataclass(frozen=True)
class PartnerDocument:
    path: str
    content: bytes
    metadata: dict[str, str]


def build_documents() -> list[PartnerDocument]:
    return [
        PartnerDocument(
            "venue_guide/venue-guide-ribera-es.pdf",
            venue_guide_pdf(),
            {
                "language": "es",
                "title": "Guía del recinto: Teatro de la Ribera (Sevilla)",
                "city": "sevilla",
                "venue_id": "venue-ribera",
                "acl": "internal",
            },
        ),
        PartnerDocument(
            "policy/partner-commissions-es.html",
            PARTNER_COMMISSIONS_HTML.encode(),
            {"language": "es", "acl": "internal"},
        ),
        PartnerDocument(
            "faq/faq-accessibility-en.md",
            ACCESSIBILITY_FAQ_MD.encode(),
            {"language": "en", "acl": "public"},
        ),
    ]


def rendered_files() -> dict[Path, bytes]:
    files: dict[Path, bytes] = {}
    for doc in build_documents():
        files[ROOT / doc.path] = doc.content
        sidecar = json.dumps(doc.metadata, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        files[ROOT / f"{doc.path}.metadata.json"] = sidecar.encode()
    return files


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Compara sin escribir")
    args = parser.parse_args()
    files = rendered_files()
    if args.check:
        stale = [p for p, data in files.items() if not p.is_file() or p.read_bytes() != data]
        for path in stale:
            print(f"Desactualizado: {path.relative_to(ROOT.parents[1])}")
        sys.exit(1 if stale else 0)
    for path, data in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    print(f"{len(files)} ficheros en {ROOT.relative_to(ROOT.parents[1])}")


if __name__ == "__main__":
    main()
