"""Evaluation against manual relevance labels: metrics, rankings, labelling UI, report."""

import math
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from jobradar import cli
from jobradar.config import Settings
from jobradar.models import CV, EMBEDDING_DIM, JobOffer, MatchResult, RelevanceLabel
from jobradar.services.assessment import input_hash_for
from jobradar.services.evaluation import (
    END_MARKER,
    START_MARKER,
    EvaluationReport,
    Method,
    dcg,
    evaluate,
    llm_rerank,
    ndcg_at_k,
    precision_at_k,
    render_markdown,
    score_ranking,
    write_report,
)
from tests.conftest import login_as
from tests.factories import make_company, make_offer, make_user_with_cv

MODEL = "fake-scorer"


def test_dcg_and_ndcg() -> None:
    assert dcg([2, 1]) == pytest.approx(3 + 1 / math.log2(3))
    assert ndcg_at_k([2, 1, 0], [0, 1, 2]) == pytest.approx(1.0)
    worst = ndcg_at_k([0, 1, 2], [2, 1, 0])
    assert worst == pytest.approx((1 / math.log2(3) + 3 / 2) / (3 + 1 / math.log2(3)))
    assert ndcg_at_k([0, 0], [0, 0]) is None  # nothing relevant to find
    # only the first k count; the ideal uses ALL the CV's labels, not just the ranked ones
    assert ndcg_at_k([2], [2, 2], k=1) == pytest.approx(1.0)
    assert ndcg_at_k([2], [2, 2], k=2) == pytest.approx(3 / (3 + 3 / math.log2(3)))


def test_precision_counts_partial_matches_as_relevant() -> None:
    assert precision_at_k([2, 1, 0, 0, 2, 2]) == pytest.approx(3 / 5)
    assert precision_at_k([2]) == pytest.approx(1 / 5)  # fewer than k judged: still / k


def test_llm_rerank_reorders_only_the_head() -> None:
    by_embedding = [1, 2, 3, 4, 5]
    assert llm_rerank(by_embedding, {3: 90, 1: 40, 5: 99}, top=3) == [3, 1, 2, 4, 5]


def test_score_ranking_condenses_unlabelled_offers() -> None:
    labels = {10: 2, 11: 0, 12: 1}
    score = score_ranking([99, 11, 98, 10, 12], labels)  # 98, 99 never labelled
    assert score is not None
    assert score.ndcg == pytest.approx(ndcg_at_k([0, 2, 1], [2, 0, 1]))
    assert score.precision == pytest.approx(2 / 5)
    assert score.judged_top10 == pytest.approx(3 / 10)
    assert score_ranking([1, 2], {1: 0}) is None


def axis(i: int, j: int | None = None, w: float = 0.0) -> list[float]:
    v = [0.0] * EMBEDDING_DIM
    v[i] = 1.0
    if j is not None:
        v[j] = w
    return v


async def labelled_setup(session: AsyncSession) -> tuple[CV, list[JobOffer]]:
    """CV on axis 0; offers ever further away; labels make the embedding order imperfect."""
    cv = await make_user_with_cv(session)
    cv.content = "Python, FastAPI, Kubernetes"
    cv.embedding = axis(0)
    company = await make_company(session)
    specs = [  # title, description, distance weight
        ("Java Developer", "Spring.", 0.1),
        ("Python Developer", "FastAPI, Kubernetes.", 0.3),
        ("Accountant", "Excel.", 0.5),
        ("Python Backend", "FastAPI and Python.", 0.7),
    ]
    offers = []
    for title, description, w in specs:
        offer = await make_offer(session, company, title, axis(0, 1, w), description)
        offer.source = "nofluffjobs"
        offers.append(offer)
    await session.flush()
    for offer, label in zip(offers, [0, 2, 0, 1], strict=True):
        session.add(RelevanceLabel(cv_id=cv.id, offer_id=offer.id, label=label))
    await session.flush()
    return cv, offers


async def test_evaluate_compares_the_three_methods(db_session: AsyncSession) -> None:
    cv, offers = await labelled_setup(db_session)
    # the LLM sees through the embedding: Python offers first
    for offer, score in zip(offers, [20, 90, 10, 70], strict=True):
        await db_session.refresh(offer, ["company"])
        db_session.add(
            MatchResult(cv_id=cv.id, offer_id=offer.id, similarity=0.5, llm_score=score,
                        llm_model=MODEL, llm_input_hash=input_hash_for(MODEL, cv, offer))
        )  # fmt: skip
    await db_session.commit()
    db_session.expunge_all()  # nothing loaded: the evaluation must not rely on lazy loads

    report = await evaluate(db_session, MODEL)

    (result,) = report.cvs
    assert (result.labels, result.relevant, result.llm_assessed) == (4, 2, 4)
    embeddings = result.scores[Method.EMBEDDINGS]
    assert embeddings.ndcg == pytest.approx(ndcg_at_k([0, 2, 0, 1], [0, 2, 0, 1]))
    assert result.scores[Method.EMBEDDINGS_LLM].ndcg == pytest.approx(1.0)
    # full text on the CV's technologies moves the Python offers up
    assert result.scores[Method.HYBRID].ndcg > embeddings.ndcg
    assert report.mean(Method.EMBEDDINGS) == embeddings


async def test_stale_llm_scores_are_ignored(db_session: AsyncSession) -> None:
    cv, offers = await labelled_setup(db_session)
    db_session.add(
        MatchResult(cv_id=cv.id, offer_id=offers[3].id, similarity=0.5, llm_score=99,
                    llm_model=MODEL, llm_input_hash="computed-for-an-older-cv")
    )  # fmt: skip
    await db_session.flush()
    (result,) = (await evaluate(db_session, MODEL)).cvs
    assert result.llm_assessed == 0
    assert result.scores[Method.EMBEDDINGS_LLM] == result.scores[Method.EMBEDDINGS]


def test_report_is_written_between_markers(tmp_path: Path) -> None:
    doc = tmp_path / "evaluation.md"
    doc.write_text(f"# Ewaluacja\n\n{START_MARKER}\nold\n{END_MARKER}\n\nMetodologia.\n", "utf-8")

    write_report(doc, "| new |\n")
    write_report(doc, "| newer |\n")

    text = doc.read_text("utf-8")
    assert "old" not in text and "| new |" not in text and "| newer |" in text
    assert text.endswith("Metodologia.\n") and text.count(START_MARKER) == 1
    fresh = tmp_path / "fresh.md"
    write_report(fresh, "| t |\n")
    assert fresh.read_text("utf-8") == f"{START_MARKER}\n| t |\n{END_MARKER}\n"


async def test_markdown_table(db_session: AsyncSession) -> None:
    await labelled_setup(db_session)
    table = render_markdown(await evaluate(db_session, MODEL), generated="2026-12-09")
    assert "| Same embeddingi |" in table and "Hybryda" in table and "nDCG@10" in table
    assert "Brak CV z etykietami" in render_markdown(EvaluationReport([]), generated="x")


def test_cli_eval_command(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    async def fake_eval(assess: bool, output: Path | None) -> None:
        calls.append((assess, output))

    monkeypatch.setattr(cli, "_eval", fake_eval)
    cli.main(["eval", "--assess", "--output", "docs/evaluation.md"])
    assert calls == [(True, Path("docs/evaluation.md"))]


# --- labelling page ---


async def test_labelling_page_and_setting_labels(
    client: AsyncClient, db_session: AsyncSession, app_settings: Settings
) -> None:
    app_settings.environment = "local"
    cv, offers = await labelled_setup(db_session)
    await db_session.execute(delete(RelevanceLabel).where(RelevanceLabel.offer_id == offers[0].id))
    login_as(client, cv.user_id)

    html = (await client.get(f"/app/cvs/{cv.id}/labels?offers=real")).text
    assert "Oceniono 3 z 4" in html
    # neutral order (by id), no similarity in sight
    positions = [html.index(o.title + "<") for o in offers]
    assert positions == sorted(positions) and "%" not in html.split("<tbody>")[1]

    row = await client.post(f"/app/cvs/{cv.id}/labels/{offers[0].id}", data={"label": "1"})
    assert 'aria-pressed="true"' in row.text and "labelled" in row.text
    await client.post(f"/app/cvs/{cv.id}/labels/{offers[0].id}", data={"label": "2"})
    stored = await db_session.scalar(
        select(RelevanceLabel.label).where(RelevanceLabel.offer_id == offers[0].id)
    )
    assert stored == 2  # updated, not duplicated

    cleared = await client.post(f"/app/cvs/{cv.id}/labels/{offers[1].id}", data={"label": ""})
    assert 'aria-pressed="true"' not in cleared.text
    bad = await client.post(f"/app/cvs/{cv.id}/labels/{offers[1].id}", data={"label": "7"})
    assert bad.status_code == 422


async def test_shared_demo_account_is_read_only_outside_local(
    client: AsyncClient, db_session: AsyncSession, app_settings: Settings
) -> None:
    app_settings.environment = "production"
    cv, offers = await labelled_setup(db_session)  # owned by a demo user
    login_as(client, cv.user_id)

    html = (await client.get(f"/app/cvs/{cv.id}/labels?offers=real")).text
    assert "tylko do podglądu" in html and "hx-post" not in html and "pasuje" in html
    response = await client.post(f"/app/cvs/{cv.id}/labels/{offers[0].id}", data={"label": "2"})
    assert response.status_code == 403

    other = await make_user_with_cv(db_session, email="other@example.com")
    login_as(client, other.user_id)
    assert (await client.get(f"/app/cvs/{cv.id}/labels")).status_code == 404
