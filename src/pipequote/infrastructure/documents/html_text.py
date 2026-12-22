"""Texto de un correo en HTML. Conserva las tablas como filas y no descarta texto oculto."""

from html.parser import HTMLParser

from pipequote.infrastructure.documents.blocks import paragraphs, squash
from pipequote.infrastructure.documents.tables import TableText

_BREAKS = frozenset(
    {"p", "div", "br", "hr", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6"}
    | {"blockquote", "pre", "section", "article"}
)
_IGNORED = frozenset({"script", "style", "title"})


class _Parser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.texts: list[str] = []
        self.data_rows = 0
        self._cells: list[str] = []
        self._in_row = False
        self._outer: list[bool] = []
        self._tables = [TableText()]
        self._ignored: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _IGNORED:
            self._ignored = tag
        elif tag == "table":
            self.flush()
            self._outer.append(self._in_row)
            self._in_row = False
            self._tables.append(TableText())
        elif tag == "tr":
            self.flush()
            self._in_row = True
        elif tag in {"td", "th"}:
            if not self._in_row:
                self.flush()
                self._in_row = True
            self._cells.append("")
        elif tag in _BREAKS:
            self._break(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag == self._ignored:
            self._ignored = None
        elif tag == "table" and self._outer:
            self.flush()
            self._in_row = self._outer.pop()
            self._tables.pop()
        elif tag == "tr":
            self.flush()
            self._in_row = False
        elif tag in _BREAKS:
            self._break(tag)

    def handle_data(self, data: str) -> None:
        if self._ignored is None:
            if not self._cells:
                self._cells.append("")
            # En HTML un salto de línea es solo un espacio; los reales los ponen las etiquetas.
            self._cells[-1] += data.replace("\r", " ").replace("\n", " ")

    def _break(self, tag: str) -> None:
        if self._in_row or tag == "br":
            if self._cells:
                self._cells[-1] += "\n"
        else:
            self.flush()

    def flush(self) -> None:
        """Cierra el párrafo o la fila en curso."""
        cells, self._cells = self._cells, []
        filled = [cell for cell in cells if cell.strip()]
        if len(filled) > 1:
            self.data_rows += 1
            self.texts.append(self._tables[-1].row(dict(enumerate(cells, start=1))))
        elif filled:
            lines = "\n".join(squash(line) for line in filled[0].split("\n"))
            self.texts += [text for _, text in paragraphs(lines)]


def read_html(source: str) -> tuple[list[str], bool]:
    """Los bloques de texto y si el documento contiene alguna tabla con datos."""
    parser = _Parser()
    parser.feed(source)
    parser.close()
    parser.flush()
    return parser.texts, parser.data_rows > 1
