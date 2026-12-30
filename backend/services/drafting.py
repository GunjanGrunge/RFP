"""Drafting workflow: summarize, offer template choices, draft, chat, finalize."""
import copy
from dataclasses import dataclass

from backend.llm.base import ChatEditResult, LlmClient, RequirementsSummary, RetrievedPassage
from backend.models import NormalizedDoc, Rfp, Template
from backend.services.retrieval import TemplateSuggestion, find_similar, rank_templates
from backend.store import Store
from backend.vector.base import Embedder, VectorStore

UPLOAD_PROMPT = "None of these fit? Upload your own template (PPTX) to use instead."


@dataclass
class TemplateChoices:
    existing: list[TemplateSuggestion]
    ai_proposed: Template          # not saved until a draft is started on it
    upload_prompt: str


class DraftingService:
    def __init__(self, store: Store, llm: LlmClient, embedder: Embedder,
                 vstore: VectorStore, top_k: int = 5) -> None:
        self.store, self.llm, self.embedder, self.vstore, self.top_k = store, llm, embedder, vstore, top_k

    def summarize(self, doc: NormalizedDoc) -> RequirementsSummary:
        return self.llm.summarize_requirements(doc)

    def suggest_templates(self, summary: RequirementsSummary) -> TemplateChoices:
        """Offer choices; never pick one for the user and save nothing.

        Uses list_templates(latest_only=False) and offers approved versions only:
        latest_only would hide an approved template behind a newer unapproved edit,
        and a draft (e.g. AI) version must never be offered as if it were approved.
        Templates with no similar past RFP follow the ranked ones at score 0.
        """
        passages = find_similar(summary.as_text(), self.embedder, self.vstore, self.top_k)
        existing = rank_templates(self.store, passages)
        seen = {(s.template_id, s.version) for s in existing}
        for t in self.store.list_templates(latest_only=False):
            if t.status == "approved" and (t.template_id, t.version) not in seen:
                existing.append(TemplateSuggestion(t.template_id, t.version, t.name, 0.0, []))
        return TemplateChoices(existing, self.llm.propose_template(summary), UPLOAD_PROMPT)

    def suggest_approach(self, summary: RequirementsSummary) -> tuple[list[str], list[RetrievedPassage]]:
        passages = find_similar(summary.as_text(), self.embedder, self.vstore, self.top_k)
        return self.llm.propose_approach(summary, passages), passages

    def start_draft(self, summary: RequirementsSummary, template: Template,
                    created_by: str, *, approach: str = "") -> Rfp:
        stored = {(t.template_id, t.version): t
                  for t in self.store.list_templates(latest_only=False)}
        key = (template.template_id, template.version)
        save_ai = False
        if key in stored:
            template = stored[key]  # the stored copy wins; caller's structure/status ignored
        elif template.source == "ai":
            save_ai = True  # AI proposals are saved (as draft) only once the LLM has drafted
        else:
            raise ValueError("an unsaved library/upload template must be added through "
                             "the store by a human before a draft can start on it")
        passages = find_similar(summary.as_text(), self.embedder, self.vstore, self.top_k)
        drafting_template = template
        if approach:
            # Keep the author's direction separate from the buyer's requirements.
            drafting_template = copy.deepcopy(template)
            for section in drafting_template.structure["sections"]:
                section["prompt"] = section.get("prompt", "") + "\nAuthor's approach: " + approach
        slides = self.llm.draft_slides(summary, drafting_template, passages)
        if save_ai:
            template = self.store.save_template(template)  # stays draft; never approved here
        return self.store.save_rfp(Rfp(
            rfp_id="", title=summary.title, use_case=summary.use_case, status="draft",
            created_by=created_by, template_id=template.template_id,
            template_version=template.version, slides=slides))

    def chat(self, rfp_id: str, instruction: str) -> ChatEditResult:
        rfp = self.store.get_rfp(rfp_id)
        if rfp.status != "draft":
            raise ValueError(f"a {rfp.status} RFP cannot be edited")
        result = self.llm.chat_edit(rfp.slides, instruction)
        rfp.slides = result.slides
        self.store.save_rfp(rfp)
        return result

    def finalize(self, rfp_id: str, finalized_by: str) -> Rfp:
        """The only path to a final RFP; the store enforces human and approved template."""
        return self.store.finalize_rfp(rfp_id, finalized_by)
