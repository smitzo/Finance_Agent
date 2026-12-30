"""
Application Configuration
==========================
All settings loaded from environment variables with sensible defaults.
Use a .env file locally; inject real secrets via environment in production.
"""

from __future__ import annotations
from functools import lru_cache
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DATABASE_URL = "postgresql+asyncpg://freight:freight_pass@localhost:5432/freight_db"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Application
    app_name: str = "Freight Bill Processor"
    debug: bool = False
    log_level: str = "INFO"
    log_dir: str = "logs"
    log_file_name: str = "app.log"
    log_max_bytes: int = 5_242_880  # 5 MB
    log_backup_count: int = 5

    # Database — async driver required
    database_url: str = DEFAULT_DATABASE_URL
    # Per-process SQLAlchemy pool. Lower both on small hosted databases: every
    # API and worker process opens its own pool (plus the checkpoint pool).
    db_pool_size: int = 10
    db_max_overflow: int = 20

    # Durable worker and checkpoint infrastructure
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"
    celery_task_always_eager: bool = False
    checkpoint_pool_size: int = 5
    # Queue recovery: the API re-publishes work from PostgreSQL when queue
    # messages are lost (a memory-only broker restarts, or a publish fails).
    # Pending bills untouched for the pending window get a new message;
    # processing bills (audit or reviewer resume) untouched for the stall
    # window get theirs again. Claims are atomic, so duplicates are skipped.
    queue_recovery_enabled: bool = True
    queue_recovery_interval_seconds: int = 60
    queue_recovery_pending_seconds: int = 300
    queue_recovery_stall_seconds: int = 900
    queue_recovery_batch: int = 100
    # Deletes checkpoints that no pending, processing or awaiting-review bill uses.
    checkpoint_prune_interval_seconds: int = 3600

    # Multi-tenancy
    default_tenant_id: str = "default"

    # Workspace accounts use DB users and bearer sessions. The only identity
    # from the environment is the shared demo login below, restricted to the
    # demo workspace; BOOTSTRAP_AUTH_ENABLED=false turns it off.
    bootstrap_auth_enabled: bool = True
    session_ttl_hours: int = 12
    reserved_tenant_ids: str = "default,demo,admin,api,www"
    # Comma-separated browser origins allowed to call the API directly. The
    # bundled frontend uses a same-origin /api proxy and needs none.
    cors_allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    # Sign-in throttling, counted per API process. Failed sign-ins lock one
    # account for the window (the public demo login is exempt); every sign-in
    # and sign-up attempt also counts against the client address.
    login_failures_per_account: int = 10
    login_failure_window_seconds: int = 900
    login_attempts_per_client: int = 30
    login_client_window_seconds: int = 300
    signups_per_client: int = 10
    signup_window_seconds: int = 3600
    # Looser budgets per forwarding network (see app/services/throttle.py) and
    # per account across clients, so forged addresses do not multiply attempts.
    login_attempts_per_network: int = 300
    signups_per_network: int = 60
    login_failures_per_account_all_clients: int = 100
    # API-wide limits per client per minute, and the request-body cap.
    api_requests_per_minute: int = 600
    api_writes_per_minute: int = 120
    api_network_requests_per_minute: int = 3000
    max_request_bytes: int = 2_000_000
    # Bills one workspace may add per rolling 24 hours (protects the shared
    # queue, database and model budget); the demo workspace has a total cap.
    workspace_bills_per_day: int = 2000
    demo_workspace_max_bills: int = 1000
    # The shared demo is reset to fresh data at sign-in once it is this old.
    demo_reset_hours: int = 6
    demo_tenant_id: str = "demo"
    demo_username: str = "demo"
    demo_password: str = "demo"

    # OpenID Connect single sign-on (optional; enabled when issuer and client ID are set).
    # The redirect URI is this API's /auth/oidc/callback as the browser reaches it,
    # e.g. https://app.example.com/api/auth/oidc/callback behind the bundled proxy.
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_redirect_uri: str = ""
    oidc_provider_name: str = "SSO"
    oidc_scopes: str = "openid email profile"
    # Where the browser lands after SSO (the operator app's origin).
    frontend_url: str = "http://127.0.0.1:3000"

    @property
    def oidc_enabled(self) -> bool:
        return bool(self.oidc_issuer and self.oidc_client_id and self.oidc_redirect_uri)

    # OpenAI model path (optional). Without a key, deterministic fallbacks run.
    openai_api_key: str = ""
    llm_openai_model: str = "gpt-5.4-mini"
    llm_timeout_seconds: float = 20.0
    llm_max_retries: int = 2
    llm_reasoning_effort: str = ""           # sent only when set, e.g. "low"
    llm_max_completion_tokens: int = 1024
    llm_explain_auto_decisions: bool = False # model explanations only for human-facing outcomes
    llm_debug_payloads: bool = False
    llm_circuit_breaker_cooldown_seconds: int = 60

    # Graph backend
    graph_backend: str = "neo4j"            # "neo4j" | "memory"
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = ""
    neo4j_database: str = "neo4j"
    neo4j_max_connection_pool_size: int = 50

    # Agent thresholds
    auto_approve_threshold: float = 0.85     # confidence >= this → auto_approve
    dispute_threshold: float = 0.40          # confidence <= this → dispute (not just flag)

    # Audit tolerances (rupees / kg / percent)
    total_abs_tolerance: float = 1.0         # total must equal base + fsc + gst within this
    charge_abs_tolerance: float = 1.0        # rounding allowance on base, FSC and GST
    charge_pct_tolerance: float = 0.1        # percent allowance on base charge
    rate_overcharge_tolerance_pct: float = 0.25
    weight_abs_tolerance_kg: float = 10.0
    weight_small_load_tolerance_pct: float = 2.0
    weight_rounding_tolerance_kg: float = 1.0
    weight_pct_tolerance: float = 0.5

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str | None) -> str:
        """
        Prevent empty DATABASE_URL values in .env from crashing startup.
        If blank, fall back to local default.
        """
        if value is None:
            return DEFAULT_DATABASE_URL
        if isinstance(value, str) and not value.strip():
            return DEFAULT_DATABASE_URL
        return value

    @field_validator("debug", mode="before")
    @classmethod
    def normalize_debug(cls, value: bool | str | None) -> bool:
        if isinstance(value, bool):
            return value
        if value is None:
            return False
        normalized = str(value).strip().lower()
        if normalized in {"1", "true", "yes", "on", "debug"}:
            return True
        if normalized in {"0", "false", "no", "off", "release", "prod", "production"}:
            return False
        return False


@lru_cache
def get_settings() -> Settings:
    return Settings()
