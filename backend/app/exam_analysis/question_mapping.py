"""Map extracted past-paper questions to canonical workspace topics using names and aliases."""

from collections.abc import Sequence
from dataclasses import dataclass
import re

from backend.app.exam_analysis.paper_parser import ParsedPaperQuestion
from backend.app.knowledge.topic_normalization import normalize_tokens
from backend.app.models.topic import Topic

_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+")


@dataclass(frozen=True)
class MappedPaperQuestion:
    question: ParsedPaperQuestion
    topic_id: str | None
    topic_name: str | None
    match_confidence: float | None
    match_reason: str | None


def _norm_phrase(text: str) -> str:
    return " ".join(tok.lower() for tok in _TOKEN_RE.findall(text))


def map_questions_to_topics(
    questions: Sequence[ParsedPaperQuestion],
    topics: Sequence[Topic],
) -> list[MappedPaperQuestion]:
    """Match each historical question to the best canonical Topic by phrase or token overlap."""
    topic_index: list[tuple[Topic, list[str], list[set[str]]]] = []
    for t in topics:
        names = [t.name, *(t.aliases_json or [])]
        phrases = list(dict.fromkeys(_norm_phrase(n) for n in names if len(_norm_phrase(n)) >= 4))
        tsets = [set(normalize_tokens(n)) for n in names if normalize_tokens(n)]
        topic_index.append((t, phrases, tsets))

    results: list[MappedPaperQuestion] = []
    for q in questions:
        q_phrase = _norm_phrase(q.question_text)
        q_tokens = set(normalize_tokens(q.question_text))

        best_topic: Topic | None = None
        best_score = 0.0
        best_reason: str | None = None

        for topic, phrases, tsets in topic_index:
            score = 0.0
            reason = ""
            # Strongest: exact phrase match against topic name or alias
            for p in phrases:
                if p in q_phrase:
                    p_score = 0.9 + min(0.09, len(p) / 500.0)
                    if p_score > score:
                        score = p_score
                        reason = "phrase_match"
            # Secondary: token overlap
            if score == 0.0 and q_tokens:
                for tset in tsets:
                    if not tset:
                        continue
                    overlap = len(tset & q_tokens) / len(tset)
                    if overlap >= 0.6 and len(tset & q_tokens) >= min(2, len(tset)):
                        if overlap * 0.85 > score:
                            score = round(overlap * 0.85, 3)
                            reason = "token_overlap"

            if score > best_score:
                best_score = score
                best_topic = topic
                best_reason = reason

        results.append(
            MappedPaperQuestion(
                question=q,
                topic_id=best_topic.id if best_topic is not None else None,
                topic_name=best_topic.name if best_topic is not None else None,
                match_confidence=round(best_score, 3) if best_topic is not None else None,
                match_reason=best_reason,
            )
        )
    return results
