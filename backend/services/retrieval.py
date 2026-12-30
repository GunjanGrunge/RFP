"""Index final RFPs, find similar passages and rank templates from them."""
from dataclasses import dataclass, field

from backend.llm.base import RetrievedPassage
from backend.store import Store
from backend.vector.base import Embedder, VectorStore


@dataclass
class TemplateSuggestion:
    template_id: str
    version: int
    name: str
    score: float
    rfp_ids: list[str] = field(default_factory=list)


def index_rfps(store: Store, embedder: Embedder, vstore: VectorStore) -> int:
    """Upsert every slide of every final RFP; returns the number of slides indexed."""
    count = 0
    for rfp in store.list_rfps("final"):
        for slide in rfp.slides:
            text = f"{slide.title}\n{slide.body}"
            vstore.upsert(
                f"{rfp.rfp_id}:{slide.position}",
                embedder.embed([text])[0],
                {"rfp_id": rfp.rfp_id, "template_id": rfp.template_id,
                 "template_version": rfp.template_version,
                 "slide_title": slide.title, "text": slide.body},
            )
            count += 1
    return count


def find_similar(text: str, embedder: Embedder, vstore: VectorStore,
                 top_k: int = 5) -> list[RetrievedPassage]:
    hits = vstore.query(embedder.embed([text])[0], top_k=top_k)
    return [RetrievedPassage(h.metadata["rfp_id"], h.metadata["slide_title"],
                             h.metadata["text"], h.score) for h in hits]


def rank_templates(store: Store, passages: list[RetrievedPassage]) -> list[TemplateSuggestion]:
    """Sum passage scores per (template_id, version) of the source RFP, best first.

    Only approved template versions are suggested, so a draft edit never hides or
    replaces an approved template. Ties break on name, id, version.
    """
    templates = {(t.template_id, t.version): t for t in store.list_templates(latest_only=False)}
    agg: dict[tuple[str, int], TemplateSuggestion] = {}
    for p in passages:
        try:
            rfp = store.get_rfp(p.rfp_id)
        except KeyError:
            continue  # stale index entry: the RFP is no longer in the store
        key = (rfp.template_id, rfp.template_version)
        t = templates.get(key)
        if t is None or t.status != "approved":
            continue
        s = agg.setdefault(key, TemplateSuggestion(t.template_id, t.version, t.name, 0.0))
        s.score += p.score
        if p.rfp_id not in s.rfp_ids:
            s.rfp_ids.append(p.rfp_id)
    out = list(agg.values())
    for s in out:
        s.rfp_ids.sort()
    out.sort(key=lambda s: (-s.score, s.name, s.template_id, s.version))
    return out
