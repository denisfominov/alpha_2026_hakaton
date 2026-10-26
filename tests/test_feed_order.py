from datetime import datetime, timedelta, timezone

from backend.analysis import storage
from backend.schemas import Insight


def insight(news_id):
    claim = {"text": "event happened", "provenance": "fact", "sources": [{"kind": "news", "ref": news_id}]}
    return Insight(company_uid="U_1", news_ids=[news_id], relevance=0.8, impact="medium", impact_reason="reason",
                   what_happened=[claim], why_it_matters=[{**claim, "provenance": "model"}])


def test_fresh_insight_goes_above_an_old_one_with_a_higher_score(tmp_path):
    conn = storage.connect(tmp_path / "insights.db")
    old = storage.save_insight(conn, insight("N_old"), score=4.0)
    new = storage.save_insight(conn, insight("N_new"), score=1.5)
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
    with conn:
        conn.execute("UPDATE insights SET created_at = ? WHERE id = ?", (week_ago, old))
    feed = storage.company_feed(conn, "U_1")
    assert [row["id"] for row in feed] == [new, old]
    assert feed[1]["score"] < 1.5
    conn.close()
