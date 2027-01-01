"""Offline Phase 9 tests: multi-photo stitching, dedup, distinct-paper ranking, no-paper mode, and isolation."""

from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from backend.app.database.base import Base
from backend.app.database.session import build_engine
from backend.app.models.document import Document
from backend.app.models.element import DocumentElement as ORMElement
from backend.app.models.topic import Topic
from backend.app.models.workspace import Profile, Workspace
from backend.app.pipelines.exam_pipeline import run_exam_analysis


@pytest.fixture()
def db_session(tmp_path: Path):
    engine = build_engine(f"sqlite:///{tmp_path / 'questions_test.db'}")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SessionLocal() as db:
        yield db
    engine.dispose()


def _seed_ws(db: Session, owner: str, ws: str) -> None:
    if db.get(Profile, owner) is None:
        db.add(Profile(id=owner, email=f"{owner}@example.edu", display_name=owner))
    if db.get(Workspace, ws) is None:
        db.add(Workspace(id=ws, owner_id=owner, subject_name=f"WS {ws}"))
    db.flush()


def _add_paper_doc(
    db: Session,
    *,
    owner: str,
    ws: str,
    doc_id: str,
    filename: str,
    paper_group_id: str | None = None,
    page_order: int | None = None,
    exam_year: int | None = None,
    exam_type: str | None = None,
    sha256: str | None = None,
) -> None:
    db.add(
        Document(
            id=doc_id,
            workspace_id=ws,
            owner_id=owner,
            filename=filename,
            file_type="png" if paper_group_id else "pdf",
            mime_type="image/png" if paper_group_id else "application/pdf",
            role="past_paper",
            status="uploaded",
            object_key=f"workspaces/{ws}/documents/{doc_id}/{filename}",
            size_bytes=512,
            sha256=sha256,
            paper_group_id=paper_group_id,
            page_order=page_order,
            exam_year=exam_year,
            exam_type=exam_type,
        )
    )
    db.flush()


def _add_text_el(db: Session, owner: str, ws: str, doc_id: str, ir_id: str, order: int, page: int, text: str) -> None:
    db.add(
        ORMElement(
            document_id=doc_id,
            workspace_id=ws,
            owner_id=owner,
            ir_element_id=ir_id,
            element_type="paragraph",
            page_number=page,
            reading_order=order,
            text=text,
        )
    )


def test_multi_photo_paper_stitches_cross_page_question_as_one_paper(db_session: Session) -> None:
    _seed_ws(db_session, "u1", "ws_a")
    db_session.add(
        Topic(
            id="t_tcp",
            workspace_id="ws_a",
            owner_id="u1",
            name="TCP 3-Way Handshake",
            normalized_key="3-handshake-tcp-way",
            aliases_json=["three-way handshake"],
            from_syllabus=True,
            coverage_status="COVERED",
            meaningful_word_count=120,
        )
    )
    # 2 photos of the SAME 2025 Endsem paper
    _add_paper_doc(
        db_session, owner="u1", ws="ws_a", doc_id="p_2025_1", filename="page1.png",
        paper_group_id="grp-2025", page_order=1, exam_year=2025, exam_type="Endsem", sha256="sha_p1",
    )
    _add_paper_doc(
        db_session, owner="u1", ws="ws_a", doc_id="p_2025_2", filename="page2.png",
        paper_group_id="grp-2025", page_order=2, exam_year=2025, exam_type="Endsem", sha256="sha_p2",
    )
    _add_text_el(
        db_session, "u1", "ws_a", "p_2025_1", "e1", 1, 1,
        "Q1. Explain the TCP three-way handshake process in detail.",
    )
    _add_text_el(
        db_session, "u1", "ws_a", "p_2025_2", "e2", 1, 1,
        "Include packet flags SYN, SYN-ACK, and ACK with a diagram. [10 marks]",
    )
    # Duplicate upload of identical PDF must NOT count twice
    _add_paper_doc(
        db_session, owner="u1", ws="ws_a", doc_id="p_2023_a", filename="endsem2023.pdf",
        exam_year=2023, exam_type="Endsem", sha256="sha_same_2023",
    )
    _add_paper_doc(
        db_session, owner="u1", ws="ws_a", doc_id="p_2023_dup", filename="endsem2023_copy.pdf",
        exam_year=2023, exam_type="Endsem", sha256="sha_same_2023",
    )
    _add_text_el(
        db_session, "u1", "ws_a", "p_2023_a", "e3", 1, 1,
        "Q2. Trace the TCP three-way handshake between client and server. [8 marks]",
    )
    _add_text_el(
        db_session, "u1", "ws_a", "p_2023_dup", "e4", 1, 1,
        "Q2. Trace the TCP three-way handshake between client and server. [8 marks]",
    )
    db_session.commit()

    res = run_exam_analysis(
        db_session,
        workspace_id="ws_a",
        owner_id="u1",
        use_llm=False,
        current_year=2026,
    )
    assert res.has_past_papers is True
    assert res.distinct_paper_count == 2  # NOT 4!
    assert len(res.extracted_paper_questions) == 2

    stitched = next(q for q in res.extracted_paper_questions if q.paper_key == "grp-2025")
    assert stitched.page_start == 1 and stitched.page_end == 2
    assert stitched.source_document_ids == ["p_2025_1", "p_2025_2"]
    assert "Include packet flags SYN, SYN-ACK, and ACK" in stitched.question_text
    assert stitched.marks == 10.0

    assert len(res.historical_questions) == 1
    hq = res.historical_questions[0]
    assert hq.source_kind == "historical"
    assert hq.distinct_paper_count == 2
    assert hq.priority_tier == "high"
    assert hq.years_seen == [2023, 2025]
    assert hq.avg_marks == 9.0


def test_no_past_papers_generates_clearly_labeled_practice_and_isolates_ws(db_session: Session) -> None:
    _seed_ws(db_session, "u1", "ws_a")
    _seed_ws(db_session, "u2", "ws_b")

    db_session.add_all([
        Topic(
            id="t1", workspace_id="ws_a", owner_id="u1",
            name="Deadlock Avoidance", normalized_key="avoidance-deadlock",
            from_syllabus=True, coverage_status="COVERED", meaningful_word_count=150,
        ),
        Topic(
            id="t2", workspace_id="ws_a", owner_id="u1",
            name="Page Replacement Diagram", normalized_key="diagram-page-replacement",
            from_syllabus=False, coverage_status="VISUAL_ONLY", visual_count=1, meaningful_word_count=10,
        ),
        Topic(
            id="t3", workspace_id="ws_a", owner_id="u1",
            name="Missing Topic", normalized_key="missing-topic",
            from_syllabus=True, coverage_status="MISSING", meaningful_word_count=0,
        ),
    ])
    # Secret paper in workspace B (must never leak into ws_a)
    _add_paper_doc(db_session, owner="u2", ws="ws_b", doc_id="b_doc", filename="secret.pdf", exam_year=2026)
    _add_text_el(db_session, "u2", "ws_b", "b_doc", "be1", 1, 1, "Q1. SECRET Deadlock Avoidance question. [10 marks]")
    db_session.commit()

    res = run_exam_analysis(db_session, workspace_id="ws_a", owner_id="u1", use_llm=False)
    assert res.has_past_papers is False
    assert res.distinct_paper_count == 0
    assert res.historical_questions == []
    assert len(res.practice_questions) == 2  # MISSING topic excluded
    assert all(q.source_kind == "practice_generated" for q in res.practice_questions)
    assert all("SECRET" not in q.question_text for q in res.practice_questions)
    assert all("not from a past paper" in q.reason for q in res.practice_questions)
    assert res.practice_questions[0].topic_name == "Deadlock Avoidance"
