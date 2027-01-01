"""Offline Phase 8 tests: topic extraction, normalization/caching, coverage heuristic, and workspace isolation."""

import json
import math
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from backend.app.database.base import Base
from backend.app.database.session import build_engine
from backend.app.knowledge.coverage_analysis import evaluate_topic_coverage
from backend.app.knowledge.topic_extraction import CandidateTopic
from backend.app.knowledge.topic_normalization import CachedDecision, normalize_topics
from backend.app.models.document import Document
from backend.app.models.element import DocumentElement as ORMElement
from backend.app.models.workspace import Profile, Workspace
from backend.app.pipelines.knowledge_pipeline import build_workspace_knowledge
from backend.app.schemas.inference import ChatMessage, EmbeddingResult, GenerationResult


def _unit_vec(weights: dict[int, float], dims: int = 512) -> list[float]:
    v = [0.0] * dims
    for idx, val in weights.items():
        v[idx % dims] = val
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


class FakeKnowledgeGateway:
    """Offline fake AIGateway counting embeddings and LLM normalization calls."""

    def __init__(self, llm_merge_map: dict[tuple[str, str], bool] | None = None) -> None:
        self.embed_calls = 0
        self.llm_calls = 0
        self.prefer_groq_flags: list[bool] = []
        self.llm_merge_map = llm_merge_map or {}

    def embed_texts(
        self,
        texts: list[str],
        *,
        input_type: str = "document",
        task_type: str = "embedding",
        db: Session | None = None,
        owner_id: str | None = None,
        workspace_id: str | None = None,
    ) -> EmbeddingResult:
        self.embed_calls += 1
        vecs = []
        for t in texts:
            low = t.lower()
            w = {0: 0.01}
            if "tcp" in low or "handshake" in low:
                w[1] = 1.0
            if "flow" in low or "window" in low:
                w[2] = 1.0
            if "congestion" in low:
                w[3] = 1.0
            vecs.append(_unit_vec(w))
        return EmbeddingResult(
            embeddings=vecs,
            dimensions=512,
            model="Qwen/Qwen3-Embedding-0.6B",
            count=len(texts),
            input_type=input_type,  # type: ignore[arg-type]
            latency_ms=5.0,
        )

    def generate_text(
        self,
        messages: list[ChatMessage],
        *,
        task_type: str = "generation",
        prefer_groq: bool = False,
        use_groq_reasoning: bool = False,
        max_tokens: int = 200,
        temperature: float = 0.0,
        enable_thinking: bool = False,
        db: Session | None = None,
        owner_id: str | None = None,
        workspace_id: str | None = None,
    ) -> GenerationResult:
        self.llm_calls += 1
        self.prefer_groq_flags.append(prefer_groq)
        user_text = messages[-1].content
        assert isinstance(user_text, str)
        lines = [ln.split(":", 1)[1].strip() for ln in user_text.splitlines() if ":" in ln]
        a, b = lines[0], lines[1]
        merge = self.llm_merge_map.get((a, b), self.llm_merge_map.get((b, a), False))
        payload = {"merge": merge, "canonical": a, "reason": "fake llm test decision"}
        return GenerationResult(
            content=json.dumps(payload),
            model="openai/gpt-oss-20b",
            provider="groq",
            input_tokens=40,
            output_tokens=20,
            latency_ms=8.0,
        )


@pytest.fixture()
def db_session(tmp_path: Path):
    engine = build_engine(f"sqlite:///{tmp_path / 'topics_test.db'}")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SessionLocal() as db:
        yield db
    engine.dispose()


def _seed_doc(db: Session, *, owner: str, ws: str, doc_id: str, filename: str, role: str) -> None:
    if db.get(Profile, owner) is None:
        db.add(Profile(id=owner, email=f"{owner}@example.edu", display_name=owner))
    if db.get(Workspace, ws) is None:
        db.add(Workspace(id=ws, owner_id=owner, subject_name=f"WS {ws}"))
    db.add(
        Document(
            id=doc_id,
            workspace_id=ws,
            owner_id=owner,
            filename=filename,
            file_type="pdf",
            mime_type="application/pdf",
            role=role,
            status="uploaded",
            object_key=f"workspaces/{ws}/documents/{doc_id}/{filename}",
            size_bytes=512,
        )
    )
    db.flush()


def test_deterministic_normalization_merges_aliases_and_keeps_distinct_concepts() -> None:
    candidates = [
        CandidateTopic(name="TCP 3-way handshake", document_id="s1", ir_element_id="e1", page_number=1, from_syllabus=True, order_hint=1),
        CandidateTopic(name="Three-Way Handshake in TCP", document_id="m1", ir_element_id="e2", page_number=2, from_syllabus=False, order_hint=2),
        CandidateTopic(name="TCP Congestion Control", document_id="m1", ir_element_id="e3", page_number=4, from_syllabus=False, order_hint=3),
        CandidateTopic(name="IPv4 Addressing", document_id="m1", ir_element_id="e4", page_number=5, from_syllabus=False, order_hint=4),
        CandidateTopic(name="IPv6 Addressing", document_id="m1", ir_element_id="e5", page_number=6, from_syllabus=False, order_hint=5),
    ]
    groups, stats = normalize_topics(candidates, use_llm=False)
    assert stats.llm_pairs_checked == 0
    names = [g.canonical_name for g in groups]
    assert len(groups) == 4
    assert "TCP 3-way handshake" in names
    assert "TCP Congestion Control" in names
    assert "IPv4 Addressing" in names
    assert "IPv6 Addressing" in names

    tcp_group = next(g for g in groups if g.canonical_name == "TCP 3-way handshake")
    assert "Three-Way Handshake in TCP" in tcp_group.aliases


def test_optional_llm_called_only_for_ambiguous_pair_and_cached() -> None:
    candidates = [
        CandidateTopic(name="TCP Connection Establishment", document_id="d1", ir_element_id="e1", page_number=1, order_hint=1),
        CandidateTopic(name="TCP Connection Setup", document_id="d1", ir_element_id="e2", page_number=2, order_hint=2),
        CandidateTopic(name="B+ Tree Indexing", document_id="d1", ir_element_id="e3", page_number=9, order_hint=3),
    ]
    gw = FakeKnowledgeGateway(
        llm_merge_map={("TCP Connection Establishment", "TCP Connection Setup"): True}
    )
    groups, stats = normalize_topics(candidates, use_llm=True, ai_gateway=gw)  # type: ignore[arg-type]
    assert stats.llm_pairs_checked == 1
    assert gw.prefer_groq_flags == [True]
    assert len(groups) == 2

    # Replay with cached decision -> 0 LLM calls!
    cache = {(d.key_a, d.key_b): d for d in stats.new_decisions}
    groups2, stats2 = normalize_topics(
        candidates,
        cached_decisions=cache,
        use_llm=True,
        ai_gateway=gw,  # type: ignore[arg-type]
    )
    assert stats2.llm_pairs_checked == 0
    assert stats2.cached_pairs_reused >= 1
    assert len(groups2) == 2


def test_coverage_categories_dedup_and_exclude_headers_footers() -> None:
    def _el(ir_id: str, etype: str, text: str = "", asset_sha: str | None = None) -> ORMElement:
        return ORMElement(
            document_id="d1", workspace_id="w1", owner_id="u1",
            ir_element_id=ir_id, element_type=etype, page_number=1, reading_order=1,
            text=text, asset_sha256=asset_sha,
            asset_key=(f"key/{asset_sha}.png" if asset_sha else None),
        )

    # MISSING
    c_missing = evaluate_topic_coverage([], min_covered_words=60)
    assert c_missing.status == "MISSING"

    # Headers, footers & duplicate lines excluded -> still THIN
    thin_els = [
        _el("hdr", "header", " ".join(["RepeatedHeader"] * 50)),
        _el("ftr", "footer", " ".join(["RepeatedFooter"] * 50)),
        _el("p1", "paragraph", "TCP opens a reliable connection using SYN and ACK packets."),
        _el("p2", "paragraph", "TCP opens a reliable connection using SYN and ACK packets."),  # dup
    ]
    c_thin = evaluate_topic_coverage(thin_els, min_covered_words=60)
    assert c_thin.status == "THIN"
    assert c_thin.meaningful_word_count < 20
    assert "initial heuristic" in c_thin.reason

    # VISUAL_ONLY (diagram + tiny caption < 60 words)
    vis_els = [
        _el("fig1", "diagram", "", asset_sha="sha_diag_1"),
        _el("fig2", "diagram", "", asset_sha="sha_diag_1"),  # dup sha ignored
        _el("cap1", "caption", "Figure 1 shows TCP packet exchange."),
    ]
    c_vis = evaluate_topic_coverage(vis_els, min_covered_words=60)
    assert c_vis.status == "VISUAL_ONLY"
    assert c_vis.visual_count == 1

    # COVERED (70 unique meaningful words)
    prose = " ".join(f"conceptword{i}" for i in range(70)) + "."
    c_cov = evaluate_topic_coverage([_el("p_big", "paragraph", prose)], min_covered_words=60)
    assert c_cov.status == "COVERED"
    assert c_cov.meaningful_word_count == 70


def test_knowledge_pipeline_end_to_end_with_syllabus_and_isolation(db_session: Session) -> None:
    _seed_doc(db_session, owner="u1", ws="ws_a", doc_id="syl_a", filename="syllabus.pdf", role="syllabus")
    _seed_doc(db_session, owner="u1", ws="ws_a", doc_id="mat_a", filename="unit1_notes.pdf", role="faculty_material")
    _seed_doc(db_session, owner="u2", ws="ws_b", doc_id="mat_b", filename="other_ws.pdf", role="faculty_material")

    long_tcp_text = " ".join(f"transmission{i}" for i in range(65)) + " SYN-ACK TCP handshake."
    db_session.add_all([
        # Syllabus in ws_a
        ORMElement(
            document_id="syl_a", workspace_id="ws_a", owner_id="u1",
            ir_element_id="s_u1", element_type="heading", page_number=1, reading_order=1,
            text="Unit 1: Transport Layer",
        ),
        ORMElement(
            document_id="syl_a", workspace_id="ws_a", owner_id="u1",
            ir_element_id="s_l1", element_type="paragraph", page_number=1, reading_order=2,
            text="TCP 3-Way Handshake, Sliding Window Protocol, QUIC Congestion Control",
        ),
        # Faculty notes covering TCP + visual-only Sliding Window (QUIC missing!)
        ORMElement(
            document_id="mat_a", workspace_id="ws_a", owner_id="u1",
            ir_element_id="m_h1", element_type="heading", page_number=1, reading_order=1,
            text="Three-Way Handshake in TCP", metadata_json={"heading_level": 1},
        ),
        ORMElement(
            document_id="mat_a", workspace_id="ws_a", owner_id="u1",
            ir_element_id="m_p1", element_type="paragraph", page_number=1, reading_order=2,
            text=long_tcp_text,
        ),
        ORMElement(
            document_id="mat_a", workspace_id="ws_a", owner_id="u1",
            ir_element_id="m_h2", element_type="heading", page_number=2, reading_order=3,
            text="Sliding Window Protocol", metadata_json={"heading_level": 1},
        ),
        ORMElement(
            document_id="mat_a", workspace_id="ws_a", owner_id="u1",
            ir_element_id="m_fig1", element_type="diagram", page_number=2, reading_order=4,
            asset_key="workspaces/ws_a/documents/mat_a/assets/win.png", asset_sha256="sha_win",
        ),
        # Unrelated workspace B data containing QUIC (must NEVER leak into ws_a!)
        ORMElement(
            document_id="mat_b", workspace_id="ws_b", owner_id="u2",
            ir_element_id="b_h1", element_type="heading", page_number=1, reading_order=1,
            text="QUIC Congestion Control", metadata_json={"heading_level": 1},
        ),
        ORMElement(
            document_id="mat_b", workspace_id="ws_b", owner_id="u2",
            ir_element_id="b_p1", element_type="paragraph", page_number=1, reading_order=2,
            text=" ".join(["secretquic"] * 80),
        ),
    ])
    db_session.commit()

    gw = FakeKnowledgeGateway()
    res = build_workspace_knowledge(
        db_session,
        workspace_id="ws_a",
        owner_id="u1",
        ai_gateway=gw,  # type: ignore[arg-type]
        use_llm=False,
        min_covered_words=60,
        run_indexing=True,
    )
    assert res.has_syllabus is True
    assert res.indexed_documents == 2  # syllabus + faculty material
    assert res.llm_pairs_checked == 0

    all_topics = {t.name: t for u in res.units for t in u.topics}
    assert all_topics["TCP 3-Way Handshake"].coverage_status == "COVERED"
    assert "Three-Way Handshake in TCP" in all_topics["TCP 3-Way Handshake"].aliases
    assert all_topics["Sliding Window Protocol"].coverage_status == "VISUAL_ONLY"
    assert all_topics["QUIC Congestion Control"].coverage_status == "MISSING"
    assert all(
        src.document_id in {"syl_a", "mat_a"}
        for t in all_topics.values()
        for src in t.sources
    )
