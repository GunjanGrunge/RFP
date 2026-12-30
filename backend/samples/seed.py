"""Load the sample templates and past RFPs into a Store through its public API."""
from backend.samples.rfps import SAMPLE_RFPS
from backend.samples.templates import SAMPLE_TEMPLATES
from backend.store import Store


def seed_store(store: Store, finalized_by: str = "sample-seed") -> dict:
    """Save the sample templates, save the sample RFPs, then finalize each RFP.

    Not idempotent: the sample ids are fixed, so a second call on the same store
    raises ValueError from save_template on its first write, before anything new
    is stored. A blank finalized_by is rejected before any write.
    Returns {"templates": n, "rfps": n}.
    """
    if not finalized_by or not finalized_by.strip():
        raise ValueError("seeding finalizes RFPs and requires a named human")
    for template in SAMPLE_TEMPLATES:
        store.save_template(template)
    for rfp in SAMPLE_RFPS:
        store.save_rfp(rfp)
    for rfp in SAMPLE_RFPS:
        store.finalize_rfp(rfp.rfp_id, finalized_by)
    return {"templates": len(SAMPLE_TEMPLATES), "rfps": len(SAMPLE_RFPS)}
