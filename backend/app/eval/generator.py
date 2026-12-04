"""Generator and loader for 25 multi-document enterprise compliance & operations packets.

Each packet contains an internal SOP, a vendor MSA/DPA, and an operational Runbook
with realistic clauses and seeded cross-document contradictions for evaluation.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import DocumentPacket, PacketDocument

PACKETS_DIR = Path(__file__).resolve().parent / "packets"


@dataclass
class EvalDocumentSpec:
    doc_id: str
    title: str
    doc_type: str
    version: str
    content: str


@dataclass
class SeededContradictionSpec:
    topic_key: str
    doc_a: str
    value_a: str
    doc_b: str
    value_b: str


@dataclass
class EvalPacketSpec:
    packet_id: str
    title: str
    domain: str
    description: str
    documents: list[EvalDocumentSpec]
    seeded_contradictions: list[SeededContradictionSpec]


# 25 distinct enterprise scenarios with realistic SOP / Vendor MSA / SRE Runbook controls
SCENARIO_SPECS: list[dict[str, Any]] = [
    {
        "num": 1,
        "slug": "cloud-hosting-dr",
        "title": "Enterprise Cloud Hosting & Disaster Recovery Governance",
        "domain": "cloud_infrastructure",
        "vendor": "ApexCloud Hosting LLC",
        "system": "Core Ledger Platform",
        "sop_incident": "4 hours",
        "msa_incident": "72 hours",
        "sop_rto": "2 hours",
        "rbk_rto": "8 hours",
        "sop_retention": "7 years",
        "msa_retention": "90 days",
        "msa_uptime": "99.95%",
        "rbk_uptime": "99.5%",
        "sop_patch": "24 hours",
        "msa_patch": "24 hours",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "90 days",
        "msa_subproc": "30 days",
        "sop_backup": "6 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 2,
        "slug": "payments-pci-dss",
        "title": "PCI-DSS Cardholder Payment Gateway Compliance",
        "domain": "payments_security",
        "vendor": "Meridian Pay Systems Inc.",
        "system": "Tokenized Card Vault",
        "sop_incident": "2 hours",
        "msa_incident": "48 hours",
        "sop_rto": "1 hour",
        "rbk_rto": "1 hour",
        "sop_retention": "5 years",
        "msa_retention": "180 days",
        "msa_uptime": "99.99%",
        "rbk_uptime": "99.99%",
        "sop_patch": "24 hours",
        "msa_patch": "14 days",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "365 days",
        "msa_subproc": "60 days",
        "sop_backup": "4 hours",
        "rbk_esc": "10 minutes",
    },
    {
        "num": 3,
        "slug": "healthcare-hipaa-baa",
        "title": "HIPAA Electronic Health Record Vendor BAA Audit",
        "domain": "healthcare_privacy",
        "vendor": "Vanguard Clinical Data Corp.",
        "system": "PHI Exchange Hub",
        "sop_incident": "6 hours",
        "msa_incident": "60 days",
        "sop_rto": "4 hours",
        "rbk_rto": "12 hours",
        "sop_retention": "6 years",
        "msa_retention": "6 years",
        "msa_uptime": "99.9%",
        "rbk_uptime": "99.9%",
        "sop_patch": "48 hours",
        "msa_patch": "48 hours",
        "sop_key_rot": "180 days",
        "rbk_key_rot": "180 days",
        "msa_subproc": "30 days",
        "sop_backup": "6 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 4,
        "slug": "soc2-incident-response",
        "title": "SOC 2 Type II Security Incident Response Alignment",
        "domain": "secops_compliance",
        "vendor": "SentinelOps Managed SOC",
        "system": "Enterprise SIEM Pipeline",
        "sop_incident": "1 hour",
        "msa_incident": "24 hours",
        "sop_rto": "2 hours",
        "rbk_rto": "2 hours",
        "sop_retention": "3 years",
        "msa_retention": "365 days",
        "msa_uptime": "99.95%",
        "rbk_uptime": "99.2%",
        "sop_patch": "12 hours",
        "msa_patch": "12 hours",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "90 days",
        "msa_subproc": "45 days",
        "sop_backup": "12 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 5,
        "slug": "gdpr-data-retention",
        "title": "GDPR EU Customer Data Processing & Retention Packet",
        "domain": "data_privacy",
        "vendor": "EuroVault Analytics GmbH",
        "system": "Customer Identity Graph",
        "sop_incident": "12 hours",
        "msa_incident": "72 hours",
        "sop_rto": "4 hours",
        "rbk_rto": "4 hours",
        "sop_retention": "2 years",
        "msa_retention": "90 days",
        "msa_uptime": "99.9%",
        "rbk_uptime": "99.9%",
        "sop_patch": "72 hours",
        "msa_patch": "72 hours",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "365 days",
        "msa_subproc": "30 days",
        "sop_backup": "24 hours",
        "rbk_esc": "30 minutes",
    },
    {
        "num": 6,
        "slug": "api-gateway-sla",
        "title": "External Partner API Gateway SLA & Runbook Review",
        "domain": "platform_engineering",
        "vendor": "EdgeMesh Transit Inc.",
        "system": "Global Partner API Gateway",
        "sop_incident": "4 hours",
        "msa_incident": "4 hours",
        "sop_rto": "30 minutes",
        "rbk_rto": "4 hours",
        "sop_retention": "1 year",
        "msa_retention": "1 year",
        "msa_uptime": "99.99%",
        "rbk_uptime": "99.5%",
        "sop_patch": "24 hours",
        "msa_patch": "10 days",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "90 days",
        "msa_subproc": "30 days",
        "sop_backup": "6 hours",
        "rbk_esc": "5 minutes",
    },
    {
        "num": 7,
        "slug": "iam-privileged-access",
        "title": "IAM Privileged Access Vault & PAM Controls",
        "domain": "identity_security",
        "vendor": "KeyFortress Identity Ltd.",
        "system": "Zero-Standing-Privilege Broker",
        "sop_incident": "2 hours",
        "msa_incident": "36 hours",
        "sop_rto": "1 hour",
        "rbk_rto": "6 hours",
        "sop_retention": "5 years",
        "msa_retention": "5 years",
        "msa_uptime": "99.95%",
        "rbk_uptime": "99.95%",
        "sop_patch": "24 hours",
        "msa_patch": "24 hours",
        "sop_key_rot": "60 days",
        "rbk_key_rot": "180 days",
        "msa_subproc": "30 days",
        "sop_backup": "4 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 8,
        "slug": "supply-chain-erp",
        "title": "Global Supply Chain ERP Integration Governance",
        "domain": "enterprise_erp",
        "vendor": "OmniChain Logistics Software",
        "system": "Procurement & Fulfillment ERP",
        "sop_incident": "8 hours",
        "msa_incident": "48 hours",
        "sop_rto": "4 hours",
        "rbk_rto": "16 hours",
        "sop_retention": "7 years",
        "msa_retention": "180 days",
        "msa_uptime": "99.9%",
        "rbk_uptime": "99.9%",
        "sop_patch": "48 hours",
        "msa_patch": "48 hours",
        "sop_key_rot": "180 days",
        "rbk_key_rot": "180 days",
        "msa_subproc": "45 days",
        "sop_backup": "12 hours",
        "rbk_esc": "20 minutes",
    },
    {
        "num": 9,
        "slug": "payroll-processing",
        "title": "Global Payroll & HRIS Vendor Control Packet",
        "domain": "hr_finance_ops",
        "vendor": "WorkPulse Payroll Services",
        "system": "Global Disbursement Engine",
        "sop_incident": "4 hours",
        "msa_incident": "72 hours",
        "sop_rto": "3 hours",
        "rbk_rto": "3 hours",
        "sop_retention": "7 years",
        "msa_retention": "1 year",
        "msa_uptime": "99.95%",
        "rbk_uptime": "99.0%",
        "sop_patch": "48 hours",
        "msa_patch": "48 hours",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "90 days",
        "msa_subproc": "60 days",
        "sop_backup": "8 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 10,
        "slug": "zero-trust-vpn",
        "title": "Zero-Trust Network Access (ZTNA) Operations Packet",
        "domain": "network_security",
        "vendor": "BastionNet Access Corp.",
        "system": "Corporate ZTNA Mesh",
        "sop_incident": "2 hours",
        "msa_incident": "2 hours",
        "sop_rto": "1 hour",
        "rbk_rto": "5 hours",
        "sop_retention": "3 years",
        "msa_retention": "90 days",
        "msa_uptime": "99.99%",
        "rbk_uptime": "99.99%",
        "sop_patch": "12 hours",
        "msa_patch": "7 days",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "90 days",
        "msa_subproc": "30 days",
        "sop_backup": "6 hours",
        "rbk_esc": "10 minutes",
    },
    {
        "num": 11,
        "slug": "siem-log-pipeline",
        "title": "Enterprise SIEM & Immutable Telemetry Retention",
        "domain": "security_observability",
        "vendor": "LogStream Defense Inc.",
        "system": "Immutable Audit Log Lake",
        "sop_incident": "3 hours",
        "msa_incident": "24 hours",
        "sop_rto": "2 hours",
        "rbk_rto": "2 hours",
        "sop_retention": "7 years",
        "msa_retention": "365 days",
        "msa_uptime": "99.95%",
        "rbk_uptime": "99.95%",
        "sop_patch": "24 hours",
        "msa_patch": "14 days",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "90 days",
        "msa_subproc": "30 days",
        "sop_backup": "4 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 12,
        "slug": "customer-support-escalation",
        "title": "Tier-3 Enterprise Support & Escalation Governance",
        "domain": "customer_operations",
        "vendor": "DeskBridge CX Cloud",
        "system": "Enterprise Case Routing Desk",
        "sop_incident": "6 hours",
        "msa_incident": "48 hours",
        "sop_rto": "4 hours",
        "rbk_rto": "10 hours",
        "sop_retention": "3 years",
        "msa_retention": "3 years",
        "msa_uptime": "99.9%",
        "rbk_uptime": "99.1%",
        "sop_patch": "72 hours",
        "msa_patch": "72 hours",
        "sop_key_rot": "180 days",
        "rbk_key_rot": "180 days",
        "msa_subproc": "30 days",
        "sop_backup": "12 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 13,
        "slug": "third-party-pentest",
        "title": "Third-Party Vulnerability & Pen-Test Remediation",
        "domain": "appsec_governance",
        "vendor": "RedShield Assurance LLP",
        "system": "Continuous AppSec Portal",
        "sop_incident": "4 hours",
        "msa_incident": "4 hours",
        "sop_rto": "2 hours",
        "rbk_rto": "8 hours",
        "sop_retention": "5 years",
        "msa_retention": "180 days",
        "msa_uptime": "99.9%",
        "rbk_uptime": "99.9%",
        "sop_patch": "24 hours",
        "msa_patch": "30 days",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "90 days",
        "msa_subproc": "45 days",
        "sop_backup": "12 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 14,
        "slug": "backup-encryption-vault",
        "title": "Cross-Region Encrypted Backup & Air-Gap Vault",
        "domain": "data_resilience",
        "vendor": "IronArchive Cloud Storage",
        "system": "Air-Gapped Snapshot Vault",
        "sop_incident": "4 hours",
        "msa_incident": "72 hours",
        "sop_rto": "2 hours",
        "rbk_rto": "12 hours",
        "sop_retention": "10 years",
        "msa_retention": "10 years",
        "msa_uptime": "99.99%",
        "rbk_uptime": "99.99%",
        "sop_patch": "48 hours",
        "msa_patch": "48 hours",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "365 days",
        "msa_subproc": "30 days",
        "sop_backup": "4 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 15,
        "slug": "subprocessor-onboarding",
        "title": "Fourth-Party Subprocessor Governance & DPA Review",
        "domain": "vendor_risk",
        "vendor": "CloudSync Integration Corp.",
        "system": "B2B ETL Connector Mesh",
        "sop_incident": "8 hours",
        "msa_incident": "72 hours",
        "sop_rto": "4 hours",
        "rbk_rto": "4 hours",
        "sop_retention": "5 years",
        "msa_retention": "180 days",
        "msa_uptime": "99.95%",
        "rbk_uptime": "99.2%",
        "sop_patch": "48 hours",
        "msa_patch": "48 hours",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "90 days",
        "msa_subproc": "15 days",
        "sop_backup": "6 hours",
        "rbk_esc": "20 minutes",
    },
    {
        "num": 16,
        "slug": "change-management-cab",
        "title": "Production Change Advisory Board (CAB) Controls",
        "domain": "release_governance",
        "vendor": "DeployFlow Enterprise Inc.",
        "system": "CI/CD Release Orchestrator",
        "sop_incident": "4 hours",
        "msa_incident": "24 hours",
        "sop_rto": "1 hour",
        "rbk_rto": "6 hours",
        "sop_retention": "5 years",
        "msa_retention": "5 years",
        "msa_uptime": "99.95%",
        "rbk_uptime": "99.95%",
        "sop_patch": "24 hours",
        "msa_patch": "7 days",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "90 days",
        "msa_subproc": "30 days",
        "sop_backup": "6 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 17,
        "slug": "vulnerability-patching",
        "title": "Zero-Day CVE Patching & Container Base Image SLA",
        "domain": "devsecops",
        "vendor": "ContainerGuard Registry Inc.",
        "system": "Signed Artifact Registry",
        "sop_incident": "2 hours",
        "msa_incident": "48 hours",
        "sop_rto": "2 hours",
        "rbk_rto": "2 hours",
        "sop_retention": "3 years",
        "msa_retention": "90 days",
        "msa_uptime": "99.99%",
        "rbk_uptime": "99.99%",
        "sop_patch": "12 hours",
        "msa_patch": "14 days",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "90 days",
        "msa_subproc": "30 days",
        "sop_backup": "4 hours",
        "rbk_esc": "10 minutes",
    },
    {
        "num": 18,
        "slug": "financial-reconciliation",
        "title": "SOX Financial Ledger Reconciliation Controls",
        "domain": "sox_finance",
        "vendor": "AccuLedger Cloud Systems",
        "system": "Sub-Ledger Reconciliation Bus",
        "sop_incident": "4 hours",
        "msa_incident": "36 hours",
        "sop_rto": "2 hours",
        "rbk_rto": "8 hours",
        "sop_retention": "7 years",
        "msa_retention": "365 days",
        "msa_uptime": "99.95%",
        "rbk_uptime": "99.95%",
        "sop_patch": "48 hours",
        "msa_patch": "48 hours",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "90 days",
        "msa_subproc": "60 days",
        "sop_backup": "6 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 19,
        "slug": "dr-failover-active-passive",
        "title": "Multi-Region Active-Passive DR Failover Audit",
        "domain": "site_reliability",
        "vendor": "StratosDB Managed Cloud",
        "system": "Primary Transactional Cluster",
        "sop_incident": "2 hours",
        "msa_incident": "2 hours",
        "sop_rto": "1 hour",
        "rbk_rto": "6 hours",
        "sop_retention": "5 years",
        "msa_retention": "5 years",
        "msa_uptime": "99.99%",
        "rbk_uptime": "99.4%",
        "sop_patch": "24 hours",
        "msa_patch": "24 hours",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "365 days",
        "msa_subproc": "30 days",
        "sop_backup": "2 hours",
        "rbk_esc": "5 minutes",
    },
    {
        "num": 20,
        "slug": "endpoint-mdm-compliance",
        "title": "Enterprise Fleet MDM & Endpoint Quarantine Policy",
        "domain": "endpoint_security",
        "vendor": "FleetShield MDM Technologies",
        "system": "Corporate Endpoint Control Plane",
        "sop_incident": "4 hours",
        "msa_incident": "48 hours",
        "sop_rto": "4 hours",
        "rbk_rto": "12 hours",
        "sop_retention": "3 years",
        "msa_retention": "3 years",
        "msa_uptime": "99.9%",
        "rbk_uptime": "99.9%",
        "sop_patch": "24 hours",
        "msa_patch": "10 days",
        "sop_key_rot": "180 days",
        "rbk_key_rot": "180 days",
        "msa_subproc": "30 days",
        "sop_backup": "12 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 21,
        "slug": "ai-model-governance",
        "title": "Enterprise LLM Inference & Data Isolation Governance",
        "domain": "ai_governance",
        "vendor": "VertexCloud Model Gateway",
        "system": "Zero-Retention Inference Proxy",
        "sop_incident": "2 hours",
        "msa_incident": "72 hours",
        "sop_rto": "2 hours",
        "rbk_rto": "2 hours",
        "sop_retention": "5 years",
        "msa_retention": "30 days",
        "msa_uptime": "99.95%",
        "rbk_uptime": "99.0%",
        "sop_patch": "24 hours",
        "msa_patch": "24 hours",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "90 days",
        "msa_subproc": "30 days",
        "sop_backup": "6 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 22,
        "slug": "kms-key-rotation",
        "title": "HSM & Cloud KMS Customer-Managed Key Governance",
        "domain": "cryptography_ops",
        "vendor": "CipherVault HSM Services",
        "system": "Enterprise Root KMS",
        "sop_incident": "1 hour",
        "msa_incident": "24 hours",
        "sop_rto": "1 hour",
        "rbk_rto": "4 hours",
        "sop_retention": "7 years",
        "msa_retention": "7 years",
        "msa_uptime": "99.99%",
        "rbk_uptime": "99.99%",
        "sop_patch": "24 hours",
        "msa_patch": "24 hours",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "730 days",
        "msa_subproc": "60 days",
        "sop_backup": "4 hours",
        "rbk_esc": "5 minutes",
    },
    {
        "num": 23,
        "slug": "webhook-delivery-guarantees",
        "title": "Enterprise Event Bus & Webhook Delivery SLA",
        "domain": "integration_platform",
        "vendor": "RelayGrid Messaging Inc.",
        "system": "Partner Webhook Dispatcher",
        "sop_incident": "6 hours",
        "msa_incident": "48 hours",
        "sop_rto": "2 hours",
        "rbk_rto": "8 hours",
        "sop_retention": "2 years",
        "msa_retention": "60 days",
        "msa_uptime": "99.95%",
        "rbk_uptime": "99.95%",
        "sop_patch": "48 hours",
        "msa_patch": "48 hours",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "90 days",
        "msa_subproc": "30 days",
        "sop_backup": "6 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 24,
        "slug": "audit-log-immutability",
        "title": "WORM Regulatory Audit Log Immutability Packet",
        "domain": "regulatory_compliance",
        "vendor": "LedgerLock Compliance Cloud",
        "system": "SEC 17a-4 WORM Archive",
        "sop_incident": "4 hours",
        "msa_incident": "4 hours",
        "sop_rto": "3 hours",
        "rbk_rto": "12 hours",
        "sop_retention": "7 years",
        "msa_retention": "180 days",
        "msa_uptime": "99.95%",
        "rbk_uptime": "99.2%",
        "sop_patch": "24 hours",
        "msa_patch": "24 hours",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "90 days",
        "msa_subproc": "45 days",
        "sop_backup": "6 hours",
        "rbk_esc": "15 minutes",
    },
    {
        "num": 25,
        "slug": "business-continuity-rto-rpo",
        "title": "Tier-0 Business Continuity & Sovereign DR Governance",
        "domain": "business_continuity",
        "vendor": "Aegis Sovereign Cloud Ltd.",
        "system": "Tier-0 Treasury Core",
        "sop_incident": "2 hours",
        "msa_incident": "72 hours",
        "sop_rto": "1 hour",
        "rbk_rto": "8 hours",
        "sop_retention": "7 years",
        "msa_retention": "90 days",
        "msa_uptime": "99.99%",
        "rbk_uptime": "99.5%",
        "sop_patch": "24 hours",
        "msa_patch": "14 days",
        "sop_key_rot": "90 days",
        "rbk_key_rot": "365 days",
        "msa_subproc": "30 days",
        "sop_backup": "2 hours",
        "rbk_esc": "5 minutes",
    },
]


def _build_packet_from_spec(spec: dict[str, Any]) -> EvalPacketSpec:
    num = spec["num"]
    code = f"{num:02d}"
    sop_id = f"SOP-{code}"
    msa_id = f"MSA-{code}"
    rbk_id = f"RBK-{code}"

    sop_content = (
        f"STANDARD OPERATING PROCEDURE {sop_id}: {spec['title']}\n"
        f"System Scope: {spec['system']} | Policy Owner: Information Security & Compliance\n\n"
        f"Section 1. Security Incident Notification.\n"
        f"In the event of any confirmed or suspected security incident affecting {spec['system']}, "
        f"SecOps and all third-party processors must notify the CISO and affected business stakeholders "
        f"within {spec['sop_incident']} of initial detection.\n\n"
        f"Section 2. Disaster Recovery and Resilience.\n"
        f"Engineering and SRE teams shall maintain tested failover automation ensuring a maximum "
        f"Recovery Time Objective (RTO) of {spec['sop_rto']} for production restoration. "
        f"Automated encrypted backups must execute every {spec['sop_backup']} across isolated availability zones.\n\n"
        f"Section 3. Audit Log Retention and Vulnerability Management.\n"
        f"All immutable audit logs and security telemetry for {spec['system']} must be retained for "
        f"at least {spec['sop_retention']} to satisfy external regulatory audits. "
        f"Critical vulnerabilities (CVSS >= 9.0) must be remediated and patched within {spec['sop_patch']} "
        f"of vendor advisory publication.\n\n"
        f"Section 4. Cryptographic Key Lifecycle.\n"
        f"Infrastructure Engineering shall rotate all customer-managed KMS encryption keys every "
        f"{spec['sop_key_rot']} with zero-downtime re-encryption verification.\n"
    )

    msa_content = (
        f"MASTER SERVICES AGREEMENT & DATA PROCESSING ADDENDUM {msa_id}\n"
        f"Service Provider: {spec['vendor']} | Covered Platform: {spec['system']}\n\n"
        f"Clause 4.1 Service Availability Commitment.\n"
        f"{spec['vendor']} guarantees a monthly service availability SLA of {spec['msa_uptime']} "
        f"measured over each calendar month, excluding scheduled maintenance windows.\n\n"
        f"Clause 6.2 Security Breach Notification.\n"
        f"Vendor will notify Customer of a confirmed data breach impacting Customer Data within "
        f"{spec['msa_incident']} after Vendor completes internal forensic triage.\n\n"
        f"Clause 7.4 Audit Log Storage and Subprocessors.\n"
        f"Vendor will retain operational and security audit logs in hosted storage for {spec['msa_retention']} "
        f"before rolling archival purge. Vendor commits to providing at least {spec['msa_subproc']} "
        f"advance written notice prior to onboarding any new subprocessor.\n\n"
        f"Clause 8.1 Security Patching Obligations.\n"
        f"Vendor commits to remediating critical vulnerability CVEs in hosted platform components "
        f"within {spec['msa_patch']} following commercial patch availability.\n"
    )

    rbk_content = (
        f"OPERATIONAL RUNBOOK {rbk_id}: {spec['system']} Production SRE Procedures\n"
        f"Maintainer: SRE / Platform Operations | Vendor Dependency: {spec['vendor']}\n\n"
        f"Procedure 1. On-Call Escalation and Availability Alerting.\n"
        f"When PagerDuty triggers a Sev-1 production alert on {spec['system']}, the primary on-call SRE "
        f"must acknowledge and escalate the incident within {spec['rbk_esc']}. "
        f"Synthetic probe alerts page executive leadership only if monthly availability drops below "
        f"{spec['rbk_uptime']} over a rolling 30-day window.\n\n"
        f"Procedure 2. Regional Failover Execution.\n"
        f"During full regional outage, Platform Operations executes cold-standby Terraform rebuilds "
        f"and DNS cutover targeting a realistic service restoration RTO of {spec['rbk_rto']} under "
        f"manual verification gates.\n\n"
        f"Procedure 3. Encryption Key Rotation Maintenance.\n"
        f"Scheduled annual automation rotates production KMS encryption keys every {spec['rbk_key_rot']} "
        f"during the Sunday maintenance window with automated rollback validation.\n"
    )

    seeded: list[SeededContradictionSpec] = []
    if spec["sop_incident"] != spec["msa_incident"]:
        seeded.append(
            SeededContradictionSpec("incident_notification", sop_id, spec["sop_incident"], msa_id, spec["msa_incident"])
        )
    if spec["sop_rto"] != spec["rbk_rto"]:
        seeded.append(
            SeededContradictionSpec("rto_recovery", sop_id, spec["sop_rto"], rbk_id, spec["rbk_rto"])
        )
    if spec["sop_retention"] != spec["msa_retention"]:
        seeded.append(
            SeededContradictionSpec("data_retention", sop_id, spec["sop_retention"], msa_id, spec["msa_retention"])
        )
    if spec["msa_uptime"] != spec["rbk_uptime"]:
        seeded.append(
            SeededContradictionSpec("uptime_sla", msa_id, spec["msa_uptime"], rbk_id, spec["rbk_uptime"])
        )
    if spec["sop_patch"] != spec["msa_patch"]:
        seeded.append(
            SeededContradictionSpec("patch_remediation", sop_id, spec["sop_patch"], msa_id, spec["msa_patch"])
        )
    if spec["sop_key_rot"] != spec["rbk_key_rot"]:
        seeded.append(
            SeededContradictionSpec("encryption_rotation", sop_id, spec["sop_key_rot"], rbk_id, spec["rbk_key_rot"])
        )

    return EvalPacketSpec(
        packet_id=f"pkt-{code}-{spec['slug']}",
        title=spec["title"],
        domain=spec["domain"],
        description=(
            f"Multi-document enterprise audit packet for {spec['system']} ({spec['vendor']}) "
            f"combining {sop_id}, {msa_id}, and {rbk_id}."
        ),
        documents=[
            EvalDocumentSpec(
                doc_id=sop_id,
                title=f"{spec['title']} - Internal SOP",
                doc_type="sop",
                version="3.2",
                content=sop_content,
            ),
            EvalDocumentSpec(
                doc_id=msa_id,
                title=f"{spec['vendor']} Master Services Agreement & DPA",
                doc_type="msa",
                version="2.4",
                content=msa_content,
            ),
            EvalDocumentSpec(
                doc_id=rbk_id,
                title=f"{spec['system']} Operational Runbook",
                doc_type="runbook",
                version="1.9",
                content=rbk_content,
            ),
        ],
        seeded_contradictions=seeded,
    )


def ensure_eval_packets_materialized(force: bool = False) -> list[Path]:
    """Write all 25 enterprise evaluation packets as JSON files under eval/packets/."""
    PACKETS_DIR.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for spec_dict in SCENARIO_SPECS:
        packet = _build_packet_from_spec(spec_dict)
        file_path = PACKETS_DIR / f"packet_{spec_dict['num']:02d}.json"
        if force or not file_path.exists():
            file_path.write_text(json.dumps(asdict(packet), indent=2), encoding="utf-8")
        paths.append(file_path)
    return paths


def load_all_eval_packets() -> list[EvalPacketSpec]:
    """Load all 25 multi-document enterprise packets from eval/packets/."""
    paths = ensure_eval_packets_materialized(force=False)
    packets: list[EvalPacketSpec] = []
    for path in sorted(paths):
        raw = json.loads(path.read_text(encoding="utf-8"))
        packets.append(
            EvalPacketSpec(
                packet_id=raw["packet_id"],
                title=raw["title"],
                domain=raw["domain"],
                description=raw["description"],
                documents=[EvalDocumentSpec(**d) for d in raw["documents"]],
                seeded_contradictions=[
                    SeededContradictionSpec(**c) for c in raw["seeded_contradictions"]
                ],
            )
        )
    return packets


def seed_sample_packets_to_db(db: Session, limit: int = 8) -> int:
    """Seed preloaded enterprise multi-doc sample packets into DB if not already present."""
    eval_packets = load_all_eval_packets()[:limit]
    inserted = 0
    for spec in eval_packets:
        exists = db.query(DocumentPacket).filter(DocumentPacket.id == spec.packet_id).first()
        if exists is not None:
            continue
        packet = DocumentPacket(
            id=spec.packet_id,
            title=spec.title,
            domain=spec.domain,
            description=spec.description,
            is_sample=True,
        )
        db.add(packet)
        for doc in spec.documents:
            db.add(
                PacketDocument(
                    packet_id=spec.packet_id,
                    doc_id=doc.doc_id,
                    title=doc.title,
                    doc_type=doc.doc_type,
                    version=doc.version,
                    content=doc.content,
                    char_count=len(doc.content),
                    sha256=hashlib.sha256(doc.content.encode("utf-8")).hexdigest(),
                )
            )
        inserted += 1
    if inserted > 0:
        db.commit()
    return inserted
