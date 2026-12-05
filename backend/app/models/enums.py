"""Allowed values for status-like columns.

The database enforces these with CHECK constraints; these enums give the same values names in
Python, so code says LeadStatus.QUALIFIED instead of the easy-to-mistype text "qualified".
They are StrEnums: a member IS its text value, so it can be stored in and compared with
text columns directly (LeadStatus.QUALIFIED == "qualified").

tests/integration/test_enums_match_db.py checks every enum against the live CHECK constraints.
"""

from __future__ import annotations

from enum import StrEnum


# --- People ---------------------------------------------------------------
class StaffRole(StrEnum):
    ADMIN = "admin"
    MANAGER = "manager"
    COUNSELLOR = "counsellor"


# --- Programmes -----------------------------------------------------------
class ProgrammeLevel(StrEnum):
    UG = "ug"
    PG = "pg"
    DIPLOMA = "diploma"
    CERTIFICATE = "certificate"
    EXECUTIVE = "executive"


class ProgrammeMode(StrEnum):
    ONLINE = "online"
    HYBRID = "hybrid"
    CAMPUS = "campus"
    DISTANCE = "distance"


class Qualification(StrEnum):
    TENTH = "10th"
    TWELFTH = "12th"
    DIPLOMA = "diploma"
    GRADUATE = "graduate"
    POSTGRADUATE = "postgraduate"


# --- Qualification configuration ------------------------------------------
class Dimension(StrEnum):
    ELIGIBILITY = "eligibility"
    BUDGET = "budget"
    AUTHORITY = "authority"
    NEED = "need"
    TIMELINE = "timeline"
    PROFILE = "profile"


class ValueType(StrEnum):
    CHOICE = "choice"
    NUMBER = "number"
    TEXT = "text"
    DATE = "date"
    BOOLEAN = "boolean"


class QuestionChannel(StrEnum):
    ANY = "any"
    WHATSAPP = "whatsapp"
    VOICE = "voice"
    SMS = "sms"
    EMAIL = "email"
    WEBCHAT = "webchat"


class ConfigStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    RETIRED = "retired"


class OverrideEffect(StrEnum):
    MIN_TIER = "min_tier"
    MAX_TIER = "max_tier"
    CLOSE = "close"


class Tier(StrEnum):
    """Tiers an override rule can set."""

    HOT = "hot"
    WARM = "warm"
    NURTURE = "nurture"
    COLD = "cold"


class LeadTier(StrEnum):
    """Tiers a lead can have (adds disqualified)."""

    HOT = "hot"
    WARM = "warm"
    NURTURE = "nurture"
    COLD = "cold"
    DISQUALIFIED = "disqualified"


# --- Outreach configuration -----------------------------------------------
class OutboundChannel(StrEnum):
    """Channels for templates and cadence steps."""

    WHATSAPP = "whatsapp"
    SMS = "sms"
    EMAIL = "email"
    VOICE = "voice"


class ApprovalStatus(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    REJECTED = "rejected"


class CampaignStatus(StrEnum):
    DRAFT = "draft"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"


# --- Leads ----------------------------------------------------------------
class LeadStatus(StrEnum):
    NEW = "new"
    EXCLUDED = "excluded"
    READY = "ready"
    IN_OUTREACH = "in_outreach"
    ENGAGED = "engaged"
    QUALIFIED = "qualified"
    NURTURE = "nurture"
    UNRESPONSIVE = "unresponsive"
    WITH_COUNSELLOR = "with_counsellor"
    ENROLLED = "enrolled"
    CLOSED = "closed"


class ConsentChannel(StrEnum):
    VOICE = "voice"
    WHATSAPP = "whatsapp"
    SMS = "sms"
    EMAIL = "email"
    ALL = "all"


class ImportKind(StrEnum):
    LEADS = "leads"
    CRM_HISTORY = "crm_history"


class ImportStatus(StrEnum):
    PREVIEWED = "previewed"
    IMPORTED = "imported"
    FAILED = "failed"


class ConsentStatus(StrEnum):
    GRANTED = "granted"
    WITHDRAWN = "withdrawn"


# --- Outreach -------------------------------------------------------------
class EnrollmentStatus(StrEnum):
    ACTIVE = "active"
    STOPPED = "stopped"
    COMPLETED = "completed"


class ConversationChannel(StrEnum):
    """Channels for conversations and touchpoints (adds webchat)."""

    WHATSAPP = "whatsapp"
    SMS = "sms"
    EMAIL = "email"
    WEBCHAT = "webchat"
    VOICE = "voice"


class ConversationStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class Direction(StrEnum):
    OUTBOUND = "outbound"
    INBOUND = "inbound"


class TouchpointStatus(StrEnum):
    QUEUED = "queued"
    SENDING = "sending"  # migration 0005: claimed by a worker, provider call in progress
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    CLICKED = "clicked"
    REPLIED = "replied"
    ANSWERED = "answered"
    NO_ANSWER = "no_answer"
    BUSY = "busy"
    FAILED = "failed"
    BOUNCED = "bounced"
    CANCELLED = "cancelled"


class MessageSender(StrEnum):
    STUDENT = "student"
    AGENT = "agent"
    COUNSELLOR = "counsellor"
    SYSTEM = "system"


class ContentType(StrEnum):
    TEXT = "text"
    BUTTON = "button"
    MEDIA = "media"
    TEMPLATE = "template"


class CallOutcome(StrEnum):
    ANSWERED = "answered"
    NO_ANSWER = "no_answer"
    BUSY = "busy"
    FAILED = "failed"
    VOICEMAIL = "voicemail"
    TRANSFERRED = "transferred"


# --- Qualification --------------------------------------------------------
class AnswerSource(StrEnum):
    CONVERSATION = "conversation"
    CALL = "call"
    CRM_IMPORT = "crm_import"
    CRM_NOTE = "crm_note"
    COUNSELLOR = "counsellor"


class EligibilityStatus(StrEnum):
    ELIGIBLE = "eligible"
    NOT_ELIGIBLE = "not_eligible"
    NEEDS_REVIEW = "needs_review"


class EligibilityCheckedBy(StrEnum):
    RULES_ENGINE = "rules_engine"
    COUNSELLOR = "counsellor"


class Sentiment(StrEnum):
    POSITIVE = "positive"
    NEUTRAL = "neutral"
    NEGATIVE = "negative"
    OPT_OUT = "opt_out"


class ScoreTrigger(StrEnum):
    ANSWER = "answer"
    MESSAGE = "message"
    CALL = "call"
    CLICK = "click"
    SILENCE = "silence"
    TIME = "time"
    DISPOSITION = "disposition"
    IMPORT = "import"
    CONFIG_CHANGE = "config_change"
    MANUAL = "manual"


# --- Counsellor workflow --------------------------------------------------
class AssignmentStatus(StrEnum):
    ACTIVE = "active"
    REASSIGNED = "reassigned"
    COMPLETED = "completed"


class DispositionType(StrEnum):
    CONNECTED = "connected"
    NO_ANSWER = "no_answer"
    CALL_BACK_LATER = "call_back_later"
    APPLICATION_STARTED = "application_started"
    FEE_PAID = "fee_paid"
    ENROLLED = "enrolled"
    NOT_INTERESTED = "not_interested"
    ENROLLED_ELSEWHERE = "enrolled_elsewhere"
    NOT_ELIGIBLE = "not_eligible"
    WRONG_NUMBER = "wrong_number"
    REVISIT_LATER = "revisit_later"


class ScoreFeedback(StrEnum):
    TOO_HIGH = "too_high"
    TOO_LOW = "too_low"
    CORRECT = "correct"


class CallbackStatus(StrEnum):
    PENDING = "pending"
    DONE = "done"
    MISSED = "missed"
    CANCELLED = "cancelled"


class CallbackRequestedVia(StrEnum):
    WHATSAPP = "whatsapp"
    VOICE = "voice"
    EMAIL = "email"
    WEBCHAT = "webchat"
    COUNSELLOR = "counsellor"


# --- Integration, audit, knowledge base -----------------------------------
class SyncSystem(StrEnum):
    CRM = "crm"
    WHATSAPP = "whatsapp"
    TELEPHONY = "telephony"
    VOICE_AI = "voice_ai"
    SMS = "sms"
    EMAIL = "email"
    LLM = "llm"


class SyncDirection(StrEnum):
    PUSH = "push"
    PULL = "pull"


class SyncStatus(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    RETRYING = "retrying"


class ActorType(StrEnum):
    USER = "user"
    AGENT = "agent"
    SYSTEM = "system"


class KbSourceType(StrEnum):
    UPLOAD = "upload"
    URL = "url"
    FAQ = "faq"
    MANUAL = "manual"


class KbStatus(StrEnum):
    PROCESSING = "processing"
    ACTIVE = "active"
    FAILED = "failed"
    ARCHIVED = "archived"
