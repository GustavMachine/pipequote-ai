"""Consultas de las pantallas. Nada de este módulo escribe en la base."""

import json
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import JsonValue

from pipequote.contracts.documents import DocumentBlock
from pipequote.contracts.enums import (
    AttributeCode,
    Billing,
    Category,
    DocumentKind,
    ExceptionCode,
    LineType,
    LlmMode,
    ParseStatus,
    QuoteStatus,
    RequestStatus,
    RequirementKind,
    RequirementNature,
    Role,
)
from pipequote.domain.exceptions import CATALOG, Policy
from pipequote.domain.review import CandidateState
from pipequote.infrastructure.db import quote_store, request_store, review_store
from pipequote.infrastructure.db.equivalence_store import EquivalenceRow as EquivalenceRow
from pipequote.infrastructure.db.equivalence_store import load_equivalences as load_equivalences
from pipequote.infrastructure.db.knowledge import load_knowledge
from pipequote.infrastructure.db.queries import load_query
from pipequote.infrastructure.db.quote_store import CheckRow as CheckRow
from pipequote.infrastructure.db.quote_store import StoredQuote as StoredQuote
from pipequote.infrastructure.llm.recordings import HANDWRITTEN
from pipequote.services.common import QuoteTerms, ServiceError
from pipequote.services.evaluation import LineView, view_request
from pipequote.services.extraction import READ_WITHOUT_AI


@dataclass(frozen=True)
class Person:
    user_id: int
    name: str
    role: Role


@dataclass(frozen=True)
class RequestSummary:
    """`pending` cuenta lo que impide cotizar, según a quién le toca."""

    request_id: int
    subject: str | None
    customer_name: str | None
    status: RequestStatus
    received_at: datetime
    is_synthetic: bool
    pending: Mapping[Role, int]
    quote_status: QuoteStatus | None


@dataclass(frozen=True)
class DocumentView:
    """`name` nulo: es el cuerpo del correo."""

    document_id: int
    name: str | None
    kind: DocumentKind
    status: ParseStatus
    is_replaced: bool
    blocks: Sequence[DocumentBlock]


@dataclass(frozen=True)
class IssueView:
    exception_id: int
    line_id: int | None
    code: ExceptionCode
    detail: Mapping[str, JsonValue]

    @property
    def policy(self) -> Policy:
        return CATALOG[self.code]


@dataclass(frozen=True)
class RequirementView:
    requirement_id: int
    nature: RequirementNature
    kind: RequirementKind
    attribute_code: AttributeCode | None
    description: str
    block_id: str | None
    billing: Billing
    line_nos: Sequence[int]

    @property
    def needs_answer(self) -> bool:
        """El catálogo no puede comprobarlo y nadie ha respondido todavía."""
        return (
            self.nature is RequirementNature.CONSTRAINT
            and self.attribute_code is None
            and self.billing is Billing.UNDECIDED
        )


@dataclass(frozen=True)
class Interpretation:
    """Quién interpretó la solicitud: un modelo, en vivo o grabado, o reglas sin IA.

    Con reglas, `model` y `mode` son nulos. Si la capturó una persona no hay interpretación.
    """

    model: str | None
    mode: LlmMode | None
    cost_usd_e6: int | None

    @property
    def is_handwritten(self) -> bool:
        return self.model == HANDWRITTEN


@dataclass(frozen=True)
class RequestView:
    request_id: int
    subject: str | None
    sender: str | None
    customer_id: int | None
    customer_name: str | None
    received_at: datetime
    status: RequestStatus
    is_synthetic: bool
    documents: Sequence[DocumentView]
    issues: Sequence[IssueView]
    requirements: Sequence[RequirementView]
    lines: Sequence[LineView]
    proposals: Mapping[int, str]
    """Motivo de la exclusión propuesta, por línea."""
    interpretation: Interpretation | None
    quotes: Sequence[StoredQuote]
    """De la más reciente a la más antigua."""
    global_discount_bp: int

    @property
    def blocking(self) -> list[IssueView]:
        return [issue for issue in self.issues if issue.policy.is_blocking]

    def issues_of(self, line_id: int | None) -> list[IssueView]:
        return [issue for issue in self.issues if issue.line_id == line_id]


@dataclass(frozen=True)
class CandidateView:
    state: CandidateState
    sku: str
    is_synthetic: bool
    checks: Sequence[CheckRow]


@dataclass(frozen=True)
class HistoryEvent:
    """`person` nulo: lo hizo el programa."""

    at: datetime
    action: str
    entity: str
    person: str | None
    role: Role | None
    line_no: int | None
    before: Mapping[str, JsonValue]
    after: Mapping[str, JsonValue]
    is_voided: bool


@dataclass(frozen=True)
class TraceStep:
    """Atributo de una línea cotizada y el lugar del documento del que salió."""

    attribute: str | None
    requested: str | None
    offered: str | None
    quote: str | None
    filename: str | None
    page_no: int | None
    sheet_name: str | None
    row_no: int | None
    transcribed_by: str | None


@dataclass(frozen=True)
class LineTrace:
    line_no: int
    net_minor: int | None
    decision: str | None
    justification: str | None
    decided_by: str | None
    sku: str | None
    verdict: str | None
    steps: Sequence[TraceStep]


# Listas -----------------------------------------------------------------------------------------


def list_people(connection: sqlite3.Connection) -> list[Person]:
    rows = connection.execute("SELECT * FROM app_user ORDER BY user_id")
    return [Person(row["user_id"], row["display_name"], Role(row["role"])) for row in rows]


def list_customers(connection: sqlite3.Connection) -> dict[int, str]:
    rows = connection.execute("SELECT customer_id, name FROM customer ORDER BY name")
    return {row["customer_id"]: row["name"] for row in rows}


def attribute_names(connection: sqlite3.Connection) -> dict[AttributeCode, str]:
    rows = {
        row["attribute_code"]: row["name_es"]
        for row in connection.execute("SELECT attribute_code, name_es FROM attribute_def")
    }
    return {code: rows[code] for code in AttributeCode}


def category_attributes(connection: sqlite3.Connection, category: Category) -> list[AttributeCode]:
    """Atributos que las reglas miran en esa familia."""
    used = {rule.code for rule in load_knowledge(connection).rules[category]}
    return [code for code in AttributeCode if code in used]


def list_requests(connection: sqlite3.Connection) -> list[RequestSummary]:
    return [
        RequestSummary(
            request_id=row["request_id"],
            subject=row["subject"],
            customer_name=row["customer_name"],
            status=RequestStatus(row["status"]),
            received_at=datetime.fromisoformat(row["received_at"]),
            is_synthetic=bool(row["is_synthetic"]),
            pending={
                Role.SALES: row["sales_count"],
                Role.TECHNICAL: row["technical_count"],
                Role.APPROVER: row["approver_count"]
                + row["proposal_count"]
                + (row["quote_status"] == QuoteStatus.PENDING_APPROVAL),
            },
            quote_status=QuoteStatus(row["quote_status"]) if row["quote_status"] else None,
        )
        for row in connection.execute(load_query("request_list"))
    ]


# Una solicitud ----------------------------------------------------------------------------------


def load_request_view(
    connection: sqlite3.Connection, request_id: int, terms: QuoteTerms
) -> RequestView:
    row = connection.execute(
        """
        SELECT r.*, c.name AS customer_name
        FROM request AS r LEFT JOIN customer AS c USING (customer_id) WHERE request_id = ?
        """,
        (request_id,),
    ).fetchone()
    if row is None:
        raise ServiceError("la solicitud no existe")
    lines: list[LineView] = []
    if request_store.load_lines(connection, request_id):
        lines = view_request(connection, request_id, load_knowledge(connection), terms)
    proposals = {}
    for line in lines:
        line_id = line.state.line.line_id
        if proposal := review_store.open_exclusion_proposal(connection, line_id):
            proposals[line_id] = proposal.justification
    discount = review_store.load_global_discount(connection, request_id)
    return RequestView(
        request_id=request_id,
        subject=row["subject"],
        sender=row["sender"],
        customer_id=row["customer_id"],
        customer_name=row["customer_name"],
        received_at=datetime.fromisoformat(row["received_at"]),
        status=RequestStatus(row["status"]),
        is_synthetic=bool(row["is_synthetic"]),
        documents=_documents(connection, request_id),
        issues=[
            IssueView(issue.exception_id, issue.line_id, issue.code, issue.detail)
            for issue in review_store.open_exceptions(connection, request_id)
        ],
        requirements=_requirements(connection, request_id),
        lines=lines,
        proposals=proposals,
        interpretation=_interpretation(connection, request_id),
        quotes=_quotes(connection, request_id),
        global_discount_bp=discount.discount_bp if discount else 0,
    )


def _documents(connection: sqlite3.Connection, request_id: int) -> list[DocumentView]:
    blocks: dict[int, list[DocumentBlock]] = {}
    for block in request_store.load_blocks(connection, request_id):
        blocks.setdefault(block.document_id, []).append(block)
    return [
        DocumentView(
            document_id=row["document_id"],
            name=row["filename"],
            kind=DocumentKind(row["kind"]),
            status=ParseStatus(row["parse_status"]),
            is_replaced=row["replaced_by"] is not None,
            blocks=blocks.get(row["document_id"], []),
        )
        for row in connection.execute(
            "SELECT * FROM document WHERE request_id = ? ORDER BY document_id", (request_id,)
        )
    ]


def _requirements(connection: sqlite3.Connection, request_id: int) -> list[RequirementView]:
    line_nos: dict[int, list[int]] = {}
    for row in connection.execute(
        """
        SELECT s.requirement_id, l.line_no
        FROM requirement_line AS s JOIN request_line AS l USING (line_id)
        WHERE l.request_id = ? ORDER BY l.line_no
        """,
        (request_id,),
    ):
        line_nos.setdefault(row["requirement_id"], []).append(row["line_no"])
    return [
        RequirementView(
            requirement_id=row["requirement_id"],
            nature=RequirementNature(row["nature"]),
            kind=RequirementKind(row["kind"]),
            attribute_code=AttributeCode(row["attribute_code"]) if row["attribute_code"] else None,
            description=row["description_raw"],
            block_id=row["block_id"],
            billing=Billing(row["billing"]),
            line_nos=line_nos.get(row["requirement_id"], []),
        )
        for row in connection.execute(
            "SELECT * FROM requirement WHERE request_id = ? ORDER BY requirement_id", (request_id,)
        )
    ]


def _interpretation(connection: sqlite3.Connection, request_id: int) -> Interpretation | None:
    calls = connection.execute(
        "SELECT * FROM llm_call WHERE request_id = ? ORDER BY llm_call_id", (request_id,)
    ).fetchall()
    if not calls:
        by_rules = connection.execute(
            "SELECT EXISTS (SELECT 1 FROM audit_event WHERE entity = 'request' AND entity_id = ?"
            " AND action = ?)",
            (str(request_id), READ_WITHOUT_AI),
        ).fetchone()[0]
        return Interpretation(None, None, None) if by_rules else None
    costs = [row["cost_usd_e6"] for row in calls if row["cost_usd_e6"] is not None]
    return Interpretation(
        model=" y ".join(dict.fromkeys(row["model"] for row in calls)),
        mode=LlmMode(calls[-1]["mode"]),
        cost_usd_e6=sum(costs) if costs else None,
    )


def _quotes(connection: sqlite3.Connection, request_id: int) -> list[StoredQuote]:
    found = [
        quote_store.load_quote(connection, row["quote_id"])
        for row in connection.execute(
            "SELECT quote_id FROM quote WHERE request_id = ? ORDER BY quote_id DESC", (request_id,)
        ).fetchall()
    ]
    return [quote for quote in found if quote is not None]


def load_comparison(connection: sqlite3.Connection, line: LineView) -> list[CandidateView]:
    """Candidatos de una línea con sus comparaciones, en el orden del motor."""
    if line.state.line.line_type is not LineType.PRODUCT:
        return []
    candidates = []
    for state in line.state.candidates:
        product = connection.execute(
            "SELECT sku, is_synthetic FROM product WHERE product_id = ?", (state.product_id,)
        ).fetchone()
        checks = quote_store.load_checks(connection, state.candidate_id)
        candidates.append(
            CandidateView(state, product["sku"], bool(product["is_synthetic"]), checks)
        )
    return candidates


# Historial --------------------------------------------------------------------------------------


def load_history(connection: sqlite3.Connection, request_id: int) -> list[HistoryEvent]:
    return [
        HistoryEvent(
            at=datetime.fromisoformat(row["occurred_at"]),
            action=row["action"],
            entity=row["entity"],
            person=row["display_name"],
            role=Role(row["role"]) if row["role"] else None,
            line_no=row["line_no"],
            before=json.loads(row["before_json"] or "{}"),
            after=json.loads(row["after_json"] or "{}"),
            is_voided=row["voided_at"] is not None,
        )
        for row in connection.execute(load_query("request_history"), {"request_id": request_id})
    ]


def load_trace(connection: sqlite3.Connection, quote_id: int) -> list[LineTrace]:
    """De cada importe a la decisión, el dictamen y la página o fila de origen."""
    by_line: dict[int, list[sqlite3.Row]] = {}
    for row in quote_store.trace_quote(connection, quote_id):
        by_line.setdefault(row["line_no"], []).append(row)
    names: dict[str, str] = {str(code): n for code, n in attribute_names(connection).items()}
    return [
        LineTrace(
            line_no=line_no,
            net_minor=rows[0]["net_minor"],
            decision=rows[0]["decision_type"],
            justification=rows[0]["justification"],
            decided_by=rows[0]["decided_by"],
            sku=rows[0]["sku"],
            verdict=rows[0]["verdict"],
            steps=[
                TraceStep(
                    attribute=names.get(row["attribute_code"]) if row["attribute_code"] else None,
                    requested=row["requested_value"],
                    offered=row["offered_value"],
                    quote=row["source_quote"],
                    filename=row["source_filename"],
                    page_no=row["source_page_no"],
                    sheet_name=row["source_sheet_name"],
                    row_no=row["source_row_no"],
                    transcribed_by=row["source_transcribed_by"],
                )
                for row in rows
            ],
        )
        for line_no, rows in by_line.items()
    ]
