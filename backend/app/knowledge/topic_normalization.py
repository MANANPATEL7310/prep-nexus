"""Deterministic-first topic normalization with embedding similarity, caching, and optional LLM."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import re
from typing import Any

from sqlalchemy.orm import Session

from backend.app.core.logging import get_logger
from backend.app.knowledge.topic_extraction import CandidateTopic
from backend.app.providers.ai_gateway import AIGateway
from backend.app.schemas.inference import ChatMessage

logger = get_logger(__name__)

_PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "topics.md"
_WORD_NUM_MAP = {
    "three": "3",
    "two": "2",
    "four": "4",
    "one": "1",
    "first": "1",
    "second": "2",
    "third": "3",
}
_FILLER_TOKENS = frozenset({
    "a", "an", "and", "at", "by", "for", "from", "in", "into", "is",
    "of", "on", "or", "overview", "introduction", "intro", "basics",
    "the", "to", "with", "using", "about", "distributed", "system",
    "systems", "definition", "techniques", "fundamentals",
})
_PREFIX_DASH_RE = re.compile(r"^.{3,35}\s+[–—-]\s+(.{4,})$")
_QUALIFIER_TOKEN_RE = re.compile(r"(?:ipv[46]|v\d+|\d+|[a-z]+\d+)", re.IGNORECASE)
_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+")

HIGH_SIMILARITY_MERGE = 0.90
AMBIGUOUS_SIMILARITY_LOW = 0.72
AMBIGUOUS_JACCARD_LOW = 0.40


@dataclass(frozen=True)
class CachedDecision:
    key_a: str
    key_b: str
    should_merge: bool
    canonical_name: str | None = None
    decision_source: str = "cache"
    similarity_score: float | None = None
    reason: str | None = None


@dataclass
class NormalizedTopicGroup:
    canonical_name: str
    normalized_key: str
    aliases: list[str] = field(default_factory=list)
    unit_number: int | None = None
    unit_name: str | None = None
    from_syllabus: bool = False
    display_order: int = 0
    candidates: list[CandidateTopic] = field(default_factory=list)


@dataclass
class NormalizationStats:
    llm_pairs_checked: int = 0
    cached_pairs_reused: int = 0
    new_decisions: list[CachedDecision] = field(default_factory=list)


def _strip_section_prefix(name: str) -> str:
    """Turn 'Scaling Techniques – Hide Communication Latency' into 'Hide Communication Latency'."""
    m = _PREFIX_DASH_RE.match(name.strip())
    if m and len(m.group(1).strip()) >= 5:
        return m.group(1).strip()
    return name.strip()


_DOMAIN_EQUIV_RE = re.compile(r"\bdistribution\s+transparency\b", re.IGNORECASE)


def normalize_tokens(name: str) -> list[str]:
    stripped = _strip_section_prefix(name)
    stripped = _DOMAIN_EQUIV_RE.sub("transparency", stripped)
    raw_tokens = [tok.lower() for tok in _TOKEN_RE.findall(stripped)]
    out: list[str] = []
    for tok in raw_tokens:
        mapped = _WORD_NUM_MAP.get(tok, tok)
        if mapped in _FILLER_TOKENS:
            continue
        out.append(mapped)
    return out


def normalize_topic_key(name: str) -> str:
    tokens = normalize_tokens(name)
    if not tokens:
        fallback = [tok.lower() for tok in _TOKEN_RE.findall(name) if tok.lower() not in ("a", "an", "the", "of", "in")]
        if fallback:
            return "-".join(sorted(set(fallback)))[:240]
        return re.sub(r"\s+", "-", name.strip().lower())[:200]
    return "-".join(sorted(set(tokens)))[:240]


def _pair_key(k1: str, k2: str) -> tuple[str, str]:
    return (k1, k2) if k1 <= k2 else (k2, k1)


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _jaccard(tokens_a: set[str], tokens_b: set[str]) -> float:
    if not tokens_a or not tokens_b:
        return 0.0
    return len(tokens_a & tokens_b) / len(tokens_a | tokens_b)


def has_conflicting_qualifier(name_a: str, name_b: str) -> bool:
    """Prevent false merges between distinct versions/numbers (IPv4 vs IPv6, Unit 1 vs Unit 2)."""
    qa = {t.lower() for t in _QUALIFIER_TOKEN_RE.findall(name_a)}
    qb = {t.lower() for t in _QUALIFIER_TOKEN_RE.findall(name_b)}
    # Replace word numbers like 'three' -> '3' so '3-way' and 'three-way' stay compatible
    norm_a = {_WORD_NUM_MAP.get(t, t) for t in qa}
    norm_b = {_WORD_NUM_MAP.get(t, t) for t in qb}
    if norm_a and norm_b and norm_a != norm_b:
        return True
    # Also guard 'part a' vs 'part b', 'phase 1' vs 'phase 2', 'type a' vs 'type b'
    part_re = re.compile(r"\b(?:part|type|layer|version|level|algorithm|class)\s+([a-z0-9]+)\b", re.I)
    pa = {m.lower() for m in part_re.findall(name_a)}
    pb = {m.lower() for m in part_re.findall(name_b)}
    if pa and pb and pa != pb:
        return True
    return False


def _pick_canonical(group_a: NormalizedTopicGroup, group_b: NormalizedTopicGroup) -> str:
    if group_a.from_syllabus and not group_b.from_syllabus:
        return group_a.canonical_name
    if group_b.from_syllabus and not group_a.from_syllabus:
        return group_b.canonical_name
    # Prefer cleaner, slightly more descriptive title
    if len(group_a.candidates) != len(group_b.candidates):
        return (
            group_a.canonical_name
            if len(group_a.candidates) > len(group_b.candidates)
            else group_b.canonical_name
        )
    return (
        group_a.canonical_name
        if len(group_a.canonical_name) <= len(group_b.canonical_name)
        else group_b.canonical_name
    )


def _merge_groups(
    target: NormalizedTopicGroup,
    other: NormalizedTopicGroup,
    canonical_name: str,
) -> NormalizedTopicGroup:
    all_names = [
        target.canonical_name,
        other.canonical_name,
        *target.aliases,
        *other.aliases,
        *(c.name for c in target.candidates),
        *(c.name for c in other.candidates),
    ]
    aliases: list[str] = []
    seen_low: set[str] = {canonical_name.strip().lower()}
    for nm in all_names:
        clean = nm.strip()
        low = clean.lower()
        if clean and low not in seen_low:
            seen_low.add(low)
            aliases.append(clean)

    unit_num = target.unit_number if target.unit_number is not None else other.unit_number
    unit_name = target.unit_name if target.unit_name is not None else other.unit_name
    if other.from_syllabus and not target.from_syllabus:
        unit_num = other.unit_number
        unit_name = other.unit_name

    return NormalizedTopicGroup(
        canonical_name=canonical_name,
        normalized_key=target.normalized_key,
        aliases=aliases,
        unit_number=unit_num,
        unit_name=unit_name,
        from_syllabus=target.from_syllabus or other.from_syllabus,
        display_order=min(target.display_order, other.display_order),
        candidates=[*target.candidates, *other.candidates],
    )


def _ask_llm_pair(
    name_a: str,
    name_b: str,
    *,
    ai_gateway: AIGateway,
    db: Session | None,
    owner_id: str | None,
    workspace_id: str | None,
) -> tuple[bool, str | None, str]:
    prompt = _PROMPT_PATH.read_text(encoding="utf-8").strip()
    user_msg = f"Topic A: {name_a}\nTopic B: {name_b}"
    res = ai_gateway.generate_text(
        [
            ChatMessage(role="system", content=prompt),
            ChatMessage(role="user", content=user_msg),
        ],
        task_type="topic_normalization",
        prefer_groq=True,  # Lightweight reasoning prefers Groq free tier within quota, falls back to Modal
        max_tokens=200,
        temperature=0.0,
        db=db,
        owner_id=owner_id,
        workspace_id=workspace_id,
    )
    raw = res.content.strip()
    # Extract JSON object cleanly even if wrapped in markdown fences
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        raise ValueError("LLM returned non-JSON topic normalization output.")
    parsed: dict[str, Any] = json.loads(match.group(0))
    should_merge = bool(parsed.get("merge", False))
    canonical = parsed.get("canonical")
    canonical_str = canonical.strip()[:240] if isinstance(canonical, str) and canonical.strip() else None
    reason = str(parsed.get("reason") or f"llm:{res.provider}")[:300]
    return should_merge, canonical_str, reason


def normalize_topics(
    candidates: Sequence[CandidateTopic],
    *,
    topic_embeddings: Mapping[str, Sequence[float]] | None = None,
    cached_decisions: dict[tuple[str, str], CachedDecision] | None = None,
    use_llm: bool = False,
    ai_gateway: AIGateway | None = None,
    db: Session | None = None,
    owner_id: str | None = None,
    workspace_id: str | None = None,
) -> tuple[list[NormalizedTopicGroup], NormalizationStats]:
    """Group exact/synonym topics deterministically; use optional LLM ONLY on ambiguous pairs."""
    stats = NormalizationStats()
    if not candidates:
        return [], stats

    # Step 1: Deterministic exact normalized-key grouping (preserves all original names as aliases)
    groups_by_key: dict[str, NormalizedTopicGroup] = {}
    for cand in sorted(candidates, key=lambda c: (not c.from_syllabus, c.order_hint)):
        key = normalize_topic_key(cand.name)
        existing = groups_by_key.get(key)
        if existing is None:
            groups_by_key[key] = NormalizedTopicGroup(
                canonical_name=cand.name,
                normalized_key=key,
                aliases=[],
                unit_number=cand.unit_number,
                unit_name=cand.unit_name,
                from_syllabus=cand.from_syllabus,
                display_order=cand.order_hint,
                candidates=[cand],
            )
        else:
            existing.candidates.append(cand)
            if cand.name.strip().lower() != existing.canonical_name.strip().lower():
                existing_low = {a.lower() for a in existing.aliases}
                if cand.name.strip().lower() not in existing_low:
                    existing.aliases.append(cand.name.strip())
            if cand.from_syllabus and not existing.from_syllabus:
                existing.from_syllabus = True
                existing.canonical_name = cand.name
                existing.unit_number = cand.unit_number
                existing.unit_name = cand.unit_name

    groups = list(groups_by_key.values())
    emb_map = topic_embeddings or {}
    decision_cache: dict[tuple[str, str], CachedDecision] = dict(cached_decisions or {})

    # Step 2: Pairwise semantic similarity + cached / optional-LLM resolution for ambiguous pairs
    i = 0
    while i < len(groups):
        j = i + 1
        while j < len(groups):
            ga = groups[i]
            gb = groups[j]

            # Never merge conflicting versions/numbers (IPv4 vs IPv6, Unit 1 vs Unit 2)
            if has_conflicting_qualifier(ga.canonical_name, gb.canonical_name):
                j += 1
                continue

            pkey = _pair_key(ga.normalized_key, gb.normalized_key)
            if pkey in decision_cache:
                dec = decision_cache[pkey]
                stats.cached_pairs_reused += 1
                if dec.should_merge:
                    canonical = dec.canonical_name or _pick_canonical(ga, gb)
                    groups[i] = _merge_groups(ga, gb, canonical)
                    groups.pop(j)
                    continue
                j += 1
                continue

            toks_a = set(normalize_tokens(ga.canonical_name))
            toks_b = set(normalize_tokens(gb.canonical_name))
            jac = _jaccard(toks_a, toks_b)
            vec_a = emb_map.get(ga.normalized_key) or emb_map.get(ga.canonical_name)
            vec_b = emb_map.get(gb.normalized_key) or emb_map.get(gb.canonical_name)
            sim = _cosine(vec_a, vec_b) if (vec_a is not None and vec_b is not None) else None

            # High embedding similarity (when available) merges deterministically if tokens also agree slightly
            if sim is not None and sim >= HIGH_SIMILARITY_MERGE and jac >= 0.34:
                canonical = _pick_canonical(ga, gb)
                dec = CachedDecision(
                    key_a=pkey[0],
                    key_b=pkey[1],
                    should_merge=True,
                    canonical_name=canonical,
                    decision_source="embedding_high",
                    similarity_score=sim,
                    reason=f"High semantic similarity ({sim:.3f}) with matching qualifiers.",
                )
                decision_cache[pkey] = dec
                stats.new_decisions.append(dec)
                groups[i] = _merge_groups(ga, gb, canonical)
                groups.pop(j)
                continue

            # Ambiguous pair band: ONLY call LLM when explicitly enabled
            is_ambiguous = (
                (sim is not None and AMBIGUOUS_SIMILARITY_LOW <= sim < HIGH_SIMILARITY_MERGE)
                or (AMBIGUOUS_JACCARD_LOW <= jac < 0.85)
            )
            if is_ambiguous and use_llm and ai_gateway is not None:
                try:
                    merge, llm_canonical, reason = _ask_llm_pair(
                        ga.canonical_name,
                        gb.canonical_name,
                        ai_gateway=ai_gateway,
                        db=db,
                        owner_id=owner_id,
                        workspace_id=workspace_id,
                    )
                    stats.llm_pairs_checked += 1
                    canonical = llm_canonical or _pick_canonical(ga, gb)
                    dec = CachedDecision(
                        key_a=pkey[0],
                        key_b=pkey[1],
                        should_merge=merge,
                        canonical_name=canonical if merge else None,
                        decision_source="llm",
                        similarity_score=sim,
                        reason=reason,
                    )
                    decision_cache[pkey] = dec
                    stats.new_decisions.append(dec)
                    if merge:
                        groups[i] = _merge_groups(ga, gb, canonical)
                        groups.pop(j)
                        continue
                except Exception as exc:
                    logger.warning(
                        "LLM topic normalization failed for '%s' vs '%s': %s",
                        ga.canonical_name,
                        gb.canonical_name,
                        type(exc).__name__,
                    )
            j += 1
        i += 1

    groups.sort(
        key=lambda g: (
            g.unit_number if g.unit_number is not None else 9999,
            g.display_order,
            g.canonical_name.lower(),
        )
    )
    return groups, stats
