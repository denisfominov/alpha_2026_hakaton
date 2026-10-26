from backend.llm import prompts

VALUES = dict.fromkeys(["news_id", "title", "text", "event", "matched", "context", "issues", "draft"], "x")


def test_insight_prompts_show_the_news_date_and_the_date_rules():
    for name in ("insight_write", "insight_fix"):
        text = prompts.get(name).render(**VALUES, published_at="2026-10-26T09:00:00+00:00")
        assert "Дата: 2026-10-26T09:00:00+00:00" in text
        assert "published_at" in text


def test_replan_prompt_lists_the_issues():
    text = prompts.get("agent_replan").render(max_calls=3, uid="U_1", issues="- why_it_matters[0]: no_sources",
                                              tools="- tool", event="{}", matched="[]", context="{}")
    assert "no_sources" in text and "U_1" in text
