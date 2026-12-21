import json

import pytest

from mcp_server.context_pack import _tokens, budget_metric_context


def _context():
    return {
        "metric": {"id": "fcr_rate", "formula": {"numerator": "SUM(t.resolved)"}},
        "table": {
            "id": "contacts",
            "mandatory_filters": [{"sql": "t.is_test = FALSE"}],
            "known_literals": {"channel": ["chat", "phone"]},
        },
        "sql_template": "SELECT ... WHERE t.is_test = FALSE",
        "incidents": [
            {"id": "incident-open", "status": "open", "workaround": "Exclude outage dates."}
        ],
        "quirks": ["[fcr_rate] Use resolved contacts only. Review the München cohort."],
        "segments": [
            {
                "id": "segment-email",
                "title": "Email",
                "filter": "t.channel = 'email'",
                "padding": "x" * 300,
            },
            {
                "id": "segment-chat",
                "title": "Chat agents",
                "filter": "t.channel = 'chat'",
                "padding": "x" * 300,
            },
            {
                "id": "segment-phone",
                "title": "Phone agents",
                "filter": "t.channel = 'phone'",
                "padding": "x" * 300,
            },
        ],
        "dimensions": [
            {
                "id": "channel",
                "title": "Channel",
                "column": "channel",
                "values": ["chat", "phone", "email"],
            }
        ],
        "sql_patterns": [{"id": "pattern-chat", "title": "Chat breakdown"}],
        "findings": [{"id": "finding-active", "title": "Chat quality changed", "status": "active"}],
        "related": ["contact_volume"],
    }


def test_budgeted_pack_keeps_safety_core_and_defers_whole_nodes():
    context = _context()
    too_small = budget_metric_context(context, max_chars=256, query="chat")
    assert "minimum_chars" in too_small

    limit = too_small["minimum_chars"] + 550
    packed = budget_metric_context(context, max_chars=limit, query="chat")

    assert len(json.dumps(packed, indent=1)) <= limit
    assert packed["metric"] == context["metric"]
    assert packed["table"] == context["table"]
    assert packed["sql_template"] == context["sql_template"]
    assert packed["incidents"] == context["incidents"]
    assert packed["quirks"] == context["quirks"]
    assert packed["segments"][0]["id"] == "segment-chat"
    assert packed["segments"][0] == context["segments"][1]
    assert packed["budget"]["used_chars"] == len(json.dumps(packed, indent=1))

    for section in ("segments", "dimensions", "sql_patterns", "findings", "related"):
        included = {item["id"] if isinstance(item, dict) else item for item in packed[section]}
        deferred = {
            item["id"] if isinstance(item, dict) else item for item in packed["deferred"][section]
        }
        original = {item["id"] if isinstance(item, dict) else item for item in context[section]}
        assert included.isdisjoint(deferred)
        assert included | deferred == original


def test_budget_fails_closed_when_required_context_cannot_fit():
    result = budget_metric_context(_context(), max_chars=256)
    assert result["error"].startswith("required metric context")
    assert result["minimum_chars"] > result["max_chars"]
    assert "sql_template" not in result


def test_budget_rejects_bool_and_non_integer_limits():
    assert "integer" in budget_metric_context(_context(), max_chars=True)["error"]
    assert "integer" in budget_metric_context(_context(), max_chars=512.5)["error"]


def test_budget_returns_error_for_malformed_optional_sections():
    context = _context()
    context["segments"] = "segment-chat"
    assert budget_metric_context(context, max_chars=2400)["error"] == "segments must be a list"

    context = _context()
    context["segments"] = [None]
    assert budget_metric_context(context, max_chars=2400)["error"] == (
        "segments items must be objects or strings"
    )


@pytest.mark.parametrize(
    ("items", "message"),
    [
        ([{"title": "missing id"}], "segments item 1 needs a non-empty string id"),
        ([{"id": "  "}], "segments item 1 needs a non-empty string id"),
        ([{"id": 7}], "segments item 1 needs a non-empty string id"),
        ([{"id": "same"}, {"id": "same"}], "segments contains duplicate id 'same'"),
        (["same", "same"], "segments contains duplicate id 'same'"),
        ([{"id": "same"}, "same"], "segments contains duplicate id 'same'"),
    ],
)
def test_budget_rejects_optional_items_without_unique_retrievable_ids(items, message):
    context = _context()
    context["segments"] = items

    assert budget_metric_context(context, max_chars=2400)["error"] == message


def test_budget_output_is_deterministic():
    context = _context()
    first = budget_metric_context(context, max_chars=2400, query="chat")
    second = budget_metric_context(context, max_chars=2400, query="chat")
    assert first == second


def test_high_relevance_nodes_rank_before_unmatched_nodes_across_sections():
    context = _context()
    packed = budget_metric_context(context, max_chars=2400, query="chat")

    assert packed["dimensions"][0]["id"] == "channel"
    assert packed["sql_patterns"][0]["id"] == "pattern-chat"
    assert packed["findings"][0]["id"] == "finding-active"
    assert "segment-email" in packed["deferred"]["segments"]


def test_stopword_only_query_is_not_reported_as_query_aware():
    packed = budget_metric_context(_context(), max_chars=2400, query="by the")

    assert packed["budget"]["query_aware"] is False


def test_query_tokens_match_human_words_in_graph_identifiers():
    assert _tokens("partner-b_chat plan_tier") == {"partner", "b", "chat", "plan", "tier"}


def test_query_aware_flag_requires_tokens_used_for_relevance():
    assert budget_metric_context(_context(), max_chars=2400)["budget"]["query_aware"] is False
    assert (
        budget_metric_context(_context(), max_chars=2400, query=" the and ")["budget"][
            "query_aware"
        ]
        is False
    )
    assert (
        budget_metric_context(_context(), max_chars=2400, query="chat agents")["budget"][
            "query_aware"
        ]
        is True
    )
