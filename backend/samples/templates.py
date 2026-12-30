"""Sample library templates for local testing. All content is fictional.

Structure format (shared interface): {"sections": [{"title": str, "prompt": str}, ...]}.
One RFP slide is drafted per section, in order.
"""
from backend.models import Template

SAMPLE_TEMPLATES: list[Template] = [
    Template(
        template_id="0b7e2a91-4c35-4d18-9f6e-a1c2d3e4f501",
        version=1,
        name="Standard RFP",
        source="library",
        status="approved",
        structure={
            "sections": [
                {"title": "Background and objectives", "prompt": "Describe the organisation and why the work is needed."},
                {"title": "Scope of work", "prompt": "List the systems, services and deliverables in scope."},
                {"title": "Technical requirements", "prompt": "State the platform, integration and performance needs."},
                {"title": "Security and compliance", "prompt": "Name the controls, certifications and data rules that apply."},
                {"title": "Implementation plan and timeline", "prompt": "Give phases, milestones and key dependencies."},
                {"title": "Evaluation criteria", "prompt": "Explain how proposals will be scored and weighted."},
                {"title": "Submission instructions", "prompt": "Set out the format, deadline and contact for questions."},
            ]
        },
    ),
    Template(
        template_id="6e4f8d12-9a7b-4c63-8d25-b0c1d2e3f402",
        version=1,
        name="Short-form RFP",
        source="library",
        status="approved",
        structure={
            "sections": [
                {"title": "Purpose", "prompt": "Explain the problem in two or three sentences."},
                {"title": "Scope", "prompt": "Describe what the supplier must deliver."},
                {"title": "Key requirements", "prompt": "List the must-have requirements as short bullets."},
                {"title": "Timeline", "prompt": "Give the start date, key dates and the contract length."},
                {"title": "Evaluation and submission", "prompt": "State the scoring split and how to respond."},
            ]
        },
    ),
    Template(
        template_id="c93a5b77-1e2d-4f84-a6b9-7d8e9f0a1b03",
        version=1,
        name="Security-focused RFP",
        source="library",
        status="approved",
        structure={
            "sections": [
                {"title": "Background", "prompt": "Describe the organisation and the systems under review."},
                {"title": "Security objectives", "prompt": "State what the security service must achieve."},
                {"title": "Threat context", "prompt": "Summarise the threats and incidents that shaped the need."},
                {"title": "Scope of assessed systems", "prompt": "List the environments, applications and data stores in scope."},
                {"title": "Controls and standards required", "prompt": "Name the frameworks the supplier must meet."},
                {"title": "Data handling and privacy", "prompt": "Describe where data may be processed and retained."},
                {"title": "Incident response", "prompt": "Set out response times, escalation and reporting duties."},
                {"title": "Assurance and reporting", "prompt": "Specify audits, metrics and the reporting cadence."},
                {"title": "Evaluation and submission", "prompt": "Explain the scoring model and the submission route."},
            ]
        },
    ),
]
