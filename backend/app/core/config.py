"""Application settings.

All settings come from environment variables or the project's .env file, never from code.
This keeps secrets out of Git and lets the same code run on Windows, Linux or in Docker.

Usage:
    from app.core.config import get_settings
    settings = get_settings()
"""

from __future__ import annotations

import re
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root = the folder that contains backend\, frontend\, scripts\ and docs\.
# The backend (pyproject.toml, uv.lock, .venv and .env) lives in backend\.
PROJECT_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = PROJECT_ROOT / "backend"
ENV_FILE = BACKEND_DIR / ".env"
MIN_JWT_SECRET_LENGTH = 32
BLOB_CONTAINER_NAME = re.compile(r"(?=.{3,63}$)[a-z0-9]+(-[a-z0-9]+)*")


class Settings(BaseSettings):
    """Typed settings. Environment variable names are the field names in upper case."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",  # unknown keys in .env are ignored, not errors
    )

    # --- Application ---
    app_name: str = "Lead Qualification Agent"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # --- PostgreSQL ---
    db_host: str = "localhost"
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = "lead_qualification"
    db_user: str = "lq_app"
    db_password: SecretStr = SecretStr("")
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    db_echo: bool = False  # print every SQL statement (debugging only)

    # --- PostgreSQL admin login: schema migrations only (scripts/migrate.ps1) ---
    # Optional. The running application never uses these.
    db_admin_user: str | None = None
    db_admin_password: SecretStr | None = None

    # --- Memurai / Redis ---
    redis_url: str = "redis://localhost:6379/0"

    # --- API server (Step 3) ---
    api_host: str = "127.0.0.1"  # this machine only; change only when deploying
    api_port: int = Field(default=8000, ge=1, le=65535)
    # None = automatic: docs on in development/test, off in production
    api_docs_enabled: bool | None = None
    # Comma-separated browser origins allowed to call the API (empty = none)
    cors_origins: str = ""
    app_public_url: str = ""
    serve_frontend: bool = True

    # --- Logging (Step 3) ---
    log_format: Literal["console", "json"] = "console"
    log_file: str | None = None  # e.g. logs/app.log (rotating); empty = console only

    # --- Paging (Step 3) ---
    page_size_default: int = Field(default=50, ge=1, le=1000)
    page_size_max: int = Field(default=100, ge=1, le=1000)

    # --- Login and tokens (Step 4) ---
    # Signing key for login tokens. Create it with scripts\generate_secret.ps1 (never commit it).
    jwt_secret_key: SecretStr = SecretStr("")
    access_token_minutes: int = Field(default=60, ge=5, le=1440)
    login_max_attempts: int = Field(default=5, ge=1, le=50)  # wrong passwords before locking
    login_lock_minutes: int = Field(default=15, ge=1, le=1440)
    login_rate_limit_per_minute: int = Field(default=10, ge=1, le=1000)  # per client address

    # --- AI model gateway: Azure AI Foundry (Step 5) ---
    # fake = offline answers (default, used by tests); foundry = real calls to your Foundry resource
    ai_provider: Literal["fake", "foundry"] = "fake"
    # Your Foundry resource, e.g. https://my-resource.services.ai.azure.com
    azure_ai_endpoint: str = ""
    azure_ai_api_key: SecretStr = SecretStr("")
    # anthropic = the chat deployment is a Claude model; openai = GPT or another Azure-sold model
    ai_chat_api: Literal["anthropic", "openai"] = "anthropic"
    ai_chat_deployment: str = ""  # deployment name in Foundry (not the model name)
    ai_embed_deployment: str = ""  # e.g. a text-embedding-3-small deployment (1536 dimensions)
    ai_timeout_seconds: float = Field(default=30, ge=1, le=300)
    ai_max_retries: int = Field(default=2, ge=0, le=5)  # temporary errors only (429, 5xx, timeouts)
    ai_max_output_tokens: int = Field(default=1024, ge=16, le=32000)
    # Prices in INR per 1 million tokens, from your Azure pricing (0 = cost not tracked)
    ai_price_chat_input_inr: Decimal = Field(default=Decimal(0), ge=0)
    ai_price_chat_output_inr: Decimal = Field(default=Decimal(0), ge=0)
    ai_price_embed_inr: Decimal = Field(default=Decimal(0), ge=0)
    # Optional daily spending cap in INR (empty = no cap). Kept in Memurai, per India date.
    ai_daily_budget_inr: Decimal | None = Field(default=None, ge=0)

    # --- Knowledge base (Step 15) ---
    kb_max_file_mb: int = Field(default=20, ge=1, le=200)  # largest file that can be uploaded
    kb_max_pages: int = Field(default=300, ge=1, le=5000)  # longest PDF
    kb_chunk_tokens: int = Field(default=400, ge=50, le=2000)  # size of one piece (approx.)
    kb_chunk_overlap: int = Field(default=60, ge=0, le=500)  # tokens repeated between pieces
    kb_upload_dir: str = "uploads/kb"  # originals, kept for re-processing (never committed)
    # Where originals are kept: local = KB_UPLOAD_DIR on this server's disk (one Windows
    # server); blob = an Azure Blob Storage container, signed in with the app's managed identity
    # (needed in Azure Container Apps, whose disk is wiped on every restart).
    kb_storage: Literal["local", "blob"] = "local"
    kb_blob_account_url: str = ""  # https://<storage account>.blob.core.windows.net
    kb_blob_container: str = "kb-originals"
    # Client ID of a user-assigned managed identity; empty = the default Azure sign-in
    # (system-assigned identity in Azure, or "az login" on a developer PC).
    kb_blob_managed_identity_client_id: str = ""
    kb_search_results: int = Field(default=6, ge=1, le=20)  # pieces returned by a search

    # --- Conversation agent (Step 17) ---
    agent_brand_name: str = "Yangpoo"  # used in the agent's opening message
    agent_max_turns: int = Field(default=40, ge=5, le=500)  # student messages before handover
    agent_max_attempts: int = Field(default=2, ge=1, le=5)  # times one question is asked
    agent_kb_answers: bool = True  # answer student questions from the knowledge base (17b)
    agent_kb_passages: int = Field(default=4, ge=1, le=10)  # passages given to the AI
    agent_max_ai_calls: int = Field(default=2, ge=1, le=5)  # AI calls per student message

    # --- CRM connector (C1): Dataverse as a test CRM; others later ---
    # none = no CRM (default; file imports only); fake = in-memory sample CRM (tests);
    # dataverse = Microsoft Dataverse Web API (read-only in C1)
    crm_provider: Literal["none", "fake", "dataverse"] = "none"
    # Write-back to the CRM. Not available yet (C3): true is reported as a setting problem.
    crm_write_back_enabled: bool = False
    crm_page_size: int = Field(default=500, ge=1, le=5000)
    crm_timeout_seconds: float = Field(default=30, ge=1, le=300)
    crm_max_retries: int = Field(default=3, ge=0, le=8)  # reads: 429, 5xx, network errors
    # Environment URL from the Power Platform admin center, e.g. https://yourorg.crm8.dynamics.com
    dataverse_url: str = ""
    dataverse_tenant_id: str = ""  # Entra ID directory (tenant) id
    dataverse_client_id: str = ""  # app registration: application (client) id
    dataverse_client_secret: SecretStr = SecretStr("")
    dataverse_solution: str = "LeadQualificationSandbox"  # unique name of your solution
    dataverse_prefix: str = "yp"  # publisher prefix of that solution
    # Sandbox only: allows dataverse_seed.ps1 to create and delete TEST records
    dataverse_test_data_allowed: bool = False

    # --- WhatsApp Cloud API (Step 21A foundation; disabled until explicitly configured) ---
    whatsapp_enabled: bool = False
    # A separate hard gate: enabling webhook/config support never enables outbound messages.
    whatsapp_live_send_enabled: bool = False
    whatsapp_access_token: SecretStr = SecretStr("")
    whatsapp_app_secret: SecretStr = SecretStr("")
    whatsapp_verify_token: SecretStr = SecretStr("")
    whatsapp_phone_number_id: str = ""
    whatsapp_business_account_id: str = ""
    whatsapp_graph_api_version: str = Field(default="v27.0", pattern=r"^v\d+\.\d+$")
    whatsapp_timeout_seconds: float = Field(default=20, ge=1, le=120)
    # Live messages go only to these numbers (comma separated, E.164) outside production,
    # and in production while WHATSAPP_RECIPIENTS=test.
    whatsapp_test_numbers: str = ""
    # Who may receive live messages in production: test = only WHATSAPP_TEST_NUMBERS (safe for
    # testing in Azure), all = every lead (going live). Outside production always test numbers.
    whatsapp_recipients: Literal["test", "all"] = "test"
    # A queued message older than this is cancelled instead of being sent late.
    whatsapp_max_queue_minutes: int = Field(default=10, ge=1, le=1440)
    # A message left 'sending' this long is marked "delivery unknown" (never sent again).
    whatsapp_sending_timeout_minutes: int = Field(default=10, ge=1, le=1440)
    # Unmatched inbound messages keep their text and number this many days, for review.
    whatsapp_review_days: int = Field(default=7, ge=1, le=90)
    # The business number students see, for the "Chat on WhatsApp" button (+919876543210)
    whatsapp_display_number: str = ""

    # --- Counsellor routing (Part 3) ---
    routing_enabled: bool = True  # assign Hot / handover leads to counsellors automatically
    assignment_sla_minutes: int = Field(default=120, ge=5, le=7 * 24 * 60)

    # --- Privacy retention and operational alerts (Part 4) ---
    retention_raw_days: int = Field(default=90, ge=0, le=3650)
    retention_lead_days: int = Field(default=0, ge=0, le=3650)
    alert_emails: str = ""
    alert_repeat_hours: int = Field(default=6, ge=1, le=168)

    # --- Email through Microsoft 365 / Outlook (Phase A; off until explicitly enabled) ---
    email_enabled: bool = False
    # A separate hard gate: nothing is sent unless this is also true.
    email_live_send_enabled: bool = False
    # Real emails go only to these addresses (comma separated) outside production, and in
    # production while EMAIL_RECIPIENTS=test.
    email_test_recipients: str = ""
    # Who may receive live emails in production: test = only EMAIL_TEST_RECIPIENTS, all = every
    # lead (going live). Outside production always the test recipients.
    email_recipients: Literal["test", "all"] = "test"
    graph_tenant_id: str = ""
    graph_client_id: str = ""
    graph_client_secret: SecretStr = SecretStr("")
    graph_auth_mode: Literal["secret", "certificate", "managed_identity"] = "secret"
    graph_managed_identity_client_id: str = ""
    graph_certificate_path: str = ""
    graph_certificate_password: SecretStr = SecretStr("")
    email_mailbox: str = ""  # the Microsoft 365 mailbox that sends (your work address)
    email_from_name: str = "Yangpoo Admissions"
    email_read_folder: str = "LQA"  # the ONLY folder that is ever read
    email_subject_tag: str = "Yangpoo"  # subjects start "[Yangpoo #REF] ..."
    email_public_base_url: str = "http://127.0.0.1:8000"  # for click / unsubscribe links
    email_link_secret: SecretStr = SecretStr("")
    email_daily_limit: int = Field(default=500, ge=1, le=10000)
    email_max_queue_minutes: int = Field(default=60, ge=1, le=1440)
    email_sending_timeout_minutes: int = Field(default=10, ge=1, le=1440)
    email_click_grace_seconds: int = Field(default=60, ge=0, le=3600)
    email_timeout_seconds: float = Field(default=20, ge=1, le=120)

    @field_validator("ai_daily_budget_inr", mode="before")
    @classmethod
    def _empty_budget_is_none(cls, value):
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator(
        "ai_price_chat_input_inr", "ai_price_chat_output_inr", "ai_price_embed_inr", mode="before"
    )
    @classmethod
    def _empty_price_is_zero(cls, value):
        return "0" if isinstance(value, str) and not value.strip() else value

    @field_validator("azure_ai_endpoint", mode="before")
    @classmethod
    def _normalise_ai_endpoint(cls, value):
        """Accept the resource address, or a Target URI pasted from the Foundry portal."""
        if not isinstance(value, str):
            return value
        text = value.strip().rstrip("/")
        for suffix in (
            "/openai/v1",
            "/anthropic/v1/messages",
            "/anthropic/v1",
            "/anthropic",
            "/models",
            "/openai",
        ):
            if text.lower().endswith(suffix):
                text = text[: -len(suffix)].rstrip("/")
                break
        return text

    @field_validator("dataverse_url", mode="before")
    @classmethod
    def _normalise_dataverse_url(cls, value):
        """Accept the environment URL with a trailing slash or a pasted /api/data/... path."""
        if not isinstance(value, str):
            return value
        text = value.strip().rstrip("/")
        cut = text.lower().find("/api/data")
        if cut != -1:
            text = text[:cut]
        return text

    @field_validator(
        "dataverse_tenant_id", "dataverse_client_id", "dataverse_solution", mode="before"
    )
    @classmethod
    def _strip_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("dataverse_prefix", mode="before")
    @classmethod
    def _normalise_prefix(cls, value):
        return value.strip().lower().rstrip("_") if isinstance(value, str) else value

    @field_validator("ai_chat_deployment", "ai_embed_deployment", mode="before")
    @classmethod
    def _strip_deployment(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: str) -> str:
        return value.upper() if isinstance(value, str) else value

    @field_validator("log_format", mode="before")
    @classmethod
    def _lower_log_format(cls, value: str) -> str:
        return value.lower() if isinstance(value, str) else value

    @field_validator("log_file", mode="before")
    @classmethod
    def _empty_log_file_is_none(cls, value):
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def _check_page_sizes(self) -> Settings:
        if self.page_size_default > self.page_size_max:
            raise ValueError("PAGE_SIZE_DEFAULT cannot be larger than PAGE_SIZE_MAX")
        return self

    @field_validator("redis_url")
    @classmethod
    def _check_redis_url(cls, value: str) -> str:
        if not value.startswith(("redis://", "rediss://")):
            raise ValueError("REDIS_URL must start with redis:// or rediss://")
        return value

    # --- Derived values ---
    @property
    def database_url(self) -> str:
        """SQLAlchemy URL (psycopg 3 driver). User and password are URL-encoded safely."""
        user = quote_plus(self.db_user)
        password = quote_plus(self.db_password.get_secret_value())
        return (
            f"postgresql+psycopg://{user}:{password}@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @property
    def database_url_masked(self) -> str:
        """Same URL with the password hidden, safe to print or log."""
        return (
            f"postgresql+psycopg://{self.db_user}:***@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @property
    def database_admin_url(self) -> str:
        """SQLAlchemy URL for the admin login, used only to run migrations."""
        password_set = (
            self.db_admin_password is not None and self.db_admin_password.get_secret_value() != ""
        )
        if not self.db_admin_user or not password_set:
            raise ValueError(
                "DB_ADMIN_USER and DB_ADMIN_PASSWORD must be set in .env to run migrations"
            )
        user = quote_plus(self.db_admin_user)
        password = quote_plus(self.db_admin_password.get_secret_value())
        return (
            f"postgresql+psycopg://{user}:{password}@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @property
    def psycopg_connect_kwargs(self) -> dict[str, object]:
        """Keyword arguments for psycopg.connect() (no URL encoding needed)."""
        return {
            "host": self.db_host,
            "port": self.db_port,
            "dbname": self.db_name,
            "user": self.db_user,
            "password": self.db_password.get_secret_value(),
            "connect_timeout": 5,
            "application_name": "lead-qualification",
        }

    def check_api_secrets(self) -> None:
        """Raise if the API cannot run safely (called when the API starts)."""
        key = self.jwt_secret_key.get_secret_value()
        if not key:
            raise ValueError(
                "JWT_SECRET_KEY is not set. Run scripts\\generate_secret.ps1 to create one in .env."
            )
        if len(key) < MIN_JWT_SECRET_LENGTH:
            raise ValueError(
                f"JWT_SECRET_KEY is too short ({len(key)} characters; at least "
                f"{MIN_JWT_SECRET_LENGTH} needed). Run scripts\\generate_secret.ps1 --force."
            )

    def ai_config_problems(self) -> list[str]:
        """What is missing for real AI calls (empty list = ready; always empty for 'fake')."""
        if self.ai_provider == "fake":
            return []
        problems = []
        endpoint = self.azure_ai_endpoint
        if not endpoint:
            problems.append("AZURE_AI_ENDPOINT is not set")
        elif not endpoint.startswith("https://"):
            problems.append("AZURE_AI_ENDPOINT must start with https://")
        elif self.ai_chat_api == "anthropic" and ".openai.azure.com" in endpoint.lower():
            problems.append(
                "Claude needs the Foundry address (https://<resource>.services.ai.azure.com), "
                "not the .openai.azure.com address"
            )
        if not self.azure_ai_api_key.get_secret_value():
            problems.append("AZURE_AI_API_KEY is not set")
        if not self.ai_chat_deployment:
            problems.append("AI_CHAT_DEPLOYMENT is not set")
        return problems

    @property
    def kb_upload_path(self) -> Path:
        """KB_UPLOAD_DIR as an absolute folder (relative paths are inside the project)."""
        path = Path(self.kb_upload_dir)
        return path if path.is_absolute() else PROJECT_ROOT / path

    def kb_storage_problems(self) -> list[str]:
        """What is missing for the knowledge-base file storage (empty list = ready)."""
        if self.kb_storage != "blob":
            return []
        problems = []
        url = self.kb_blob_account_url.strip()
        if not url:
            problems.append("KB_BLOB_ACCOUNT_URL is not set")
        elif not url.startswith("https://"):
            problems.append("KB_BLOB_ACCOUNT_URL must start with https://")
        if not BLOB_CONTAINER_NAME.fullmatch(self.kb_blob_container):
            problems.append(
                "KB_BLOB_CONTAINER must be 3-63 lowercase letters, digits and single hyphens"
            )
        return problems

    def crm_config_problems(self) -> list[str]:
        """What is missing or not allowed for the CRM connector (empty list = ready)."""
        problems = []
        if self.crm_write_back_enabled:
            problems.append(
                "CRM_WRITE_BACK_ENABLED must stay false: write-back is not available yet (C3)"
            )
        if self.crm_provider != "dataverse":
            return problems
        url = self.dataverse_url
        if not url:
            problems.append("DATAVERSE_URL is not set")
        elif not url.startswith("https://") or ".dynamics.com" not in url.lower():
            problems.append(
                "DATAVERSE_URL must look like https://yourorg.crm8.dynamics.com "
                "(Power Platform admin center > your environment > Environment URL)"
            )
        if not self.dataverse_tenant_id:
            problems.append("DATAVERSE_TENANT_ID is not set")
        if not self.dataverse_client_id:
            problems.append("DATAVERSE_CLIENT_ID is not set")
        if not self.dataverse_client_secret.get_secret_value():
            problems.append("DATAVERSE_CLIENT_SECRET is not set")
        if not self.dataverse_solution:
            problems.append("DATAVERSE_SOLUTION is not set")
        prefix = self.dataverse_prefix
        if not (2 <= len(prefix) <= 8 and prefix.isalnum() and prefix[0].isalpha()):
            problems.append(
                "DATAVERSE_PREFIX must be 2-8 letters or digits and start with a letter"
            )
        elif prefix == "mscrm":
            problems.append("DATAVERSE_PREFIX cannot be mscrm")
        return problems

    def whatsapp_config_problems(self) -> list[str]:
        """Report missing WhatsApp settings without ever including secret values."""
        if not self.whatsapp_enabled and not self.whatsapp_live_send_enabled:
            return []

        problems = []
        if self.whatsapp_live_send_enabled and not self.whatsapp_enabled:
            problems.append("WHATSAPP_ENABLED must be true when live sending is enabled")
        if not self.whatsapp_app_secret.get_secret_value():
            problems.append("WHATSAPP_APP_SECRET is not set")
        if not self.whatsapp_verify_token.get_secret_value():
            problems.append("WHATSAPP_VERIFY_TOKEN is not set")
        if not self.whatsapp_phone_number_id.strip():
            problems.append("WHATSAPP_PHONE_NUMBER_ID is not set")
        if not self.whatsapp_business_account_id.strip():
            problems.append("WHATSAPP_BUSINESS_ACCOUNT_ID is not set")
        if self.whatsapp_live_send_enabled and not self.whatsapp_access_token.get_secret_value():
            problems.append("WHATSAPP_ACCESS_TOKEN is not set")
        return problems

    def whatsapp_live_send_problems(self) -> list[str]:
        """Extra checks for live sending (receiving webhooks does not depend on these)."""
        problems = list(self.whatsapp_config_problems())
        if not self.whatsapp_live_send_enabled:
            problems.append("WHATSAPP_LIVE_SEND_ENABLED is false")
        if self.whatsapp_test_only:
            if not self.whatsapp_test_number_list:
                problems.append(
                    "WHATSAPP_TEST_NUMBERS is not set (live messages go only to test numbers "
                    "outside production and while WHATSAPP_RECIPIENTS=test)"
                )
            elif self.whatsapp_bad_test_numbers:
                problems.append("WHATSAPP_TEST_NUMBERS has numbers that are not like +919876543210")
        return problems

    def email_config_problems(self) -> list[str]:
        """Missing email settings (never includes secret values). Empty when email is off."""
        if not self.email_enabled and not self.email_live_send_enabled:
            return []
        problems = []
        if self.email_live_send_enabled and not self.email_enabled:
            problems.append("EMAIL_ENABLED must be true when live sending is enabled")
        for name in ("email_mailbox",):
            if not getattr(self, name).strip():
                problems.append(f"{name.upper()} is not set")
        if self.graph_auth_mode != "managed_identity":
            for name in ("graph_tenant_id", "graph_client_id"):
                if not getattr(self, name).strip():
                    problems.append(f"{name.upper()} is not set")
        if self.graph_auth_mode == "secret" and not self.graph_client_secret.get_secret_value():
            problems.append("GRAPH_CLIENT_SECRET is not set")
        elif self.graph_auth_mode == "certificate" and not self.graph_certificate_path.strip():
            problems.append("GRAPH_CERTIFICATE_PATH is not set")
        if len(self.email_link_secret.get_secret_value()) < 32:
            problems.append("EMAIL_LINK_SECRET must be at least 32 characters")
        if not self.email_read_folder.strip():
            problems.append("EMAIL_READ_FOLDER is not set")
        if not self.email_public_base_url.startswith(("http://", "https://")):
            problems.append("EMAIL_PUBLIC_BASE_URL must start with http:// or https://")
        return problems

    def email_live_send_problems(self) -> list[str]:
        problems = list(self.email_config_problems())
        if not self.email_enabled:
            problems.append("EMAIL_ENABLED is false")
        if not self.email_live_send_enabled:
            problems.append("EMAIL_LIVE_SEND_ENABLED is false")
        if self.email_test_only and not self.email_test_recipient_list:
            problems.append(
                "EMAIL_TEST_RECIPIENTS is not set (live emails go only to test recipients "
                "outside production and while EMAIL_RECIPIENTS=test)"
            )
        return problems

    @property
    def email_test_recipient_list(self) -> list[str]:
        return [a.strip().lower() for a in self.email_test_recipients.split(",") if a.strip()]

    @property
    def alert_email_list(self) -> list[str]:
        return [a.strip().lower() for a in self.alert_emails.split(",") if a.strip()]

    @property
    def whatsapp_test_number_list(self) -> list[str]:
        """The test numbers as +digits (spaces and dashes removed)."""
        numbers = []
        for item in self.whatsapp_test_numbers.split(","):
            digits = "".join(c for c in item if c.isdigit())
            if digits:
                numbers.append("+" + digits)
        return numbers

    @property
    def whatsapp_bad_test_numbers(self) -> list[str]:
        return [n for n in self.whatsapp_test_number_list if not 9 <= len(n) <= 16]

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def email_test_only(self) -> bool:
        """Live emails may reach only EMAIL_TEST_RECIPIENTS (outside production, or
        EMAIL_RECIPIENTS=test in production)."""
        return not self.is_production or self.email_recipients == "test"

    @property
    def whatsapp_test_only(self) -> bool:
        """Live WhatsApp messages may reach only WHATSAPP_TEST_NUMBERS."""
        return not self.is_production or self.whatsapp_recipients == "test"

    @property
    def docs_enabled(self) -> bool:
        """API docs: explicit API_DOCS_ENABLED wins; otherwise on except in production."""
        if self.api_docs_enabled is not None:
            return self.api_docs_enabled
        return not self.is_production

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Load settings once and reuse them (call get_settings.cache_clear() in tests)."""
    return Settings()
