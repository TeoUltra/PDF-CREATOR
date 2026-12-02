"""Generatore minimo di PDF di prova con contenuto noto (nessuna dipendenza)."""


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def page_stream(lines: list[tuple[float, float, str]], size: int = 11,
                table: tuple[float, float, int, int, float, float, list[list[str]]] | None = None) -> str:
    """lines: (x, y_dal_basso, testo). table: (x, y_alto, righe, colonne, larghezza_cella, altezza, celle)."""
    out = []
    for x, y, t in lines:
        out.append(f"BT /F1 {size} Tf {x} {y} Td ({_esc(t)}) Tj ET")
    if table:
        x0, ytop, nr, nc, cw, ch, cells = table
        out.append("0.8 w")
        for r in range(nr + 1):
            y = ytop - r * ch
            out.append(f"{x0} {y} m {x0 + nc * cw} {y} l S")
        for c in range(nc + 1):
            x = x0 + c * cw
            out.append(f"{x} {ytop} m {x} {ytop - nr * ch} l S")
        for r in range(nr):
            for c in range(nc):
                out.append(f"BT /F1 10 Tf {x0 + c * cw + 6} {ytop - (r + 1) * ch + 7} Td "
                           f"({_esc(cells[r][c])}) Tj ET")
    return "\n".join(out)


def make_pdf(pages: list[str]) -> bytes:
    """pages: content stream per pagina (A4 in punti, origine in basso a sinistra)."""
    objs: list[bytes] = []
    n = len(pages)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, content in enumerate(pages):
        data = content.encode("latin-1")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>".encode())
        objs.append(b"<< /Length %d >>\nstream\n" % len(data) + data + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{off:010d} 00000 n \n".encode() for off in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


TEXT = [
    "The hydraulic system transmits power by means of a fluid under pressure.",
    "A reservoir stores the fluid and supplies it to the engine driven pump.",
    "The pump delivers fluid to the selector valve and then to the actuators.",
    "Filters remove contaminants that could damage seals and close tolerance parts.",
    "Accumulators store fluid under pressure and dampen pressure surges in the lines.",
]


def sample_document() -> bytes:
    """3 pagine: testo + WARNING + tabella; pagina bianca intenzionale; testo semplice."""
    p1 = [(60, 780 - 18 * i, t) for i, t in enumerate(TEXT)]
    p1 += [(60, 670, "WARNING: Release all hydraulic pressure before opening any line."),
           (60, 650, "CAUTION: Use only the fluid specified for the system.")]
    cells = [["Fluid", "Colour", "Base"], ["MIL-H-5606", "Red", "Mineral"],
             ["Skydrol", "Purple", "Phosphate"], ["Castor", "Blue", "Vegetable"]]
    page1 = page_stream(p1, table=(60, 600, 4, 3, 150, 24, cells)) + "\n" + page_stream([(290, 40, "12-1")])
    page2 = page_stream([(200, 420, "This page intentionally left blank"), (290, 40, "12-2")])
    page3 = page_stream([(60, 780 - 18 * i, t) for i, t in enumerate(TEXT[::-1])] + [(290, 40, "12-3")])
    return make_pdf([page1, page2, page3])
