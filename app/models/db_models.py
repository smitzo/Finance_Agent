"""
SQLAlchemy ORM models.

Tenant-scoped freight data, decisions, and audit trail: the system of record.
"""

from datetime import datetime
from sqlalchemy import (
    Column, String, Integer, Float, Boolean, DateTime, Text, JSON, Numeric,
    ForeignKey, ForeignKeyConstraint, PrimaryKeyConstraint, Enum as SAEnum, UniqueConstraint, Index,
)
from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, relationship, validates
import enum

from app.workflows import FREIGHT_AUDIT


class Base(DeclarativeBase):
    pass


class PartnerFirm(Base):
    __tablename__ = "partner_firms"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_partner_firms_tenant_name"),
    )

    id = Column(String, primary_key=True)
    tenant_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)
    name = Column(String(200), nullable=False)
    firm_type = Column(String(50), nullable=False, default="ca_firm", server_default="ca_firm")
    registration_number = Column(String(80), nullable=True)
    gstin = Column(String(20), nullable=True)
    contact_name = Column(String(120), nullable=False)
    contact_email = Column(String(200), nullable=False)
    contact_phone = Column(String(40), nullable=True)
    status = Column(String(20), nullable=False, default="active", server_default="active")
    created_at = Column(DateTime, default=datetime.utcnow)

    companies = relationship("Company", back_populates="ca_partner_firm")


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (
        UniqueConstraint("tenant_id", "legal_name", name="uq_companies_tenant_legal_name"),
    )

    id = Column(String, primary_key=True)
    tenant_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)
    legal_name = Column(String(200), nullable=False)
    display_name = Column(String(160), nullable=False)
    gstin = Column(String(20), nullable=True)
    country = Column(String(2), nullable=False, default="IN", server_default="IN")
    timezone = Column(String(60), nullable=False, default="Asia/Kolkata", server_default="Asia/Kolkata")
    billing_email = Column(String(200), nullable=False)
    status = Column(String(20), nullable=False, default="active", server_default="active")
    ca_partner_firm_id = Column(String, ForeignKey("partner_firms.id"), nullable=True)
    # When true, members other than workspace admins must sign in through OpenID Connect.
    sso_required = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime, default=datetime.utcnow)

    ca_partner_firm = relationship("PartnerFirm", back_populates="companies")
    users = relationship("AppUser", back_populates="company")


class AppUser(Base):
    __tablename__ = "app_users"
    __table_args__ = (
        UniqueConstraint("tenant_id", "username", name="uq_app_users_tenant_username"),
        Index("ix_app_users_tenant_role", "tenant_id", "role"),
        # People sign in with their email alone, so an email belongs to one account.
        Index("uq_app_users_email_lower", func.lower(text("email")), unique=True),
    )

    id = Column(String, primary_key=True)
    tenant_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)
    company_id = Column(String, ForeignKey("companies.id"), nullable=True)
    username = Column(String(80), nullable=False)
    display_name = Column(String(120), nullable=False)
    email = Column(String(200), nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(30), nullable=False, default="user", server_default="user")  # viewer | user | manager | admin
    status = Column(String(20), nullable=False, default="active", server_default="active")
    created_at = Column(DateTime, default=datetime.utcnow)

    company = relationship("Company", back_populates="users")


class UserSession(Base):
    """Opaque bearer session. Only the SHA-256 of the token is stored.

    Bootstrap (environment) identities have no app_users row, so the identity
    is snapshotted here and ``user_id`` is optional.
    """

    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("ix_user_sessions_tenant_user", "tenant_id", "user_id"),
    )

    token_hash = Column(String(64), primary_key=True)
    tenant_id = Column(String(64), nullable=False)
    user_id = Column(String, ForeignKey("app_users.id", ondelete="CASCADE"), nullable=True)
    username = Column(String(80), nullable=False)
    display_name = Column(String(120), nullable=False)
    email = Column(String(200), nullable=True)
    role = Column(String(30), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    last_seen_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)


class AuthHandoff(Base):
    """Short-lived, single-use sign-in state: OIDC login state and SSO tickets.

    Only a SHA-256 of the handed-out value is stored.
    """

    __tablename__ = "auth_handoffs"

    value_hash = Column(String(64), primary_key=True)
    kind = Column(String(20), nullable=False)          # oidc_state | sso_ticket
    data = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    consumed_at = Column(DateTime, nullable=True)


# Reference data (loaded from seed)

class Carrier(Base):
    __tablename__ = "carriers"
    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "id", name="pk_carriers"),
        UniqueConstraint("tenant_id", "carrier_code", name="uq_carriers_tenant_code"),
        Index("ix_carriers_tenant_status", "tenant_id", "status"),
    )

    id = Column(String, nullable=False)
    tenant_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)
    name = Column(String, nullable=False)
    carrier_code = Column(String(10), nullable=False)
    gstin = Column(String(20))
    bank_account = Column(String(50))
    status = Column(String(20), default="active")
    onboarded_on = Column(String(20))


class CarrierContract(Base):
    __tablename__ = "carrier_contracts"
    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "id", name="pk_carrier_contracts"),
        ForeignKeyConstraint(["tenant_id", "carrier_id"], ["carriers.tenant_id", "carriers.id"],
                             name="fk_carrier_contracts_carrier"),
        Index("ix_contracts_tenant_carrier_status", "tenant_id", "carrier_id", "status"),
    )

    id = Column(String, nullable=False)
    tenant_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)
    carrier_id = Column(String, nullable=False)
    effective_date = Column(String(20), nullable=False)
    expiry_date = Column(String(20), nullable=False)
    status = Column(String(20), default="active")
    notes = Column(Text)
    rate_card = Column(JSON, nullable=False)
    extra_charges = Column(JSON(none_as_null=True), nullable=True)   # [{type, amount, always}]
    volumetric_divisor = Column(Float, nullable=True)                # cm³ per kg


class Shipment(Base):
    __tablename__ = "shipments"
    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "id", name="pk_shipments"),
        ForeignKeyConstraint(["tenant_id", "carrier_id"], ["carriers.tenant_id", "carriers.id"],
                             name="fk_shipments_carrier"),
        ForeignKeyConstraint(["tenant_id", "contract_id"], ["carrier_contracts.tenant_id", "carrier_contracts.id"],
                             name="fk_shipments_contract"),
        Index("ix_shipments_tenant_carrier_lane", "tenant_id", "carrier_id", "lane"),
    )

    id = Column(String, nullable=False)
    tenant_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)
    carrier_id = Column(String, nullable=False)
    contract_id = Column(String, nullable=True)
    lane = Column(String(30), nullable=False)
    shipment_date = Column(String(20))
    status = Column(String(30))
    total_weight_kg = Column(Float)
    volume_m3 = Column(Float, nullable=True)
    extra_services = Column(JSON(none_as_null=True), nullable=True)  # types of extra charge that were used
    notes = Column(Text)


class BillOfLading(Base):
    __tablename__ = "bills_of_lading"
    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "id", name="pk_bills_of_lading"),
        ForeignKeyConstraint(["tenant_id", "shipment_id"], ["shipments.tenant_id", "shipments.id"],
                             name="fk_bills_of_lading_shipment"),
        Index("ix_bols_tenant_shipment", "tenant_id", "shipment_id"),
    )

    id = Column(String, nullable=False)
    tenant_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)
    shipment_id = Column(String, nullable=False)
    delivery_date = Column(String(20))
    actual_weight_kg = Column(Float)
    notes = Column(Text)


# ── Transactional data ────────────────────────────────────────────────────────

class FreightBillStatus(str, enum.Enum):
    pending = "pending"
    processing = "processing"
    awaiting_review = "awaiting_review"
    approved = "approved"
    disputed = "disputed"
    rejected = "rejected"
    failed = "failed"


# What a line says, as the transporter printed it. The audit's results are the other columns.
LINE_INPUT_FIELDS = (
    "lr_number", "vehicle_number", "shipment_reference", "lane", "billed_weight_kg", "rate_per_kg",
    "billing_unit", "base_charge", "fuel_surcharge", "extra_charges",
)


# A long bill can have hundreds of issues; lists show the worst, its evidence has all.
SUMMARY_ISSUES = 20


def evidence_issues(evidence: dict | None) -> list[dict]:
    """The errors, then the warnings, among the saved findings."""
    issues = [
        {"code": f["code"], "severity": f["severity"], "message": f.get("message"), **({"line": f["line"]} if f.get("line") else {})}
        for f in (evidence or {}).get("findings") or [] if f.get("severity") in ("error", "warn")
    ]
    return sorted(issues, key=lambda issue: issue["severity"] != "error")


class FreightBill(Base):
    """A transporter's bill. Charges, weight, shipment and lane are the totals of
    its lines; GST and the total are charged once per bill."""
    __tablename__ = "freight_bills"
    __table_args__ = (
        Index("ix_freight_bills_tenant_risk", "tenant_id", "status", "risk_score"),
        PrimaryKeyConstraint("tenant_id", "id", name="pk_freight_bills"),
        UniqueConstraint("tenant_id", "carrier_id", "bill_number", name="uq_freight_bills_tenant_carrier_bill_number"),
        UniqueConstraint("tenant_id", "workflow_type", "idempotency_key", name="uq_freight_bills_tenant_workflow_idempotency"),
        Index("ix_freight_bills_tenant_status_created", "tenant_id", "status", "created_at"),
        # Duplicate lookups; must match app.services.duplicates.normalized_column.
        Index("ix_freight_bills_tenant_bill_number_norm", "tenant_id",
              text("regexp_replace(upper(bill_number), '[^A-Z0-9]', '', 'g')")),
    )

    id = Column(String, nullable=False)
    tenant_id = Column(String(64), nullable=False, default="default", server_default="default")
    workflow_type = Column(String(50), nullable=False, default=FREIGHT_AUDIT, server_default=FREIGHT_AUDIT)
    idempotency_key = Column(String(100), nullable=True)
    carrier_id = Column(String, nullable=True)
    carrier_name = Column(String, nullable=False)
    bill_number = Column(String, nullable=False)
    bill_date = Column(String(20))
    shipment_reference = Column(String, nullable=True)
    lane = Column(String(30))
    billed_weight_kg = Column(Float)
    # Money is stored exactly; the ORM hands floats to rules and JSON.
    rate_per_kg = Column(Numeric(12, 4, asdecimal=False))
    billing_unit = Column(String(20), default="kg")
    base_charge = Column(Numeric(14, 2, asdecimal=False))
    fuel_surcharge = Column(Numeric(14, 2, asdecimal=False))
    extra_charges = Column(JSON(none_as_null=True), nullable=True)   # [{type, amount}] before GST
    gst_amount = Column(Numeric(14, 2, asdecimal=False))
    total_amount = Column(Numeric(14, 2, asdecimal=False))
    approved_amount = Column(Numeric(14, 2, asdecimal=False), nullable=True)
    line_count = Column(Integer, nullable=False, default=1, server_default="1")

    # Processing state
    status = Column(SAEnum(FreightBillStatus), default=FreightBillStatus.pending)
    confidence_score = Column(Float, nullable=True)
    risk_score = Column(Integer, nullable=True)
    decision = Column(String(30), nullable=True)
    decision_reason = Column(Text, nullable=True)
    evidence = Column(JSON, nullable=True)
    # What lists and the dashboard show of the evidence, which can be large. Set with it, never alone.
    payable_amount = Column(Numeric(14, 2, asdecimal=False), nullable=True)
    issues = Column(JSON, nullable=False, default=list, server_default="[]")               # the worst SUMMARY_ISSUES
    issue_codes = Column(ARRAY(Text), nullable=False, default=list, server_default="{}")   # one per issue

    # Human review
    reviewer_decision = Column(String(30), nullable=True)
    reviewer_notes = Column(Text, nullable=True)
    reviewed_by = Column(String(120), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)

    # Dispute resolution
    resolution = Column(String(30), nullable=True)          # credit_note | withdrawn | upheld
    resolution_notes = Column(Text, nullable=True)
    resolved_by = Column(String(120), nullable=True)
    resolved_at = Column(DateTime, nullable=True)

    # LangGraph thread id for resuming
    thread_id = Column(String, nullable=True)
    correlation_id = Column(String(64), nullable=True, index=True)
    celery_task_id = Column(String(64), nullable=True)
    processing_started_at = Column(DateTime, nullable=True)
    processing_completed_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Deleting a bill deletes its lines in the database.
    lines = relationship("FreightBillLine", order_by="FreightBillLine.line_number", lazy="raise",
                         cascade="all, delete-orphan", passive_deletes=True)

    LINE_FIELDS_ON_BILL = tuple(f for f in LINE_INPUT_FIELDS if f not in {"lr_number", "vehicle_number"})

    def __init__(self, lines: list[dict] | None = None, **columns):
        """Every new bill has a line; without ``lines`` it is one line repeating the bill's columns."""
        super().__init__(**columns)
        given = lines or [{field: columns.get(field) for field in self.LINE_FIELDS_ON_BILL}]
        self.lines = [FreightBillLine(line_number=number, **line) for number, line in enumerate(given, start=1)]

    @validates("evidence")
    def _summarise(self, _key: str, evidence: dict | None) -> dict | None:
        issues = evidence_issues(evidence)
        self.issues, self.issue_codes = issues[:SUMMARY_ISSUES], [issue["code"] for issue in issues]
        self.payable_amount = ((evidence or {}).get("settlement") or {}).get("payable")
        return evidence


class FreightBillLine(Base):
    """One lorry receipt on a bill, before GST, and what the audit decided about it."""
    __tablename__ = "freight_bill_lines"
    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "freight_bill_id", "line_number", name="pk_freight_bill_lines"),
        ForeignKeyConstraint(["tenant_id", "freight_bill_id"], ["freight_bills.tenant_id", "freight_bills.id"],
                             name="fk_freight_bill_lines_bill", ondelete="CASCADE"),
        Index("ix_freight_bill_lines_shipment", "tenant_id", "shipment_reference"),
        # Earlier bills of a lorry receipt; must match app.services.duplicates.normalized_column.
        Index("ix_freight_bill_lines_receipt", "tenant_id", text("regexp_replace(upper(lr_number), '[^A-Z0-9]', '', 'g')")),
    )

    tenant_id = Column(String(64), nullable=False)
    freight_bill_id = Column(String, nullable=False)
    line_number = Column(Integer, nullable=False)

    lr_number = Column(String(60), nullable=True)
    vehicle_number = Column(String(20), nullable=True)
    shipment_reference = Column(String, nullable=True)
    lane = Column(String(30), nullable=True)
    billed_weight_kg = Column(Float, nullable=True)
    rate_per_kg = Column(Numeric(12, 4, asdecimal=False), nullable=True)
    billing_unit = Column(String(20), nullable=True)
    base_charge = Column(Numeric(14, 2, asdecimal=False), nullable=True)
    fuel_surcharge = Column(Numeric(14, 2, asdecimal=False), nullable=True)
    extra_charges = Column(JSON(none_as_null=True), nullable=True)

    # Set by the audit; the four amounts add up to the line's charges.
    contract_id = Column(String, nullable=True)
    outcome = Column(String(20), nullable=True)      # pay | pay_agreed | hold | cannot_verify
    payable_amount = Column(Numeric(14, 2, asdecimal=False), nullable=True)
    disputed_amount = Column(Numeric(14, 2, asdecimal=False), nullable=True)
    held_amount = Column(Numeric(14, 2, asdecimal=False), nullable=True)
    unverified_amount = Column(Numeric(14, 2, asdecimal=False), nullable=True)
    charges = Column(JSON(none_as_null=True), nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "freight_bill_id"], ["freight_bills.tenant_id", "freight_bills.id"],
                             name="fk_audit_logs_freight_bill"),
        Index("ix_audit_logs_tenant_bill_created", "tenant_id", "freight_bill_id", "created_at"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)
    freight_bill_id = Column(String, nullable=False)
    event = Column(String(80), nullable=False)
    detail = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class ScoringPolicyVersion(Base):
    __tablename__ = "scoring_policy_versions"
    tenant_id = Column(String(64), primary_key=True)
    version = Column(Integer, primary_key=True)
    config = Column(JSON, nullable=False)
    created_by = Column(String(120), nullable=False)
    reason = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
