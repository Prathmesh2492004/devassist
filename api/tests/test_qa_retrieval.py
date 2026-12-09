"""Search quality gate: the 50 evaluation questions must keep finding the code that answers them.

The fixture holds pallets/click at a pinned commit, already chunked and embedded, plus the
question vectors (see evals/qa_eval.py), so this runs the real hybrid search in Postgres
without any model. A change that makes search worse fails CI here.
"""

import pytest
from sqlalchemy.orm import Session

from evals.qa_cases import CASES
from evals.qa_eval import FIXTURE, load_fixture, score_retrieval, store_fixture

# Measured with qwen3-embedding:0.6b on the fixture: found in the top 8 for 94%, MRR 0.69.
# The gate sits a few points lower so that small ranking changes don't fail the build, but a
# real drop does.
MIN_FOUND_AT_8 = 0.90
MIN_MRR = 0.65


@pytest.mark.skipif(not FIXTURE.exists(), reason="run `python -m evals.qa_eval build` first")
def test_search_finds_the_code_behind_each_question(db: Session) -> None:
    fixture = load_fixture()
    repo = store_fixture(db, fixture)

    report = score_retrieval(db, repo, fixture)

    missed = [r.question for r in report.cases if r.rank is None or r.rank > 8]
    assert len(report.cases) == len(CASES)
    assert report.found_at_8 >= MIN_FOUND_AT_8, f"{report.summary()}; missed: {missed}"
    assert report.mrr >= MIN_MRR, report.summary()
