"""Six fictional past RFPs for local testing. No real organisations or people.

Each RFP is bound to one sample template (version 1). Slide titles are taken from
that template's sections, so slide count and order always match the template.
Saved as drafts here; seed_store finalizes them through the public Store API.
"""
from backend.models import Rfp, RfpSlide
from backend.samples.templates import SAMPLE_TEMPLATES

_STANDARD, _SHORT, _SECURITY = SAMPLE_TEMPLATES


def _slides(template, bodies: list[str]) -> list[RfpSlide]:
    sections = template.structure["sections"]
    return [
        RfpSlide(position=i, title=section["title"], body=body)
        for i, (section, body) in enumerate(zip(sections, bodies, strict=True), start=1)
    ]


SAMPLE_RFPS: list[Rfp] = [
    Rfp(
        rfp_id="2d8b6f40-5e1a-4a9c-b3d7-c4e5f6a7b801",
        title="Legacy claims platform migration to cloud",
        use_case="cloud migration",
        status="draft",
        created_by="sample-seed",
        template_id=_STANDARD.template_id,
        template_version=1,
        slides=_slides(_STANDARD, [
            "Brightwater Health Trust runs a claims engine that is over fifteen years old. Renewal costs are rising and the vendor has announced end of support, so the trust needs a managed replacement.",
            "The work covers claims intake, adjudication rules, the provider portal and nightly reconciliation to the general ledger. Reporting dashboards are in scope; the scanned archive is not.",
            "The target platform must support containerised services, event-driven integration with the existing HL7 feeds, and a recovery point objective of fifteen minutes. Peak load is roughly 40,000 claims per day.",
            "All patient data must stay within the UK region and meet the trust's data protection impact assessment. Encryption at rest and in transit, role-based access and annual penetration testing are mandatory.",
            "We expect a phased cutover over eighteen months, starting with read-only shadow running. Each phase needs a rollback plan, a named owner and a go or no-go gate reviewed by the programme board.",
            "Proposals are scored 40 percent on approach and migration risk, 30 percent on team and references, 20 percent on cost over five years and 10 percent on social value commitments.",
            "Submit a single PDF of no more than 30 pages by 14 March. Questions go to the procurement mailbox before 28 February and answers are shared with all bidders.",
        ]),
    ),
    Rfp(
        rfp_id="8f1c3e59-6b2d-4e0f-9c4a-d5e6f7a8b902",
        title="Endpoint detection and response procurement",
        use_case="security tooling",
        status="draft",
        created_by="sample-seed",
        template_id=_SECURITY.template_id,
        template_version=1,
        slides=_slides(_SECURITY, [
            "Harbor Mutual Assurance operates about 3,200 laptops and 400 servers across four offices. A ransomware attempt last year exposed gaps in visibility on remote endpoints.",
            "The aim is to detect and contain malicious activity on endpoints within fifteen minutes of first signal, with automated isolation available to the on-call analyst.",
            "The threats of greatest concern are credential theft, living-off-the-land techniques and encrypted lateral movement. Supply-chain tampering of installed agents is also a concern.",
            "The scope covers Windows and macOS workstations, Windows Server, and the two cloud tenants used for corporate email. Developer build servers are excluded from this phase.",
            "The supplier must map its detections to the MITRE ATT&CK framework, meet ISO 27001 for its own operations, and provide evidence for cyber insurance questionnaires each year.",
            "Telemetry may be stored only in the EU. Retention is twelve months for security events and must be configurable per data class, with a documented process for subject access requests.",
            "Severity-one incidents require acknowledgement within fifteen minutes at any hour, and a containment plan within two hours. Supplier analysts must follow the agreed runbook.",
            "Quarterly reports must show mean time to detect and respond, coverage gaps, and tuning changes. An annual independent review of detection quality is required, with findings shared with our board.",
            "Score on detection efficacy in a supplier-run test (50 percent), operating model (25 percent) and price over three years (25 percent). Submit by 2 May with a reference deployment of at least 500 endpoints.",
        ]),
    ),
    Rfp(
        rfp_id="4a6e9b23-7d8c-4f15-8e2b-e6f7a8b9c003",
        title="Enterprise data platform and analytics lakehouse",
        use_case="data platform",
        status="draft",
        created_by="sample-seed",
        template_id=_STANDARD.template_id,
        template_version=1,
        slides=_slides(_STANDARD, [
            "Lumen Regional Council publishes statistics from more than forty separate spreadsheets and databases. Officers spend days reconciling figures before each committee report.",
            "The council wants one governed store for operational and open data, with self-service dashboards for teams that currently wait weeks for extracts.",
            "The platform must ingest daily batch files from five line-of-business systems, support SQL and notebook access, and expose a catalogue with lineage. Storage should scale past 50 terabytes.",
            "Personal data about residents must be pseudonymised before it reaches analyst zones. Access reviews run quarterly and the supplier must hold Cyber Essentials Plus.",
            "Delivery is expected in three stages over twelve months: foundations and ingestion first, then the first six dashboards, then migration of the remaining reports.",
            "Scoring is 35 percent technical fit, 25 percent delivery approach, 25 percent price and 15 percent knowledge transfer to council staff.",
            "Return the response form and the reference architecture by 30 April. Bidders must attend a clarification session on 9 April.",
        ]),
    ),
    Rfp(
        rfp_id="b5d2a7e8-3c9f-4b61-a0d4-f7a8b9c0d104",
        title="Applicant tracking system for HR",
        use_case="HR software",
        status="draft",
        created_by="sample-seed",
        template_id=_SHORT.template_id,
        template_version=1,
        slides=_slides(_SHORT, [
            "Quarry Street Logistics hires around 600 people a year across warehouses and head office. Recruiters currently track candidates in shared spreadsheets.",
            "The supplier will provide a hosted applicant tracking system covering job posting, candidate pipelines, interview scheduling and offer approval.",
            "Must-haves: single sign-on, a careers page that accepts CV uploads, structured interview scorecards, GDPR-compliant deletion, and an API to the HR platform.",
            "Go-live is required before the spring intake. Contract start in January, with a four-week configuration window and a two-week pilot in one warehouse.",
            "Proposals will be scored on fit to requirements, implementation approach and three-year cost. Submit by 18 October to the HR procurement inbox.",
        ]),
    ),
    Rfp(
        rfp_id="17e9c4a6-2b8d-4d37-95f1-a8b9c0d1e205",
        title="Managed security operations centre service",
        use_case="managed security",
        status="draft",
        created_by="sample-seed",
        template_id=_SECURITY.template_id,
        template_version=1,
        slides=_slides(_SECURITY, [
            "Northgate Civic Housing manages about 9,000 tenancies and holds sensitive financial and support data. The current in-house team cannot provide round-the-clock monitoring.",
            "The service must monitor logs from identity, network and cloud sources around the clock and triage alerts into confirmed incidents with clear next steps.",
            "Key threats include phishing that targets tenant payment portals, insider misuse of case files and denial-of-service against public web services.",
            "In scope are the identity provider, the firewall estate, two Azure subscriptions and the housing case management system. Operational technology in heating controls is out of scope.",
            "The supplier must hold ISO 27001 certification, follow NCSC guidance on incident management and evidence Cyber Essentials Plus for its own network.",
            "Log data stays in UK data centres. Customer-facing data must not be copied into supplier tooling beyond the metadata needed for triage.",
            "Critical alerts are escalated to our duty manager within fifteen minutes. The supplier leads incident response calls and documents timelines for regulator notifications.",
            "Monthly service reviews cover alert volumes, false positive rates and open actions. An annual tabletop exercise is required and its results are reported to the audit committee.",
            "Evaluation weights are 45 percent service design, 25 percent evidence of past delivery, 20 percent cost and 10 percent transition. Responses are due 11 September.",
        ]),
    ),
    Rfp(
        rfp_id="e3a8f1d7-4c6b-4e92-b7a5-b9c0d1e2f306",
        title="Managed Kubernetes platform for internal services",
        use_case="cloud platform",
        status="draft",
        created_by="sample-seed",
        template_id=_SHORT.template_id,
        template_version=1,
        slides=_slides(_SHORT, [
            "Harbor Mutual Assurance's product teams run around sixty services on hand-built virtual machines. Patching and scaling take far too long.",
            "We want a managed Kubernetes platform with an opinionated set of tools for deployment, secrets, monitoring and cost reporting, operated by the supplier.",
            "Required: two regions for failover, node autoscaling, GitOps deployment, policy enforcement at admission, and tenant-level cost allocation for each product team.",
            "Initial term of three years with an option to extend by one year. Migration of the first ten services must complete within six months of contract signature.",
            "Scoring is 50 percent platform design and operating model, 30 percent three-year cost and 20 percent migration plan. Submit by 5 June via the portal.",
        ]),
    ),
]
