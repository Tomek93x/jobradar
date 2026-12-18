"""Offline evaluation of matching against manual relevance labels (`jobradar eval`).

Three rankings of the active offers for a CV are compared:
- embeddings: cosine similarity of the CV and offer vectors (what the match list shows);
- hybrid: the same vectors fused (RRF) with full-text search for the CV's technologies;
- embeddings + LLM: the top LLM_RERANK by embeddings reordered by the stored LLM score.

Labels are incomplete (nobody labels hundreds of offers per CV), so the metrics use
condensed lists (Sakai, 2007): unlabelled offers are removed from each ranking before
cutting it at k. The share of labelled offers in the raw top 10 is reported alongside, so a
method that ranks mostly unknown offers is visible.

- nDCG@10 with gains 2 (pasuje), 1 (częściowo), 0 (nie pasuje): exponential gain
  2^g - 1, log2 discount; the ideal ranking is all the CV's labels sorted by gain.
- P@5: share of the first 5 (condensed) offers labelled "pasuje" or "częściowo".
Scores are averaged over the CVs that have at least one relevant label (macro average).
"""

import enum
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from jobradar.models import CV, JobOffer, MatchResult, RelevanceLabel
from jobradar.repositories.matching import top_offers_for_cv
from jobradar.repositories.search import any_terms_query, hybrid_search
from jobradar.services.assessment import input_hash_for, is_current
from jobradar.skills.extraction import cv_skills

NDCG_K = 10
PRECISION_K = 5
DEPTH = 100  # how deep each ranking goes before condensing
LLM_RERANK = 20  # the LLM reorders this many of the best embedding matches

START_MARKER = "<!-- eval:start -->"
END_MARKER = "<!-- eval:end -->"


class Method(enum.StrEnum):
    EMBEDDINGS = "embeddings"
    HYBRID = "hybrid"
    EMBEDDINGS_LLM = "embeddings+llm"


METHOD_LABELS = {
    Method.EMBEDDINGS: "Same embeddingi",
    Method.HYBRID: "Hybryda (pełny tekst + embeddingi, RRF)",
    Method.EMBEDDINGS_LLM: f"Embeddingi + ocena LLM (top {LLM_RERANK})",
}


def dcg(gains: Sequence[int]) -> float:
    return float(sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(gains)))


def ndcg_at_k(ranked: Sequence[int], all_labels: Sequence[int], k: int = NDCG_K) -> float | None:
    """nDCG@k of condensed `ranked` gains; None when the CV has no relevant label at all."""
    ideal = dcg(sorted(all_labels, reverse=True)[:k])
    return dcg(ranked[:k]) / ideal if ideal > 0 else None


def precision_at_k(ranked: Sequence[int], k: int = PRECISION_K) -> float:
    return sum(1 for g in ranked[:k] if g >= 1) / k


def llm_rerank(
    by_embedding: Sequence[int], llm_scores: dict[int, int], top: int = LLM_RERANK
) -> list[int]:
    """Reorder the first `top` offers by LLM score (assessed ones first), keep the rest."""
    head = list(by_embedding[:top])
    position = {offer_id: i for i, offer_id in enumerate(head)}
    head.sort(
        key=lambda o: (0, -llm_scores[o], position[o]) if o in llm_scores else (1, position[o])
    )
    return head + list(by_embedding[top:])


@dataclass(frozen=True)
class MethodScore:
    ndcg: float
    precision: float
    judged_top10: float  # share of the raw top 10 that has a label


@dataclass
class CvEvaluation:
    cv_id: int
    title: str
    labels: int
    relevant: int
    llm_assessed: int  # offers of the embedding top LLM_RERANK with a current LLM score
    scores: dict[Method, MethodScore] = field(default_factory=dict)


@dataclass
class EvaluationReport:
    cvs: list[CvEvaluation]

    def mean(self, method: Method) -> MethodScore | None:
        scored = [cv.scores[method] for cv in self.cvs if method in cv.scores]
        if not scored:
            return None
        return MethodScore(
            ndcg=mean(s.ndcg for s in scored),
            precision=mean(s.precision for s in scored),
            judged_top10=mean(s.judged_top10 for s in scored),
        )


async def _llm_scores(
    session: AsyncSession, model: str, cv: CV, offer_ids: Sequence[int]
) -> dict[int, int]:
    """Current (same inputs, same model) LLM scores of the given offers for the CV."""
    if not offer_ids:
        return {}
    offers = {
        o.id: o
        for o in (
            await session.execute(
                select(JobOffer)
                .options(joinedload(JobOffer.company))
                .where(JobOffer.id.in_(offer_ids))
            )
        ).scalars()
    }
    matches = (
        await session.execute(
            select(MatchResult).where(
                MatchResult.cv_id == cv.id, MatchResult.offer_id.in_(offer_ids)
            )
        )
    ).scalars()
    scores = {}
    for match in matches:
        offer = offers.get(match.offer_id)
        if offer is not None and is_current(match, input_hash_for(model, cv, offer)):
            assert match.llm_score is not None
            scores[match.offer_id] = match.llm_score
    return scores


async def rankings(
    session: AsyncSession, cv: CV, llm_model: str
) -> tuple[dict[Method, list[int]], int]:
    """Offer ids ranked by each method (DEPTH deep) and the number of LLM-scored offers."""
    # The owner's offline tool: every offer, the portal ones included.
    by_embedding = [o.id for o, _ in await top_offers_for_cv(session, cv.id, DEPTH, private=True)]
    active = select(JobOffer).where(JobOffer.expired_at.is_(None))
    vector = [float(x) for x in cv.embedding] if cv.embedding is not None else None
    hybrid = await hybrid_search(
        session,
        active,
        tsquery=any_terms_query(sorted(cv_skills(cv.content))),
        vector=vector,
        limit=DEPTH,
    )
    scores = await _llm_scores(session, llm_model, cv, by_embedding[:LLM_RERANK])
    return {
        Method.EMBEDDINGS: by_embedding,
        Method.HYBRID: [h.offer_id for h in hybrid],
        Method.EMBEDDINGS_LLM: llm_rerank(by_embedding, scores),
    }, len(scores)


def score_ranking(ranking: Sequence[int], labels: dict[int, int]) -> MethodScore | None:
    condensed = [labels[o] for o in ranking if o in labels]
    ndcg = ndcg_at_k(condensed, list(labels.values()))
    if ndcg is None:
        return None
    judged = sum(1 for o in ranking[:NDCG_K] if o in labels) / NDCG_K
    return MethodScore(ndcg=ndcg, precision=precision_at_k(condensed), judged_top10=judged)


async def labelled_cvs(session: AsyncSession) -> list[int]:
    """CVs with at least one relevant ("pasuje"/"częściowo") label and a vector."""
    rows = await session.execute(
        select(RelevanceLabel.cv_id)
        .join(CV, CV.id == RelevanceLabel.cv_id)
        .where(CV.embedding.is_not(None))
        .group_by(RelevanceLabel.cv_id)
        .having(func.max(RelevanceLabel.label) >= 1)
        .order_by(RelevanceLabel.cv_id)
    )
    return list(rows.scalars())


async def evaluate(
    session: AsyncSession, llm_model: str, cv_ids: Sequence[int] | None = None
) -> EvaluationReport:
    report = EvaluationReport(cvs=[])
    for cv_id in cv_ids if cv_ids is not None else await labelled_cvs(session):
        cv = await session.get(CV, cv_id)
        if cv is None or cv.embedding is None:
            continue
        rows = await session.execute(
            select(RelevanceLabel.offer_id, RelevanceLabel.label).where(
                RelevanceLabel.cv_id == cv_id
            )
        )
        labels = {offer_id: label for offer_id, label in rows}
        ranked, assessed = await rankings(session, cv, llm_model)
        result = CvEvaluation(
            cv_id=cv.id,
            title=cv.title,
            labels=len(labels),
            relevant=sum(1 for g in labels.values() if g >= 1),
            llm_assessed=assessed,
        )
        for method, ranking in ranked.items():
            score = score_ranking(ranking, labels)
            if score is not None:
                result.scores[method] = score
        if result.scores:
            report.cvs.append(result)
    return report


def _pct(value: float) -> str:
    return f"{100 * value:.0f}%"


def render_markdown(report: EvaluationReport, *, generated: str) -> str:
    if not report.cvs:
        return "_Brak CV z etykietami: oceń oferty w narzędziu „Ocena trafności”._\n"
    lines = [
        f"Wygenerowano: {generated} · CV: {len(report.cvs)} · etykiet: "
        f"{sum(cv.labels for cv in report.cvs)}",
        "",
        "| Metoda | nDCG@10 | P@5 | Ocenione w top 10 |",
        "|---|---:|---:|---:|",
    ]
    for method in Method:
        score = report.mean(method)
        if score is not None:
            lines.append(
                f"| {METHOD_LABELS[method]} | {score.ndcg:.3f} | {score.precision:.2f} "
                f"| {_pct(score.judged_top10)} |"
            )
    lines += ["", "| CV | Etykiet (trafnych) | Ocen LLM w top 20 |", "|---|---:|---:|"]
    for cv in report.cvs:
        title = cv.title.replace("|", "/")
        lines.append(f"| {title} | {cv.labels} ({cv.relevant}) | {cv.llm_assessed} |")
    return "\n".join(lines) + "\n"


def write_report(path: Path, table: str) -> None:
    """Replace the generated block between the markers (or append it with the markers)."""
    block = f"{START_MARKER}\n{table}{END_MARKER}"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    pattern = re.compile(re.escape(START_MARKER) + ".*?" + re.escape(END_MARKER), re.DOTALL)
    if pattern.search(text):
        text = pattern.sub(lambda _: block, text)
    else:
        text = text.rstrip("\n") + ("\n\n" if text else "") + block + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
