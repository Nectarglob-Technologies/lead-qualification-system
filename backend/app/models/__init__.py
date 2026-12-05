"""All database models in schema lq (including the post-baseline migrations).

Importing this package registers every model, so relationships between files resolve and
Alembic sees the complete schema. Import models from here:

    from app.models import Lead, ScoringConfig
"""

from app.models.email import EmailEvent, MailboxSync
from app.models.integration import AuditLog, IntegrationSyncLog
from app.models.knowledge import KbChunk, KbDocument
from app.models.leads import (
    ConsentRecord,
    CrmHistory,
    ImportBatch,
    Lead,
    LeadContactCheck,
    LeadSourceRecord,
    SuppressionEntry,
)
from app.models.outreach import CallRecord, CampaignEnrollment, Conversation, Message, Touchpoint
from app.models.outreach_config import Cadence, CadenceStep, Campaign, MessageTemplate
from app.models.people import StaffCredential, StaffUser
from app.models.programmes import Intake, Offer, Programme, ProgrammeEligibilityRule
from app.models.qualification import (
    AiAnalysis,
    EligibilityResult,
    QualificationAnswer,
    ScoreHistory,
)
from app.models.qualification_config import (
    AnswerOption,
    DataPoint,
    EngagementRule,
    OverrideRule,
    ProgrammeDataPoint,
    Question,
    ScoringConfig,
)
from app.models.whatsapp import WhatsAppIdentity, WhatsAppWebhookEvent
from app.models.workflow import Assignment, Callback, Disposition

__all__ = [
    "AiAnalysis",
    "AnswerOption",
    "Assignment",
    "AuditLog",
    "Cadence",
    "CadenceStep",
    "Callback",
    "CallRecord",
    "Campaign",
    "CampaignEnrollment",
    "ConsentRecord",
    "Conversation",
    "CrmHistory",
    "DataPoint",
    "Disposition",
    "EligibilityResult",
    "EngagementRule",
    "ImportBatch",
    "Intake",
    "IntegrationSyncLog",
    "KbChunk",
    "KbDocument",
    "Lead",
    "LeadContactCheck",
    "LeadSourceRecord",
    "Message",
    "MessageTemplate",
    "Offer",
    "OverrideRule",
    "Programme",
    "ProgrammeDataPoint",
    "ProgrammeEligibilityRule",
    "QualificationAnswer",
    "Question",
    "ScoreHistory",
    "ScoringConfig",
    "StaffCredential",
    "StaffUser",
    "SuppressionEntry",
    "Touchpoint",
    "EmailEvent",
    "MailboxSync",
    "WhatsAppIdentity",
    "WhatsAppWebhookEvent",
]
