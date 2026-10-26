from backend.api.insights import news_status


def analysis(relevance):
    return {"analysis": {"business_relevance": relevance}}


def test_news_with_a_ready_insight_links_to_it():
    assert news_status({"status": "ready"}, analysis(0.9)) == "insight"


def test_news_rejected_by_the_model_is_hidden():
    assert news_status({"status": "low_relevance"}, analysis(0.9)) == "rejected"
    assert news_status(None, analysis(0.05)) == "rejected"


def test_news_not_analysed_yet_is_new():
    assert news_status(None, None) == "new"
    assert news_status({"status": "needs_review"}, analysis(0.8)) == "new"
