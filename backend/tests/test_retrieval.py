"""Offline Phase 7 tests: chunking, SHA-256 skip-unchanged indexing, hybrid RRF search, isolation, and context builder."""

import math
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from backend.app.database.base import Base
from backend.app.database.session import build_engine
from backend.app.models.document import Document
from backend.app.models.element import DocumentElement as ORMElement
from backend.app.models.workspace import Profile, Workspace
from backend.app.retrieval.chunking import build_chunks_from_elements
from backend.app.retrieval.context_builder import build_context
from backend.app.retrieval.hybrid_search import hybrid_search
from backend.app.retrieval.indexing import index_document_chunks
from backend.app.schemas.inference import EmbeddingResult


def _unit_vec(seed_weights: dict[int, float], dims: int = 512) -> list[float]:
    vec = [0.0] * dims
    for idx, val in seed_weights.items():
        vec[idx % dims] = val
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


class FakeEmbeddingGateway:
    """Deterministic 512-dim bag-of-topics embedder counting calls and input_type."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    def _encode_one(self, text: str) -> list[float]:
        low = text.lower()
        weights: dict[int, float] = {0: 0.01}
        if any(w in low for w in ("tcp", "handshake", "syn", "ack", "connection", "socket")):
            weights[1] = 1.0
        if any(w in low for w in ("http", "transport", "reliable", "web")):
            weights[2] = 0.7
        if any(w in low for w in ("photosynthesis", "chlorophyll", "plant", "sunlight")):
            weights[3] = 1.0
        if any(w in low for w in ("b+ tree", "btree", "database", "index")):
            weights[4] = 1.0
        return _unit_vec(weights)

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
        self.calls.append((input_type, len(texts)))
        return EmbeddingResult(
            embeddings=[self._encode_one(t) for t in texts],
            dimensions=512,
            model="Qwen/Qwen3-Embedding-0.6B",
            count=len(texts),
            input_type=input_type,  # type: ignore[arg-type]
            latency_ms=12.0,
        )


@pytest.fixture()
def db_session(tmp_path: Path):
    engine = build_engine(f"sqlite:///{tmp_path / 'retrieval_test.db'}")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SessionLocal() as db:
        yield db
    engine.dispose()


def _seed_workspace_and_doc(
    db: Session,
    *,
    owner_id: str,
    ws_id: str,
    doc_id: str,
    filename: str,
) -> None:
    if db.get(Profile, owner_id) is None:
        db.add(Profile(id=owner_id, email=f"{owner_id}@example.edu", display_name=owner_id))
    if db.get(Workspace, ws_id) is None:
        db.add(Workspace(id=ws_id, owner_id=owner_id, subject_name=f"Subject {ws_id}"))
    db.add(
        Document(
            id=doc_id,
            workspace_id=ws_id,
            owner_id=owner_id,
            filename=filename,
            file_type="pdf",
            mime_type="application/pdf",
            role="faculty_material",
            status="uploaded",
            object_key=f"workspaces/{ws_id}/documents/{doc_id}/{filename}",
            size_bytes=1234,
        )
    )
    db.flush()


def test_chunking_preserves_hierarchy_tables_figures_and_skips_headers() -> None:
    elements = [
        ORMElement(
            document_id="d1", workspace_id="w1", owner_id="u1",
            ir_element_id="hdr1", element_type="header", page_number=1, reading_order=1,
            text="CS-301 Lecture Notes",
        ),
        ORMElement(
            document_id="d1", workspace_id="w1", owner_id="u1",
            ir_element_id="h1", element_type="heading", page_number=1, reading_order=2,
            text="Transport Layer", metadata_json={"heading_level": 1},
        ),
        ORMElement(
            document_id="d1", workspace_id="w1", owner_id="u1",
            ir_element_id="h2", element_type="heading", page_number=1, reading_order=3,
            text="TCP Handshake", metadata_json={"heading_level": 2},
        ),
        ORMElement(
            document_id="d1", workspace_id="w1", owner_id="u1",
            ir_element_id="p1", element_type="paragraph", page_number=1, reading_order=4,
            text="TCP opens a connection using SYN, SYN-ACK, and ACK packets.",
        ),
        ORMElement(
            document_id="d1", workspace_id="w1", owner_id="u1",
            ir_element_id="t1", element_type="table", page_number=2, reading_order=5,
            table_json={"headers": ["Step", "Flag"], "rows": [["1", "SYN"], ["2", "SYN-ACK"]]},
        ),
        ORMElement(
            document_id="d1", workspace_id="w1", owner_id="u1",
            ir_element_id="fig1", element_type="diagram", page_number=2, reading_order=6,
            asset_key="workspaces/w1/documents/d1/assets/abc.png",
            vision_summary="Client -> Server SYN, Server -> Client SYN-ACK.",
        ),
    ]

    drafts = build_chunks_from_elements(elements, max_words=500)
    assert len(drafts) == 1
    ch = drafts[0]
    assert ch.heading_path == "Transport Layer > TCP Handshake"
    assert ch.page_start == 1 and ch.page_end == 2
    assert "CS-301 Lecture Notes" not in ch.content
    assert "| Step | Flag |" in ch.content
    assert "[Figure Analysis]" in ch.content
    assert ch.asset_keys == ["workspaces/w1/documents/d1/assets/abc.png"]
    assert "hdr1" not in ch.element_ids
    assert "fig1" in ch.element_ids


def test_indexing_reuses_unchanged_chunks_and_reembeds_only_changed(db_session: Session) -> None:
    _seed_workspace_and_doc(db_session, owner_id="u1", ws_id="ws1", doc_id="doc1", filename="net.pdf")
    db_session.add_all([
        ORMElement(
            document_id="doc1", workspace_id="ws1", owner_id="u1",
            ir_element_id="h1", element_type="heading", page_number=1, reading_order=1,
            text="TCP", metadata_json={"heading_level": 1},
        ),
        ORMElement(
            document_id="doc1", workspace_id="ws1", owner_id="u1",
            ir_element_id="p1", element_type="paragraph", page_number=1, reading_order=2,
            text="TCP uses SYN, SYN-ACK, and ACK.",
        ),
        ORMElement(
            document_id="doc1", workspace_id="ws1", owner_id="u1",
            ir_element_id="h2", element_type="heading", page_number=2, reading_order=3,
            text="Biology", metadata_json={"heading_level": 1},
        ),
        ORMElement(
            document_id="doc1", workspace_id="ws1", owner_id="u1",
            ir_element_id="p2", element_type="paragraph", page_number=2, reading_order=4,
            text="Photosynthesis converts sunlight into energy in plant leaves.",
        ),
    ])
    db_session.commit()

    gw = FakeEmbeddingGateway()
    s1 = index_document_chunks(db_session, document_id="doc1", workspace_id="ws1", ai_gateway=gw)  # type: ignore[arg-type]
    assert s1.total_chunks == 2
    assert s1.embedded_chunks == 2
    assert s1.reused_chunks == 0
    assert gw.calls == [("document", 2)]

    # Re-index unchanged -> 0 new embedding calls
    s2 = index_document_chunks(db_session, document_id="doc1", workspace_id="ws1", ai_gateway=gw)  # type: ignore[arg-type]
    assert s2.total_chunks == 2
    assert s2.embedded_chunks == 0
    assert s2.reused_chunks == 2
    assert len(gw.calls) == 1

    # Change ONLY paragraph 2 -> embeds only 1 chunk
    el_p2 = db_session.query(ORMElement).filter_by(ir_element_id="p2").one()
    el_p2.text = "Photosynthesis occurs inside chloroplasts using sunlight and water."
    db_session.commit()

    s3 = index_document_chunks(db_session, document_id="doc1", workspace_id="ws1", ai_gateway=gw)  # type: ignore[arg-type]
    assert s3.total_chunks == 2
    assert s3.embedded_chunks == 1
    assert s3.reused_chunks == 1
    assert gw.calls[-1] == ("document", 1)


def test_hybrid_search_ranks_best_match_isolates_workspace_and_builds_context(db_session: Session) -> None:
    _seed_workspace_and_doc(db_session, owner_id="u1", ws_id="ws_a", doc_id="d_tcp", filename="tcp_slides.pdf")
    _seed_workspace_and_doc(db_session, owner_id="u1", ws_id="ws_a", doc_id="d_bio", filename="plants.pdf")
    _seed_workspace_and_doc(db_session, owner_id="u2", ws_id="ws_b", doc_id="d_secret", filename="secret_tcp.pdf")

    db_session.add_all([
        ORMElement(
            document_id="d_tcp", workspace_id="ws_a", owner_id="u1",
            ir_element_id="t1", element_type="heading", page_number=1, reading_order=1,
            text="TCP Connection Setup", metadata_json={"heading_level": 1},
        ),
        ORMElement(
            document_id="d_tcp", workspace_id="ws_a", owner_id="u1",
            ir_element_id="t2", element_type="paragraph", page_number=1, reading_order=2,
            text="TCP opens a reliable connection with SYN, SYN-ACK, and ACK packets.",
        ),
        ORMElement(
            document_id="d_tcp", workspace_id="ws_a", owner_id="u1",
            ir_element_id="t3", element_type="diagram", page_number=2, reading_order=3,
            asset_key="workspaces/ws_a/documents/d_tcp/assets/tcp_fig.png",
            vision_summary="Sequence diagram showing SYN -> SYN-ACK -> ACK.",
        ),
        ORMElement(
            document_id="d_tcp", workspace_id="ws_a", owner_id="u1",
            ir_element_id="t4", element_type="heading", page_number=3, reading_order=4,
            text="TCP Teardown", metadata_json={"heading_level": 1},
        ),
        ORMElement(
            document_id="d_tcp", workspace_id="ws_a", owner_id="u1",
            ir_element_id="t5", element_type="paragraph", page_number=3, reading_order=5,
            text="Connections close gracefully using FIN and ACK segments.",
        ),
        ORMElement(
            document_id="d_bio", workspace_id="ws_a", owner_id="u1",
            ir_element_id="b1", element_type="paragraph", page_number=1, reading_order=1,
            text="Photosynthesis converts sunlight into chemical energy in leaves.",
        ),
        ORMElement(
            document_id="d_secret", workspace_id="ws_b", owner_id="u2",
            ir_element_id="s1", element_type="paragraph", page_number=1, reading_order=1,
            text="SECRET SYN-ACK TCP handshake notes belonging to workspace B.",
        ),
    ])
    db_session.commit()

    gw = FakeEmbeddingGateway()
    index_document_chunks(db_session, document_id="d_tcp", workspace_id="ws_a", ai_gateway=gw)  # type: ignore[arg-type]
    index_document_chunks(db_session, document_id="d_bio", workspace_id="ws_a", ai_gateway=gw)  # type: ignore[arg-type]
    index_document_chunks(db_session, document_id="d_secret", workspace_id="ws_b", ai_gateway=gw)  # type: ignore[arg-type]

    hits = hybrid_search(
        db_session,
        workspace_id="ws_a",
        query="Explain SYN-ACK handshake connection",
        ai_gateway=gw,  # type: ignore[arg-type]
        top_k=5,
    )
    assert len(hits) >= 1
    assert hits[0].chunk.document_id == "d_tcp"
    assert hits[0].citation_label == "tcp_slides.pdf · p.1-2"
    assert all(h.chunk.workspace_id == "ws_a" for h in hits)
    assert all("SECRET" not in h.chunk.content for h in hits)
    assert gw.calls[-1] == ("query", 1)

    ctx = build_context(db_session, workspace_id="ws_a", hits=hits[:1], max_words=500, neighbor_radius=1)
    assert "[Source 1: tcp_slides.pdf · p.1-2 | TCP Connection Setup]" in ctx.formatted_text
    assert "TCP Teardown" in ctx.formatted_text  # neighbor chunk included
    assert ctx.asset_keys == ["workspaces/ws_a/documents/d_tcp/assets/tcp_fig.png"]
    assert len(ctx.citations) == 2
