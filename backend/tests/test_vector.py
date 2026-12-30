import math
import subprocess
import sys
from pathlib import Path

import pytest

from backend.vector.base import VectorHit
from backend.vector.hash_embedder import HashEmbedder
from backend.vector.memory_store import MemoryVectorStore

ROOT = Path(__file__).resolve().parents[2]


def norm(v):
    return math.sqrt(sum(x * x for x in v))


def cos(a, b):
    return sum(x * y for x, y in zip(a, b))


def test_embedder_deterministic_in_process():
    e = HashEmbedder()
    assert e.embed(["cloud migration plan"]) == e.embed(["cloud migration plan"])


def test_embedder_deterministic_across_processes():
    code = "from backend.vector.hash_embedder import HashEmbedder;print(HashEmbedder().embed(['cloud migration plan'])[0])"
    outs = {
        subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                       text=True, check=True, env={"PYTHONHASHSEED": s, "PATH": ""}).stdout
        for s in ("1", "2")
    }
    assert len(outs) == 1
    assert str(HashEmbedder().embed(["cloud migration plan"])[0]) == outs.pop().strip()


def test_embedder_dim_and_normalised():
    e = HashEmbedder(dim=32)
    assert e.dim == 32
    v = e.embed(["Secure cloud platform"])[0]
    assert len(v) == 32
    assert norm(v) == pytest.approx(1.0)


def test_embedder_case_and_punctuation_insensitive():
    e = HashEmbedder()
    assert e.embed(["Cloud, Migration!"]) == e.embed(["cloud migration"])


def test_embedder_similar_beats_unrelated():
    e = HashEmbedder()
    a, b, c = e.embed(["cloud migration of servers", "migration of cloud servers to aws",
                       "hr payroll software onboarding"])
    assert cos(a, b) > cos(a, c)


@pytest.mark.parametrize("text", ["", "   ", "!!!"])
def test_embedder_empty_is_zero_vector(text):
    assert HashEmbedder().embed([text])[0] == [0.0] * 64


def test_embedder_batch_length():
    assert len(HashEmbedder().embed(["a", "b", "c"])) == 3


def test_store_upsert_and_count():
    s = MemoryVectorStore()
    s.upsert("a", [1.0, 0.0], {"k": 1})
    s.upsert("b", [0.0, 1.0], {})
    assert s.count() == 2


def test_store_upsert_replaces():
    s = MemoryVectorStore()
    s.upsert("a", [1.0, 0.0], {"v": 1})
    s.upsert("a", [0.0, 1.0], {"v": 2})
    assert s.count() == 1
    hit = s.query([0.0, 1.0])[0]
    assert hit.id == "a" and hit.metadata == {"v": 2} and hit.score == pytest.approx(1.0)


def test_store_query_ordering_and_top_k():
    s = MemoryVectorStore()
    s.upsert("far", [0.0, 1.0], {})
    s.upsert("near", [1.0, 0.1], {})
    s.upsert("mid", [1.0, 1.0], {})
    hits = s.query([1.0, 0.0], top_k=2)
    assert [h.id for h in hits] == ["near", "mid"]
    assert isinstance(hits[0], VectorHit)
    assert hits[0].score > hits[1].score


def test_store_ties_broken_by_id():
    s = MemoryVectorStore()
    for i in ("c", "a", "b"):
        s.upsert(i, [1.0, 0.0], {})
    assert [h.id for h in s.query([1.0, 0.0])] == ["a", "b", "c"]


def test_store_where_filter():
    s = MemoryVectorStore()
    s.upsert("a", [1.0, 0.0], {"t": "x", "n": 1})
    s.upsert("b", [1.0, 0.0], {"t": "y", "n": 1})
    assert [h.id for h in s.query([1.0, 0.0], where={"t": "y"})] == ["b"]
    assert [h.id for h in s.query([1.0, 0.0], where={"n": 1})] == ["a", "b"]
    assert s.query([1.0, 0.0], where={"t": "z"}) == []
    assert s.query([1.0, 0.0], where={"missing": 1}) == []


def test_store_delete():
    s = MemoryVectorStore()
    s.upsert("a", [1.0], {})
    s.delete("a")
    s.delete("nope")  # no-op
    assert s.count() == 0
    assert s.query([1.0]) == []


def test_store_dimension_mismatch():
    s = MemoryVectorStore()
    s.upsert("a", [1.0, 0.0], {})
    with pytest.raises(ValueError):
        s.upsert("b", [1.0], {})
    with pytest.raises(ValueError):
        s.query([1.0, 0.0, 0.0])


def test_store_metadata_is_copied():
    s = MemoryVectorStore()
    md = {"k": "v"}
    s.upsert("a", [1.0, 0.0], md)
    md["k"] = "changed"
    hit = s.query([1.0, 0.0])[0]
    assert hit.metadata == {"k": "v"}
    hit.metadata["k"] = "mut"
    assert s.query([1.0, 0.0])[0].metadata == {"k": "v"}


def test_store_zero_vector_query_scores_zero():
    s = MemoryVectorStore()
    s.upsert("a", [1.0, 0.0], {})
    assert s.query([0.0, 0.0])[0].score == 0.0


def test_end_to_end_with_embedder():
    e, s = HashEmbedder(), MemoryVectorStore()
    docs = {"cloud": "cloud migration to aws", "hr": "hr payroll software"}
    for k, v in docs.items():
        s.upsert(k, e.embed([v])[0], {"k": k})
    assert s.query(e.embed(["migrate workloads to the cloud"])[0], top_k=1)[0].id == "cloud"
