"""Lectores de documentos: posición exacta, nada omitido en silencio y archivos hostiles."""

import random
import zipfile
from collections.abc import Callable
from datetime import datetime
from email.message import EmailMessage
from io import BytesIO
from pathlib import Path

import pytest
from defusedxml.common import EntitiesForbidden
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.worksheet.worksheet import Worksheet
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import SimpleDocTemplate, Table

from pipequote.contracts.enums import DocumentKind, ExceptionCode, ParseStatus
from pipequote.infrastructure.documents import (
    Email,
    ParsedFile,
    UnreadableFileError,
    identify,
    limits,
    read_email,
    read_file,
)
from pipequote.infrastructure.synthetic.requests import build_s01
from pipequote.services.inspect_files import main as inspect

HEADER = ["Item", "Descripción", "Cant.", "Und."]


def texts(parsed: ParsedFile) -> dict[str, str]:
    return {block.ref: block.text for block in parsed.blocks}


def codes(parsed: ParsedFile) -> list[ExceptionCode]:
    return [warning.code for warning in parsed.warnings]


def noise_image(side: int) -> bytes:
    """PNG que no se puede comprimir: su tamaño depende solo del lado."""
    pixels = random.Random(0).randbytes(side * side * 3)  # noqa: S311
    output = BytesIO()
    Image.frombytes("RGB", (side, side), pixels).save(output, "PNG")
    return output.getvalue()


# Excel ------------------------------------------------------------------------------------------


def book(*edits: Callable[[Worksheet], None]) -> bytes:
    """Un libro con una hoja por función."""
    workbook = Workbook()
    workbook.remove(workbook.worksheets[0])
    for number, edit in enumerate(edits, start=1):
        edit(workbook.create_sheet(f"Hoja{number}"))
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def rows(*values: list[object]) -> Callable[[Worksheet], None]:
    def fill(sheet: Worksheet) -> None:
        for row in values:
            sheet.append(row)

    return fill


def read_book(*edits: Callable[[Worksheet], None]) -> ParsedFile:
    return read_file(DocumentKind.XLSX, book(*edits))


def test_each_row_keeps_its_number_and_column_names() -> None:
    parsed = read_book(
        rows(["Proyecto Norte"], [], HEADER, [1, "Tubo", 60, "m"], [2, "Codo", None, "und"])
    )
    assert texts(parsed) == {
        "S1-R01": "Proyecto Norte",
        "S1-R03": "Item | Descripción | Cant. | Und.",
        "S1-R04": "Item: 1 | Descripción: Tubo | Cant.: 60 | Und.: m",
        "S1-R05": "Item: 2 | Descripción: Codo | Und.: und",
    }
    where = parsed.blocks[2].location
    assert (where.sheet_name, where.row_no, where.page_no) == ("Hoja1", 4, None)


def test_unknown_header_uses_column_letters() -> None:
    parsed = read_book(rows(["Foo", "Bar"], ["Brida A105", "Clase 150"]))
    assert texts(parsed)["S1-R02"] == "A: Brida A105 | B: Clase 150"


def test_a_data_row_is_not_taken_for_a_header() -> None:
    parsed = read_book(rows(["Material A105", "Clase 150", 12], ["Brida WN", "RF", 6]))
    assert texts(parsed)["S1-R02"] == "A: Brida WN | B: RF | C: 6"


def test_second_table_brings_its_own_header() -> None:
    parsed = read_book(
        rows(HEADER, [1, "Tubo", 60, "m"], ["Válvulas"], ["Cant.", "Producto"], [6, "Compuerta"])
    )
    assert list(texts(parsed).values())[-3:] == [
        "Válvulas",
        "Cant. | Producto",
        "Cant.: 6 | Producto: Compuerta",
    ]


def test_merged_cells_do_not_shift_or_repeat_values() -> None:
    def merged(sheet: Worksheet) -> None:
        rows(HEADER, [1, "Tubo", 60, "m"], [2, "Codo", None, "und"])(sheet)
        sheet.merge_cells("C2:C3")  # una cantidad para las dos filas
        sheet["A4"] = "Accesorios"
        sheet.merge_cells("A4:D4")

    found = texts(read_book(merged))
    assert found["S1-R02"] == "Item: 1 | Descripción: Tubo | Cant.: 60 | Und.: m"
    assert found["S1-R03"] == "Item: 2 | Descripción: Codo | Cant.: [unida con C2] | Und.: und"
    assert found["S1-R04"] == "Accesorios"


@pytest.mark.parametrize(
    ("value", "number_format", "expected"),
    [
        (1.2, "0.000", "1.2"),  # Excel lo muestra como 1.200
        (1200, "#,##0", "1200"),
        (0.1 + 0.2, "General", "0.3"),
        (0.75, "# ?/?", "3/4"),
        (1.5, "# ?/?", "1 1/2"),
        (0.123, "# ?/?", "0.123"),  # no es una fracción exacta: no se redondea
        (0.15, "0%", "15 %"),
        (datetime(2026, 4, 3), "d-mmm", "2026-04-03"),  # noqa: DTZ001 - «3/4» convertido en fecha
        ('4"', "General", '4"'),
        (True, "General", "VERDADERO"),
    ],
)
def test_cell_values_are_read_without_formatting(
    value: object, number_format: str, expected: str
) -> None:
    def cell(sheet: Worksheet) -> None:
        sheet["A1"], sheet["B1"] = "valor:", value
        sheet["B1"].number_format = number_format

    assert texts(read_book(cell))["S1-R01"] == f"A: valor: | B: {expected}"


def test_formula_without_result_is_reported_with_its_cell() -> None:
    parsed = read_book(rows(HEADER, [1, "Tubo", "=10*6", "m"]))
    assert parsed.status is ParseStatus.PARTIAL
    [warning] = parsed.warnings
    assert warning.code is ExceptionCode.FORMULA_WITHOUT_VALUE
    assert "C2" in warning.detail
    assert warning.location == parsed.blocks[1].location
    assert "Cant.: [fórmula sin resultado]" in parsed.blocks[1].text


def test_file_full_of_unsolved_formulas_is_rejected_as_a_whole() -> None:
    many = [[n, "Tubo", "=1+1", "m"] for n in range(limits.MAX_FORMULA_ROWS + 1)]
    parsed = read_book(rows(HEADER, *many))
    assert parsed.status is ParseStatus.FAILED
    assert "guárdalo" in parsed.warnings[0].detail


def test_hidden_content_is_read_and_reported() -> None:
    def hidden(sheet: Worksheet) -> None:
        rows(HEADER, [1, "Tubo", 60, "m"], [2, "Codo", 4, "und"])(sheet)
        sheet.row_dimensions[3].hidden = True
        sheet.column_dimensions["D"].hidden = True

    def secret(sheet: Worksheet) -> None:
        sheet["A1"] = "Precios internos"
        sheet.sheet_state = "hidden"

    parsed = read_book(hidden, secret)
    assert parsed.status is ParseStatus.OK
    assert texts(parsed)["S1-R03"].startswith("Item: 2")
    assert texts(parsed)["S2-R01"] == "Precios internos"
    [notice] = parsed.warnings
    assert notice.code is ExceptionCode.DOCUMENT_NOTICE
    assert notice.detail == (
        "filas ocultas en «Hoja1»: 3; columnas ocultas en «Hoja1»: D; la hoja «Hoja2» está oculta"
    )


def test_cell_comment_is_part_of_the_row() -> None:
    def commented(sheet: Worksheet) -> None:
        sheet["A1"] = "Tubo"
        sheet["A1"].comment = Comment("solo\nsin costura", "cliente")

    assert texts(read_book(commented))["S1-R01"] == "Tubo [comentario: solo sin costura]"


def test_pictures_in_a_book_are_not_ignored() -> None:
    from openpyxl.drawing.image import Image as Picture

    def with_picture(side: int) -> Callable[[Worksheet], None]:
        def edit(sheet: Worksheet) -> None:
            sheet["A1"] = "Ver imagen"
            sheet.add_image(Picture(BytesIO(noise_image(side))), "B2")

        return edit

    assert codes(read_book(with_picture(20))) == [ExceptionCode.DOCUMENT_NOTICE]
    assert codes(read_book(with_picture(120))) == [ExceptionCode.PAGE_WITHOUT_TEXT]


def test_format_on_the_last_row_does_not_slow_reading() -> None:
    def stretched(sheet: Worksheet) -> None:
        sheet["A1"] = "Tubo"
        sheet["XFD1048576"].number_format = "0.00"

    assert len(read_book(stretched).blocks) == 1


def test_row_limit_rejects_instead_of_truncating(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("pipequote.infrastructure.documents.xlsx.MAX_ROWS", 3)
    parsed = read_book(rows(*[["Tubo", n] for n in range(4)]))
    assert (parsed.status, parsed.blocks) == (ParseStatus.FAILED, [])


# CSV y texto ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "content",
    [
        "Item;Descripción;Cant.\n1;Tubo 1,5;60\n".encode("cp1252"),
        '\ufeffItem,Descripción,Cant.\r\n1,"Tubo 1,5",60\r\n'.encode(),
        "Item\tDescripción\tCant.\n1\tTubo 1,5\t60\n".encode("utf-16"),
    ],
)
def test_csv_separator_and_encoding_are_recognised(content: bytes) -> None:
    found = texts(read_file(identify("lista.csv", content), content))
    assert found["R02"] == "Item: 1 | Descripción: Tubo 1,5 | Cant.: 60"


def test_csv_row_number_is_the_line_where_it_starts() -> None:
    content = b'Cant.;Producto\n1;"Tubo\nsin costura"\n2;Codo\n'
    parsed = read_file(DocumentKind.CSV, content)
    assert [block.location.row_no for block in parsed.blocks] == [1, 2, 4]
    assert parsed.blocks[1].text == "Cant.: 1 | Producto: Tubo sin costura"


def test_text_paragraphs_keep_their_line() -> None:
    parsed = read_file(DocumentKind.TXT, b"\nHola\n\n  6 codos\n2 bridas\n")
    assert [(b.location.row_no, b.text) for b in parsed.blocks] == [
        (2, "Hola"),
        (4, "6 codos\n2 bridas"),
    ]


# PDF --------------------------------------------------------------------------------------------


def drawing(*pages: Callable[[Canvas], object]) -> bytes:
    output = BytesIO()
    canvas = Canvas(output, pagesize=A4)
    for page in pages:
        page(canvas)
        canvas.showPage()
    canvas.save()
    return output.getvalue()


def table_pdf(data: list[list[str]], *, has_grid: bool = True, **options: object) -> bytes:
    output = BytesIO()
    style = [("GRID", (0, 0), (-1, -1), 0.5, "black")] if has_grid else []
    SimpleDocTemplate(output, pagesize=A4).build([Table(data, style=style, **options)])
    return output.getvalue()


def test_pdf_table_rows_have_names_page_and_position() -> None:
    content = table_pdf([HEADER, ["1", 'Tubo 4" SCH 40', "60", "m"], ["2", "Codo", "", "und"]])
    parsed = read_file(DocumentKind.PDF, content)
    assert [block.text for block in parsed.blocks] == [
        "Item | Descripción | Cant. | Und.",
        'Item: 1 | Descripción: Tubo 4" SCH 40 | Cant.: 60 | Und.: m',
        "Item: 2 | Descripción: Codo | Und.: und",
    ]
    boxes = [block.location.bbox for block in parsed.blocks]
    assert all(box is not None for box in boxes)
    tops = [box[1] for box in boxes if box]
    assert tops == sorted(tops)
    assert parsed.status is ParseStatus.OK


def test_pdf_table_continues_on_the_next_page() -> None:
    data = [HEADER, *[[str(n), "Tubo", "6", "m"] for n in range(1, 80)]]
    parsed = read_file(DocumentKind.PDF, table_pdf(data))
    assert parsed.page_count == 3
    assert len(parsed.blocks) == 80
    last = parsed.blocks[-1]
    assert (last.location.page_no, last.text) == (
        3,
        "Item: 79 | Descripción: Tubo | Cant.: 6 | Und.: m",
    )


def test_pdf_table_without_lines_keeps_columns_apart() -> None:
    content = table_pdf(
        [["1", "Tubo", "60"], ["2", "Codo", "4"]], has_grid=False, colWidths=[60, 200, 60]
    )
    parsed = read_file(DocumentKind.PDF, content)
    assert [block.text for block in parsed.blocks] == ["1 | Tubo | 60", "2 | Codo | 4"]


def test_pdf_paragraph_stays_together() -> None:
    def letter(canvas: Canvas) -> None:
        text = canvas.beginText(72, 700)
        text.setFont("Helvetica", 11)
        text.setLeading(13)
        for line in ("Todas las bridas deben incluir", "certificado EN 10204 3.1.", "", "Saludos"):
            text.textLine(line)
        canvas.drawText(text)

    parsed = read_file(DocumentKind.PDF, drawing(letter))
    assert [block.text for block in parsed.blocks] == [
        "Todas las bridas deben incluir\ncertificado EN 10204 3.1.",
        "Saludos",
    ]


def picture(canvas: Canvas, width: float, height: float) -> None:
    canvas.drawImage(ImageReader(BytesIO(noise_image(20))), 0, 0, width, height)


def test_scanned_page_is_reported_and_the_rest_is_read() -> None:
    """Escenario S06."""
    parsed = read_file(
        DocumentKind.PDF,
        drawing(lambda c: c.drawString(72, 700, "Lista de bridas"), lambda c: picture(c, *A4)),
    )
    assert (parsed.status, parsed.page_count) == (ParseStatus.PARTIAL, 2)
    assert texts(parsed) == {"P1-B01": "Lista de bridas"}
    [warning] = parsed.warnings
    assert warning.code is ExceptionCode.PAGE_WITHOUT_TEXT
    assert warning.location is not None
    assert warning.location.page_no == 2


def test_scan_with_a_stamp_of_text_is_also_reported() -> None:
    def stamped(canvas: Canvas) -> None:
        picture(canvas, *A4)
        canvas.drawString(72, 20, "Digitalizado con Scanner")

    def with_logo(canvas: Canvas) -> None:
        picture(canvas, 80, 40)
        canvas.drawString(72, 700, "Lista de bridas")

    assert codes(read_file(DocumentKind.PDF, drawing(stamped))) == [ExceptionCode.PAGE_WITHOUT_TEXT]
    parsed = read_file(DocumentKind.PDF, drawing(with_logo))
    assert (parsed.status, codes(parsed)) == (ParseStatus.OK, [ExceptionCode.DOCUMENT_NOTICE])


def test_pdf_form_fields_are_reported() -> None:
    def form(canvas: Canvas) -> None:
        canvas.drawString(72, 700, "Cantidad:")
        canvas.acroForm.textfield(name="cantidad", value="60", x=150, y=690)

    parsed = read_file(DocumentKind.PDF, drawing(form))
    assert ExceptionCode.PAGE_WITHOUT_TEXT in codes(parsed)
    assert "campos de formulario" in parsed.warnings[0].detail


def test_pdf_with_password_is_explained() -> None:
    output = BytesIO()
    canvas = Canvas(output, encrypt="clave")
    canvas.drawString(72, 700, "Secreto")
    canvas.save()
    parsed = read_file(DocumentKind.PDF, output.getvalue())
    assert parsed.warnings[0].detail == "el PDF tiene contraseña"


# Archivos que no se aceptan ---------------------------------------------------------------------


def zipped(**files: str | bytes) -> bytes:
    output = BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()


def repacked(content: bytes, name: str, data: bytes) -> bytes:
    """Copia de un libro con un archivo interno añadido o cambiado."""
    output = BytesIO()
    with zipfile.ZipFile(BytesIO(content)) as old, zipfile.ZipFile(output, "w") as new:
        for entry in old.namelist():
            if entry != name:
                new.writestr(entry, old.read(entry))
        new.writestr(name, data)
    return output.getvalue()


PLAIN_BOOK = book(rows(["Tubo", 6]))


@pytest.mark.parametrize(
    ("name", "content", "reason"),
    [
        ("plano.dwg", b"AC1032", "tipo de archivo no admitido (.dwg)"),
        ("libro.xlsm", PLAIN_BOOK, "tipo de archivo no admitido (.xlsm)"),
        ("lista", b"texto", "sin extensión"),
        ("vacio.pdf", b"", "vacío"),
        ("falso.pdf", b"MZ\x90\x00", "no es un PDF"),
        ("falso.xlsx", b"%PDF-1.7", "no es un Excel válido"),
        ("falso.xlsx", zipped(**{"word/document.xml": "x"}), "no es un Excel válido"),
        ("falso.xlsx", zipped(**{"[Content_Types].xml": "x"}), "no es un libro"),
        ("clave.xlsx", bytes.fromhex("d0cf11e0a1b11ae1"), "contraseña"),
        ("macros.xlsx", repacked(PLAIN_BOOK, "xl/vbaProject.bin", b"x"), "macros"),
        ("falso.csv", PLAIN_BOOK, "no es texto"),
        ("falso.txt", b"\x00\x01\x02", "no es texto"),
        ("falso.txt", b"%PDF-1.7", "no es texto"),
    ],
)
def test_type_is_checked_by_content(name: str, content: bytes, reason: str) -> None:
    with pytest.raises(UnreadableFileError) as error:
        identify(name, content)
    assert reason in str(error.value)


def test_size_limits() -> None:
    with pytest.raises(UnreadableFileError, match="20 MB"):
        identify("grande.txt", b"a" * (limits.MAX_FILE_BYTES + 1))
    inflated = zipped(
        **{"[Content_Types].xml": "x", "xl/bomb": bytes(limits.MAX_UNZIPPED_BYTES + 1)}
    )
    assert len(inflated) < 100_000
    with pytest.raises(UnreadableFileError, match="descomprimido"):
        identify("bomba.xlsx", inflated)


def test_entity_bomb_is_stopped() -> None:
    entities = "".join(f'<!ENTITY a{n} "{f"&a{n - 1};" * 10}">' for n in range(1, 10))
    xml = (
        f'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a0 "ja">{entities}]>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData><row r="1"><c r="A1" t="str"><v>&a9;</v></c></row></sheetData></worksheet>'
    )
    bomb = repacked(PLAIN_BOOK, "xl/worksheets/sheet1.xml", xml.encode())
    assert read_file(DocumentKind.XLSX, bomb).status is ParseStatus.FAILED
    # La detiene defusedxml antes de expandir nada, no un límite de memoria.
    with pytest.raises(ValueError, match="could not read") as error:
        load_workbook(BytesIO(bomb))
    assert isinstance(error.value.__cause__ or error.value.__context__, EntitiesForbidden)


@pytest.mark.parametrize("kind", [DocumentKind.PDF, DocumentKind.XLSX])
def test_damaged_file_gives_a_notice_and_never_an_error(kind: DocumentKind) -> None:
    """Cambia o corta bytes al azar: el lector responde siempre con un resultado."""
    good = PLAIN_BOOK if kind is DocumentKind.XLSX else table_pdf([HEADER, ["1", "T", "6", "m"]])
    chance = random.Random(7)  # noqa: S311
    for _ in range(40):
        damaged = bytearray(good)
        for _ in range(chance.randint(1, 30)):
            damaged[chance.randrange(len(damaged))] = chance.randrange(256)
        content = bytes(damaged[: chance.randint(len(good) // 2, len(good))])
        parsed = read_file(kind, content)
        assert parsed.blocks or parsed.warnings


# Correo -----------------------------------------------------------------------------------------


def email(body: str | None = "Hola", html: str | None = None) -> EmailMessage:
    message = EmailMessage()
    message["From"] = "Ana <ana@cliente-demo.example>"
    message["Subject"] = "Pedido"
    message["Date"] = "Fri, 18 Dec 2026 09:05:00 -0500"
    if body is not None:
        message.set_content(body)
    if html is not None:
        (message.add_alternative if body is not None else message.set_content)(html, subtype="html")
    return message


def parse(message: EmailMessage) -> Email:
    return read_email(message.as_bytes())


def body_of(message: EmailMessage) -> list[str]:
    return [block.text for block in parse(message).body.blocks]


def test_email_headers_are_read_in_utc() -> None:
    found = parse(email())
    assert (found.sender, found.subject) == ("ana@cliente-demo.example", "Pedido")
    assert found.sent_at is not None
    assert found.sent_at.isoformat() == "2026-12-18T14:05:00+00:00"
    broken = email()
    broken.replace_header("Date", "ayer")
    assert parse(broken).sent_at is None


TABLE = """
<html><head><title>No visible</title><style>p {color: red}</style></head><body>
<p>Estimados,<br>cotizar:</p>
<table><tr><th>Cant.</th><th>Producto</th></tr>
<tr><td><p>6</p></td><td><p>Tubo<br>sin costura</p></td></tr>
<tr><td></td><td>Nota</td></tr></table>
<p>Gracias &amp; saludos</p></body></html>
"""


def test_html_table_survives_even_with_a_text_version() -> None:
    expected = [
        "Estimados,\ncotizar:",
        "Cant. | Producto",
        "Cant.: 6 | Producto: Tubo sin costura",
        "Nota",
        "Gracias & saludos",
    ]
    assert body_of(email("Estimados, cotizar:\n6\nTubo", TABLE)) == expected
    assert body_of(email(None, TABLE)) == expected


def test_text_version_is_preferred_without_tables() -> None:
    assert body_of(email("Texto", "<p>Texto <b>HTML</b></p>")) == ["Texto"]
    assert body_of(email("  \n", "<p>Texto <b>HTML</b></p>")) == ["Texto HTML"]


def test_hidden_html_text_is_kept() -> None:
    assert body_of(email(None, '<p style="display:none">Oculto</p><p>Visible</p>')) == [
        "Oculto",
        "Visible",
    ]


def test_text_after_an_attachment_is_not_lost() -> None:
    """Algunos programas parten el cuerpo alrededor de los adjuntos."""
    message = email("Antes")
    message.add_attachment(b"1;2", maintype="text", subtype="csv", filename="a.csv")
    message.attach(email("Después"))
    last = message.get_payload()[-1]
    for name in ("From", "Subject", "Date"):
        del last[name]
    assert body_of(message) == ["Antes", "Después"]


def test_attachments_and_what_cannot_be_read() -> None:
    message = email()
    message.add_attachment(
        b"1;2", maintype="text", subtype="csv", filename="C:\\x\\..\\..\\lista.csv"
    )
    message.add_attachment("nota", filename="nota.txt")
    message.add_attachment(email("Otro pedido"))
    for side, name in ((10, "logo.png"), (12, "firma.png"), (120, "captura.png")):
        message.add_attachment(
            noise_image(side),
            maintype="image",
            subtype="png",
            filename=name,
            disposition="inline",
            cid=f"<{name}>",
        )
    found = parse(message)
    assert [name for name, _ in found.attachments] == ["lista.csv", "nota.txt"]
    assert [(file.filename, file.code) for file in found.rejected] == [
        ("correo adjunto", ExceptionCode.DOC_UNREADABLE),
        ("captura.png", ExceptionCode.DOC_UNREADABLE),
        ("logo.png, firma.png", ExceptionCode.DOCUMENT_NOTICE),
    ]


def test_wrong_charset_still_gives_text() -> None:
    raw = (
        b"From: a@b.example\nSubject: x\nMIME-Version: 1.0\n"
        b"Content-Type: text/plain; charset=inventado\n\nv\xe1lvula\n"
    )
    assert read_email(raw).body.blocks[0].text == "válvula"


def test_something_else_is_not_an_email() -> None:
    with pytest.raises(UnreadableFileError, match="no parece un correo"):
        read_email(b"%PDF-1.7 cualquier cosa")


# Caso de demostración ---------------------------------------------------------------------------


def test_s01_generator_and_stored_email_say_the_same(root: Path) -> None:
    stored = read_email((root / "data/demo/cases/s01.eml").read_bytes())
    fresh = read_email(build_s01())
    assert (fresh.subject, fresh.sender, fresh.sent_at, fresh.body) == (
        stored.subject,
        stored.sender,
        stored.sent_at,
        stored.body,
    )
    [(name, new)], [(old_name, old)] = fresh.attachments, stored.attachments
    assert name == old_name
    assert read_file(DocumentKind.XLSX, new) == read_file(DocumentKind.XLSX, old)
    assert load_workbook(BytesIO(old)).sheetnames == ["Materiales"]


def test_inspector_shows_blocks_and_problems(
    root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = tmp_path / "plano.dwg"
    other.write_bytes(b"AC1032")
    assert inspect([str(root / "data/demo/cases/s01.eml"), str(other)]) == 0
    shown = capsys.readouterr().out
    assert "S1-R04  Item: 3 | Descripción: Tubo" in shown
    assert "tipo de archivo no admitido" in shown
