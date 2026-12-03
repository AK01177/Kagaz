"""Policy validation retrieval keeps the authorized scope in both ranking modes."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.document import Document
from app.models.policy import EMBEDDING_DIMENSION, Policy, PolicyChunk, PolicyClassification, PolicyVersion, PolicyVersionStatus
from services import policy_retrieval


@pytest.mark.parametrize("readable, expected", [(False, "no_results"), (True, "low_relevance")])
def test_vector_search_distinguishes_no_content_from_low_relevance(monkeypatch, readable, expected):
    candidates = Mock()
    candidates.filter.return_value = candidates
    candidates.order_by.return_value = candidates
    candidates.limit.return_value = candidates
    candidates.all.return_value = []
    existence = Mock()
    existence.first.return_value = object() if readable else None
    seen_scopes = []

    def scoped_query(db, scope, *entities):
        seen_scopes.append(scope)
        return candidates if len(entities) > 1 else existence

    monkeypatch.setattr(policy_retrieval, "_chunk_query", scoped_query)
    result = policy_retrieval.retrieve_policy_evidence(None, "org-a", "REVIEWER", [0.1], None, None, None, 3)

    assert result.outcome == expected
    assert result.rows == []
    assert all(scope.organization_id == "org-a" and scope.role == "REVIEWER" for scope in seen_scopes)
    assert all(scope.embedding_model == policy_retrieval.EMBEDDING_MODEL for scope in seen_scopes)


def test_vector_search_boosts_matching_amount_and_deduplicates_results(monkeypatch):
    first = (None, None, SimpleNamespace(id="first", content="Expense limit is 200"), 0.8, None)
    matching = (None, None, SimpleNamespace(id="match", content="Expense limit is 100"), 0.75, None)
    query = Mock()
    query.filter.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    query.all.side_effect = [[first], [first, matching]]
    monkeypatch.setattr(policy_retrieval, "_chunk_query", lambda *args: query)

    result = policy_retrieval.retrieve_policy_evidence(
        None, "org-a", "REVIEWER", [0.1], None, None, None, 2, query_text="What is the limit of 100?"
    )

    assert result.outcome == "results"
    assert [row[2].id for row in result.rows] == ["match", "first"]


def test_large_policy_set_uses_best_chunk_scores_without_crossing_access_boundaries(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            for name, org, classification in (
                ("Visible", "org-a", PolicyClassification.INTERNAL),
                ("Restricted", "org-a", PolicyClassification.RESTRICTED),
                ("Other tenant", "org-b", PolicyClassification.INTERNAL),
            ):
                policy = Policy(name=name, organization_id=org, classification=classification, is_active=True)
                db.add(policy)
                db.flush()
                version = PolicyVersion(
                    policy_id=policy.id, version="v1", status=PolicyVersionStatus.ACTIVE,
                    embedding_model=policy_retrieval.EMBEDDING_MODEL,
                )
                db.add(version)
                db.flush()
                for index in range(2):
                    db.add(PolicyChunk(
                        id=f"{name}-{index}", policy_version_id=version.id, chunk_index=index,
                        content=f"{name} clause {index}", embedding=[0.0] * EMBEDDING_DIMENSION,
                    ))
            db.commit()

            # SQLite does not implement pgvector's cosine-distance operator. Keep the
            # real tenant/classification SQL filters and supply deterministic scores.
            def closest(db, scope, embedding, limit):
                rows = policy_retrieval._chunk_query(db, scope, Policy, PolicyVersion, PolicyChunk, Document).all()
                return [(policy, version, chunk, embedding[chunk.chunk_index], document)
                        for policy, version, chunk, document in rows][:limit]

            monkeypatch.setattr(policy_retrieval, "FULL_SCOPE_MAX_CHUNKS", 1)
            monkeypatch.setattr(policy_retrieval, "_closest_chunks", closest)
            result = policy_retrieval.retrieve_policy_validation_evidence(
                db, "org-a", "SUBMITTER", None, [[0.3, 0.7], [0.9, 0.4]],
            )

            assert result.outcome == "relevant_subset"
            assert [(row[2].id, row[3]) for row in result.rows] == [("Visible-0", 0.9), ("Visible-1", 0.7)]
            assert all(row[0].name == "Visible" for row in result.rows)
            assert result.incomplete_policies == []
    finally:
        engine.dispose()
