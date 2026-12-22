"""Vocabularios cerrados que comparten los contratos y la base de datos."""

from enum import StrEnum


class Role(StrEnum):
    SALES = "SALES"
    TECHNICAL = "TECHNICAL"
    APPROVER = "APPROVER"


class Channel(StrEnum):
    EML = "EML"
    MANUAL = "MANUAL"


class RequestStatus(StrEnum):
    RECEIVED = "RECEIVED"
    PARSED = "PARSED"
    MANUAL_ENTRY = "MANUAL_ENTRY"
    EXTRACTED = "EXTRACTED"
    IN_REVIEW = "IN_REVIEW"
    READY = "READY"
    QUOTED = "QUOTED"
    FAILED = "FAILED"


class DocumentKind(StrEnum):
    EMAIL_BODY = "EMAIL_BODY"
    PDF = "PDF"
    XLSX = "XLSX"
    CSV = "CSV"
    TXT = "TXT"


class ParseStatus(StrEnum):
    OK = "OK"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


class LlmMode(StrEnum):
    LIVE = "LIVE"
    RECORDED = "RECORDED"


class LlmOutcome(StrEnum):
    OK = "OK"
    SCHEMA_ERROR = "SCHEMA_ERROR"
    EVIDENCE_ERROR = "EVIDENCE_ERROR"
    API_ERROR = "API_ERROR"


class Category(StrEnum):
    VALVE = "VALVE"
    PIPE = "PIPE"
    FLANGE = "FLANGE"
    ELBOW = "ELBOW"
    TEE = "TEE"
    REDUCER = "REDUCER"


class AttributeCode(StrEnum):
    """Atributos técnicos reconocidos. El orden es el de presentación."""

    TYPE = "type"
    NPS = "nps"
    NPS_2 = "nps_2"
    CLASS = "class"
    SCHEDULE = "schedule"
    MATERIAL = "material"
    MANUFACTURE = "manufacture"
    ENDS = "ends"
    FACE = "face"
    TRIM = "trim"
    BORE = "bore"
    OPERATION = "operation"
    DESIGN_STD = "design_std"
    DIM_STD = "dim_std"
    CERTIFICATE = "certificate"
    BRAND = "brand"


class LineType(StrEnum):
    PRODUCT = "PRODUCT"
    SERVICE = "SERVICE"


class Uom(StrEnum):
    EA = "EA"
    M = "M"
    KG = "KG"
    M2 = "M2"
    SERVICE = "SERVICE"


class RequirementNature(StrEnum):
    SERVICE = "SERVICE"
    CONSTRAINT = "CONSTRAINT"
    COMMERCIAL = "COMMERCIAL"


class RequirementKind(StrEnum):
    CERTIFICATE = "CERTIFICATE"
    TEST = "TEST"
    COATING = "COATING"
    TRANSPORT = "TRANSPORT"
    STANDARD = "STANDARD"
    DELIVERY = "DELIVERY"
    DISCOUNT_REQUEST = "DISCOUNT_REQUEST"
    OTHER = "OTHER"


class Billing(StrEnum):
    UNDECIDED = "UNDECIDED"
    INCLUDED = "INCLUDED"
    CHARGED = "CHARGED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class ScopeType(StrEnum):
    ALL = "ALL"
    CATEGORY = "CATEGORY"
    ITEMS = "ITEMS"


class SourceType(StrEnum):
    """Origen de un atributo de la solicitud. El del catálogo está en sus propias tablas."""

    CUSTOMER_DOC = "CUSTOMER_DOC"
    RULE = "RULE"
    USER = "USER"


class Verification(StrEnum):
    VERIFIED = "VERIFIED"
    INFERRED = "INFERRED"
    PENDING = "PENDING"


class AttributeDataType(StrEnum):
    ENUM = "ENUM"
    NUMBER = "NUMBER"
    TEXT = "TEXT"


class Criticality(StrEnum):
    CRITICAL = "CRITICAL"
    CONTROLLED = "CONTROLLED"
    INFORMATIVE = "INFORMATIVE"


class CheckResult(StrEnum):
    MATCH = "MATCH"
    EQUIVALENT = "EQUIVALENT"
    NOT_COMPARABLE = "NOT_COMPARABLE"
    MISMATCH = "MISMATCH"
    UNKNOWN = "UNKNOWN"


class Verdict(StrEnum):
    EXACT = "EXACT"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    INCOMPATIBLE = "INCOMPATIBLE"


class EquivalenceRelation(StrEnum):
    EQUIVALENT = "EQUIVALENT"
    NOT_EQUIVALENT = "NOT_EQUIVALENT"


class EquivalenceStatus(StrEnum):
    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    RETIRED = "RETIRED"


class SearchStrategy(StrEnum):
    ATTRIBUTES = "ATTRIBUTES"
    ALIAS = "ALIAS"


class Currency(StrEnum):
    USD = "USD"
    PEN = "PEN"


class PriceStatus(StrEnum):
    VALID = "VALID"
    EXPIRED = "EXPIRED"
    MISSING = "MISSING"


class StockStatus(StrEnum):
    KNOWN = "KNOWN"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


class PriceOrigin(StrEnum):
    PRICE_LIST = "PRICE_LIST"
    MANUAL = "MANUAL"


class ExceptionCode(StrEnum):
    DOC_UNREADABLE = "DOC_UNREADABLE"
    PAGE_WITHOUT_TEXT = "PAGE_WITHOUT_TEXT"
    FORMULA_WITHOUT_VALUE = "FORMULA_WITHOUT_VALUE"
    EXTRACTION_INVALID = "EXTRACTION_INVALID"
    EVIDENCE_NOT_FOUND = "EVIDENCE_NOT_FOUND"
    UNREFERENCED_ROW = "UNREFERENCED_ROW"
    SOURCE_CONFLICT = "SOURCE_CONFLICT"
    MISSING_ATTRIBUTE = "MISSING_ATTRIBUTE"
    NO_CANDIDATE = "NO_CANDIDATE"
    MULTIPLE_EXACT = "MULTIPLE_EXACT"
    TECHNICAL_REVIEW = "TECHNICAL_REVIEW"
    REQUIREMENT_UNMET = "REQUIREMENT_UNMET"
    UOM_MISMATCH = "UOM_MISMATCH"
    NO_PRICE = "NO_PRICE"
    PRICE_EXPIRED = "PRICE_EXPIRED"
    CURRENCY_MISMATCH = "CURRENCY_MISMATCH"
    DISCOUNT_OVER_LIMIT = "DISCOUNT_OVER_LIMIT"
    STOCK_UNKNOWN = "STOCK_UNKNOWN"
    STOCK_INSUFFICIENT = "STOCK_INSUFFICIENT"
    SUSPICIOUS_CONTENT = "SUSPICIOUS_CONTENT"
    DOCUMENT_NOTICE = "DOCUMENT_NOTICE"


class ExceptionStatus(StrEnum):
    OPEN = "OPEN"
    RESOLVED = "RESOLVED"
    DISMISSED = "DISMISSED"


class DecisionType(StrEnum):
    SELECT_PRODUCT = "SELECT_PRODUCT"
    ACCEPT_SUBSTITUTE = "ACCEPT_SUBSTITUTE"
    REJECT_CANDIDATE = "REJECT_CANDIDATE"
    SET_PRICE = "SET_PRICE"
    SET_DISCOUNT = "SET_DISCOUNT"
    EXCLUDE = "EXCLUDE"


class QuoteStatus(StrEnum):
    DRAFT = "DRAFT"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


class QuoteLineStatus(StrEnum):
    QUOTED = "QUOTED"
    NOT_QUOTED = "NOT_QUOTED"


class ActorType(StrEnum):
    USER = "USER"
    SYSTEM = "SYSTEM"
    MODEL = "MODEL"
