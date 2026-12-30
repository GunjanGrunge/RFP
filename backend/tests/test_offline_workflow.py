"""Exercise the public API through the offline model boundary."""
from fastapi.testclient import TestClient

from backend.api.dev import create_dev_app


def test_author_can_change_the_approach_before_drafting():
    with TestClient(create_dev_app()) as client:
        summary = client.post("/requirements/summarize", json={
            "filename": "cloud.docx", "kind": "docx",
            "sections": [{"title": "Cloud", "text": "Migrate reporting.", "source_ref": "1"}],
        }).raise_for_status().json()
        before = client.get("/rfps").json()
        plan = client.post("/approach/suggest", json=summary).raise_for_status().json()
        assert plan["steps"] and plan["source"] == "model-generated"
        assert set(plan["related_rfp_ids"]) <= {r["rfp_id"] for r in before if r["status"] == "final"}
        assert client.get("/rfps").json() == before

        choices = client.post("/templates/suggest", json=summary).raise_for_status().json()
        choice = choices["existing"][0]
        path = f"/templates/{choice['template_id']}/{choice['version']}"
        original = client.get(path).json()
        request = {"summary": summary, "created_by": "Author", "template_id": choice["template_id"],
                   "version": choice["version"], "approach": "Pilot in Pune first."}
        draft = client.post("/rfps/draft", json=request).raise_for_status().json()
        assert draft["status"] == "draft"
        assert "Pilot in Pune first." in draft["slides"][0]["body"]
        assert client.get(path).json() == original
        result = client.post(f"/rfps/{draft['rfp_id']}/chat",
                             json={"instruction": "rename slide 1 to Pilot"}).raise_for_status().json()
        assert result["slides"][0]["title"] == "Pilot"
        assert client.post("/rfps/draft", json={**request, "approach": "x" * 5001}).status_code == 422

        proposal = choices["ai_proposed"]
        client.post("/rfps/draft", json={**request, "template_id": proposal["template_id"],
                                        "version": proposal["version"], "ai_proposal": proposal}).raise_for_status()
        saved = client.get(f"/templates/{proposal['template_id']}/1").raise_for_status().json()
        assert saved["structure"] == proposal["structure"]
        assert saved["status"] == "draft"
