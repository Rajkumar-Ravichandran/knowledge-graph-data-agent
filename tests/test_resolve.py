import datetime as dt

import pytest

from spa.kg.resolve import _dates, _periods, resolve


@pytest.mark.parametrize(
    ("text", "window"),
    [
        ("between 2025-08-17 and 2025-08-04", ("2025-08-04", "2025-08-17")),
        ("in the week of 2025-10-06", ("2025-10-05", "2025-10-11")),
        ("in the week of 2025-10-09", ("2025-10-05", "2025-10-11")),  # Sunday week start
        ("contact volume in 2025-09", ("2025-09-01", "2025-09-30")),
        ("in Sept 2025", ("2025-09-01", "2025-09-30")),
        ("in Sept. 2025", ("2025-09-01", "2025-09-30")),
        ("in 2025-13-01", (None, None)),  # a bad date is not the whole year 2025
        ("in 2025-13", (None, None)),
        ("in Q4 2025", ("2025-10-01", "2025-12-31")),
        ("in Q1 2024", ("2024-01-01", "2024-03-31")),
        ("in Q5 2025", (None, None)),
        ("for February 2024", ("2024-02-01", "2024-02-29")),
        ("in Dec 2025", ("2025-12-01", "2025-12-31")),
        ("during 2025", ("2025-01-01", "2025-12-31")),
        ("no dates here", (None, None)),
    ],
)
def test_date_parsing(text, window):
    assert _dates(text) == window


@pytest.mark.parametrize(
    ("text", "window"),
    [
        ("yesterday", ("2025-12-31", "2025-12-31")),
        ("last month", ("2025-12-01", "2025-12-31")),
        ("previous month", ("2025-12-01", "2025-12-31")),
        ("last quarter", ("2025-10-01", "2025-12-31")),
        ("previous quarter", ("2025-10-01", "2025-12-31")),
        ("week to date", ("2025-12-28", "2026-01-01")),
        ("week-to-date", ("2025-12-28", "2026-01-01")),
        ("last week", ("2025-12-21", "2025-12-27")),
        ("previous week", ("2025-12-21", "2025-12-27")),
        ("last 7 days", ("2025-12-26", "2026-01-01")),
        ("trailing 28 days", ("2025-12-05", "2026-01-01")),
        ("past 30 days", ("2025-12-03", "2026-01-01")),
        ("previous 1 day", ("2025-12-31", "2025-12-31")),
        ("last 2 weeks", ("2025-12-19", "2026-01-01")),
        ("rolling 2 weeks", ("2025-12-19", "2026-01-01")),
        ("past 2 weeks", ("2025-12-19", "2026-01-01")),
        ("previous 2 weeks", ("2025-12-18", "2025-12-31")),
        ("previous 1 month", ("2025-12-01", "2025-12-31")),
        ("previous 3 months", ("2025-10-01", "2025-12-31")),
        ("last 2 months", ("2025-11-02", "2026-01-01")),
        ("past 1 month", ("2025-12-02", "2026-01-01")),
        ("trailing 3 months", ("2025-10-02", "2026-01-01")),
        ("rolling 2 months", ("2025-11-02", "2026-01-01")),
        ("month to date", ("2026-01-01", "2026-01-01")),
        ("quarter-to-date", ("2026-01-01", "2026-01-01")),
        ("year to date", ("2026-01-01", "2026-01-01")),
    ],
)
def test_relative_periods_resolve_against_reference_date(text, window):
    assert _dates(text, as_of=dt.date(2026, 1, 1)) == window


def test_implicit_relative_period_uses_utc_reference_date(monkeypatch):
    from spa.kg import resolve as resolver

    monkeypatch.setattr(resolver, "_utc_today", lambda: dt.date(2026, 1, 1))

    assert resolver._dates("last 7 days") == ("2025-12-26", "2026-01-01")


def test_definition_question_is_tier_1(graph):
    r = resolve("What is AHT?", graph)
    assert r.tier == 1 and r.metrics == ["aht_minutes"] and not r.needs_clarification


def test_unknown_definition_question_needs_clarification(graph):
    r = resolve("What is Zorbax?", graph)
    assert r.tier == 1
    assert r.metrics == []
    assert r.needs_clarification == [
        "Which metric or term do you mean? The knowledge graph has no matching definition."
    ]


def test_longest_alias_wins_and_is_not_rematched(graph):
    r = resolve("first contact resolution for enterprise customers in Q3 2025", graph)
    assert r.metrics == ["fcr_rate"] and r.segments == ["enterprise"]
    assert "plan_tier" not in r.filters  # "enterprise" was claimed by the segment


def test_dimension_value_becomes_a_filter_not_a_breakdown(graph):
    r = resolve("FCR on chat in the EMEA region during Q3 2025", graph)
    assert r.filters == {"channel": "chat", "region": "EMEA"} and r.dimensions == []
    assert set(r.tables) == {"contacts", "customers"}


def test_lexicon_maps_jargon_and_flags_unavailable_metrics(graph):
    r = resolve("How much deflection did BPO agents drive in 2025?", graph)
    assert r.segments == ["outsourced"] and r.unavailable and r.metrics == []
    assert not r.needs_clarification


def test_tiers(graph):
    assert resolve("Why did FCR drop in August 2025?", graph).tier == 3
    assert resolve("Is the FCR change in August 2025 significant?", graph).tier == 4
    assert resolve("Forecast contact volume for December 2025", graph).tier == 4
    assert resolve("CSAT in October 2025", graph).tier == 2


def test_artifact_carries_definitions_joins_filters_and_caveats(graph):
    r = resolve("CSAT for enterprise customers in Q4 2025", graph)
    md = r.to_markdown()
    assert "s.contact_id = c.contact_id" in md
    assert "cu.plan_tier = 'enterprise'" in md
    assert "c.is_test = FALSE" in md  # the joined table's mandatory filter
    assert "survey-gap-2025-12" in md  # data incident overlapping the window
    assert "s.csat_score >= 4" in md


def test_incident_outside_the_window_is_not_attached(graph):
    r = resolve("CSAT in March 2025", graph)
    assert not any("survey-gap" in c for c in r.caveats)


def test_prior_findings_are_attached(graph):
    r = resolve("AHT by channel in 2025", graph)
    assert any("aht-mix-shift-2025" in f for f in r.prior_findings)


def test_missing_metric_or_period_asks_for_clarification(graph):
    assert resolve("How are we doing?", graph).needs_clarification
    r = resolve("What was FCR by vendor?", graph)
    assert any("period" in q for q in r.needs_clarification)


def test_generic_words_do_not_claim_a_metric_and_order_follows_the_question(graph):
    r = resolve("What was FCR for the billing team in March 2025?", graph)
    assert r.metrics == ["fcr_rate"] and r.filters == {"team": "billing"}
    r = resolve("Transfer rate on phone contacts in May 2025", graph)
    assert r.metrics == ["transfer_rate"] and r.filters == {"channel": "phone"}
    r = resolve("What was CSAT and FCR in May 2025?", graph)
    assert r.metrics == ["csat_rate", "fcr_rate"] and r.needs_clarification


def test_value_shared_by_two_dimensions_needs_a_context_word(graph):
    r = resolve("What was FCR for billing contacts in March 2025?", graph)
    assert r.filters == {} and any("team or topic" in q for q in r.needs_clarification)
    assert resolve("FCR for billing topic contacts in March 2025", graph).filters == {
        "topic": "billing"
    }


def test_what_is_with_a_filter_asks_for_a_value_not_a_definition(graph):
    r = resolve("What is the transfer rate for partner_b?", graph)
    assert r.tier == 2 and any("period" in q for q in r.needs_clarification)


def test_ranges_comparisons_and_invalid_dates(graph):
    r = resolve("FCR from March 2025 to May 2025", graph)
    assert (r.start, r.end) == ("2025-03-01", "2025-05-31")
    r = resolve("FCR 2025-08-04 to 2025-08-17 vs 2025-07-21 to 2025-08-03", graph)
    assert (r.start, r.end, r.compare_start, r.compare_end) == (
        "2025-08-04",
        "2025-08-17",
        "2025-07-21",
        "2025-08-03",
    )
    assert r.tier == 3 and "Compared with" in r.to_markdown()
    r = resolve("FCR on 2025-02-30", graph)
    assert any("not a valid date" in q for q in r.needs_clarification)


def test_between_quarters_with_one_shared_year_resolves_as_comparison(graph):
    r = resolve(
        "Average handle time fell between Q1 and Q4 2025. Did agents get faster?",
        graph,
    )

    assert (r.start, r.end, r.compare_start, r.compare_end) == (
        "2025-01-01",
        "2025-03-31",
        "2025-10-01",
        "2025-12-31",
    )
    assert r.metrics == ["aht_minutes"] and r.tier == 3
    assert not r.needs_clarification


def test_between_quarters_keeps_explicit_years_and_rejects_same_window(graph):
    r = resolve("AHT fell between Q4 2025 and Q1 2026", graph)
    assert (r.start, r.end, r.compare_start, r.compare_end) == (
        "2025-10-01",
        "2025-12-31",
        "2026-01-01",
        "2026-03-31",
    )

    same = resolve("AHT between Q1 2025 and Q1 2025", graph)
    assert (same.start, same.end, same.compare_start, same.compare_end) == (
        None,
        None,
        None,
        None,
    )
    assert same.needs_clarification == [
        "Both comparison periods resolve to the same date range; specify distinct periods."
    ]

    ambiguous = resolve("AHT between Q1 and Q4 2025 versus 2024", graph)
    assert (ambiguous.start, ambiguous.end, ambiguous.compare_start, ambiguous.compare_end) == (
        None,
        None,
        None,
        None,
    )
    assert ambiguous.needs_clarification == [
        "More than one comparison is present; specify exactly two periods."
    ]


def test_relative_periods_resolve_and_compare_with_injected_reference_date(graph):
    as_of = dt.date(2026, 1, 1)
    r = resolve("FCR week to date vs last month", graph, as_of=as_of)

    assert (r.start, r.end, r.compare_start, r.compare_end) == (
        "2025-12-28",
        "2026-01-01",
        "2025-12-01",
        "2025-12-31",
    )
    assert r.tier == 3
    assert not any("Which period?" in item for item in r.needs_clarification)


def test_relative_periods_handle_calendar_boundaries_and_comparisons():
    as_of = dt.date(2026, 1, 4)  # Sunday, first day of the reporting week
    assert _dates("last week", as_of) == ("2025-12-28", "2026-01-03")
    assert _dates("month to date", as_of) == ("2026-01-01", "2026-01-04")
    assert _dates("quarter to date", as_of) == ("2026-01-01", "2026-01-04")
    assert _dates("year to date", as_of) == ("2026-01-01", "2026-01-04")
    assert _dates("last quarter", as_of) == ("2025-10-01", "2025-12-31")
    assert _dates("previous quarter", dt.date(2026, 5, 15)) == (
        "2026-01-01",
        "2026-03-31",
    )
    assert _dates("month to date vs last month", as_of) == (
        "2026-01-01",
        "2026-01-04",
    )
    assert _dates("last 7 days", as_of) == ("2025-12-29", "2026-01-04")
    assert _dates("previous 12 months", dt.date(2025, 1, 15)) == (
        "2024-01-01",
        "2024-12-31",
    )
    assert _dates("previous 1 month", dt.date(2024, 3, 15)) == (
        "2024-02-01",
        "2024-02-29",
    )
    assert _dates("rolling 1 month", dt.date(2024, 3, 31)) == (
        "2024-03-01",
        "2024-03-31",
    )


def test_rolling_month_comparison_uses_adjacent_non_overlapping_windows(graph):
    r = resolve(
        "FCR for the last 2 months vs previous 2 months",
        graph,
        as_of=dt.date(2026, 1, 4),
    )

    assert (r.start, r.end, r.compare_start, r.compare_end) == (
        "2025-11-05",
        "2026-01-04",
        "2025-09-05",
        "2025-11-04",
    )
    assert not any("Which period?" in item for item in r.needs_clarification)


@pytest.mark.parametrize("text", ["previous 0 months", "previous 13 months"])
def test_previous_calendar_month_window_rejects_out_of_range_counts(text):
    _, _, problems = _periods(text, as_of=dt.date(2026, 1, 4))

    assert problems == ["Previous calendar month windows must be between 1 and 12 months."]


@pytest.mark.parametrize("text", ["last 0 months", "rolling 13 months"])
def test_rolling_calendar_month_window_rejects_out_of_range_counts(text):
    _, _, problems = _periods(text, as_of=dt.date(2026, 1, 4))

    assert problems == ["Rolling calendar month windows must be between 1 and 12 months."]


def test_last_quarter_compares_with_quarter_to_date(graph):
    r = resolve("FCR last quarter vs quarter to date", graph, as_of=dt.date(2026, 5, 15))

    assert (r.start, r.end, r.compare_start, r.compare_end) == (
        "2026-01-01",
        "2026-03-31",
        "2026-04-01",
        "2026-05-15",
    )


def test_rolling_windows_compare_as_independent_periods(graph):
    r = resolve("FCR for the last 7 days vs previous 7 days", graph, as_of=dt.date(2026, 1, 4))

    assert (r.start, r.end, r.compare_start, r.compare_end) == (
        "2025-12-29",
        "2026-01-04",
        "2025-12-22",
        "2025-12-28",
    )
    assert not any("Which period?" in item for item in r.needs_clarification)


@pytest.mark.parametrize(
    "question",
    [
        "FCR for previous 2 weeks vs previous 2 weeks",
        "FCR for last 7 days vs rolling 1 week",
        "FCR on 2025-08-04 vs 2025-08-04",
    ],
)
def test_identical_comparison_windows_require_clarification(graph, question):
    r = resolve(question, graph, as_of=dt.date(2026, 1, 4))

    assert (r.start, r.end, r.compare_start, r.compare_end) == (None, None, None, None)
    assert r.needs_clarification == [
        "Both comparison periods resolve to the same date range; specify distinct periods."
    ]


def test_rolling_week_windows_compare_as_independent_periods(graph):
    r = resolve("FCR for the last 2 weeks vs previous 2 weeks", graph, as_of=dt.date(2026, 1, 4))

    assert (r.start, r.end, r.compare_start, r.compare_end) == (
        "2025-12-22",
        "2026-01-04",
        "2025-12-08",
        "2025-12-21",
    )
    assert not any("Which period?" in item for item in r.needs_clarification)


def test_previous_calendar_months_compare_with_window_before_other_period(graph):
    r = resolve("FCR for previous 2 months vs Q1 2025", graph, as_of=dt.date(2026, 1, 4))

    assert (r.start, r.end, r.compare_start, r.compare_end) == (
        "2024-11-01",
        "2024-12-31",
        "2025-01-01",
        "2025-03-31",
    )
    assert r.tier == 3
    assert not any("Which period?" in item for item in r.needs_clarification)


def test_trailing_and_rolling_windows_compare_against_previous_window(graph):
    r = resolve(
        "FCR for the trailing 14 days vs previous 14 days", graph, as_of=dt.date(2026, 1, 4)
    )

    assert (r.start, r.end, r.compare_start, r.compare_end) == (
        "2025-12-22",
        "2026-01-04",
        "2025-12-08",
        "2025-12-21",
    )
    assert not any("Which period?" in item for item in r.needs_clarification)


@pytest.mark.parametrize(
    "text",
    [
        "last 0 days",
        "past 367 days",
        "previous 0 weeks",
        "last 53 weeks",
        "rolling 53 weeks",
    ],
)
def test_rolling_window_size_outside_supported_bounds_is_explicit(text):
    _, _, problems = _periods(text, as_of=dt.date(2026, 1, 4))

    assert problems == ["Rolling date windows must be between 1 and 366 days."]


@pytest.mark.parametrize(
    "question",
    ["FCR 2025 vs 2024", "FCR in 2025 vs 2024", "FCR 2025 vs in 2024"],
)
def test_bare_years_fill_year_over_year_comparison_windows(graph, question):
    r = resolve(question, graph)

    assert (r.start, r.end, r.compare_start, r.compare_end) == (
        "2025-01-01",
        "2025-12-31",
        "2024-01-01",
        "2024-12-31",
    )
    assert r.tier == 3
    assert "Compared with" in r.to_markdown()


def test_tier4_lists_causal_methodology_nodes(graph):
    r = resolve("Is the August 2025 FCR change statistically significant?", graph)
    assert r.tier == 4
    assert r.methodology_refs == [
        "causal-dag",
        "causal-analysis-workflow",
        "causal-method-selector",
        "significance-policy",
    ]
    md = r.to_markdown()
    assert "Methodology (Tier 4)" in md and "causal-dag" in md


def test_comparison_split_on_vs_with_single_dates_and_weeks(graph):
    r = resolve("contact volume on 2025-08-04 vs 2025-08-11", graph)
    assert (r.start, r.end, r.compare_start, r.compare_end) == (
        "2025-08-04",
        "2025-08-04",
        "2025-08-11",
        "2025-08-11",
    )
    r = resolve("FCR week of 2025-08-04 vs week of 2025-07-28", graph)
    assert (r.start, r.end, r.compare_start, r.compare_end) == (
        "2025-08-03",
        "2025-08-09",
        "2025-07-27",
        "2025-08-02",
    )


def test_two_values_of_one_dimension_become_a_breakdown(graph):
    r = resolve("FCR for chat vs phone in August 2025", graph)
    assert r.filters == {}  # was {'channel': 'chat'}: 'phone' silently overwrote/was dropped
    assert r.dimensions == ["channel"] and r.breakdown_values == {"channel": ["chat", "phone"]}
    assert r.tier == 3 and (r.start, r.end) == ("2025-08-01", "2025-08-31")
    assert any("chat and phone" in c for c in r.caveats)
    one = resolve("FCR for chat in August 2025", graph)
    assert one.filters == {"channel": "chat"} and not one.breakdown_values


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("FCR in 2025-13-01", "not a valid date"),
        ("FCR in 2025-13", "not a valid month"),
        ("FCR in Q5 2025", "not a valid quarter"),
    ],
)
def test_invalid_period_asks_instead_of_using_the_year(graph, question, expected):
    r = resolve(question, graph)
    assert r.start is None
    assert any(expected in c for c in r.needs_clarification)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("FCR in 2025-13-01 vs 2024", "not a valid date"),
        ("FCR in 2025-13 vs 2024", "not a valid month"),
        ("FCR in Q5 2025 vs 2024", "not a valid quarter"),
    ],
)
def test_invalid_comparison_period_is_not_reinterpreted_as_a_year(graph, question, expected):
    r = resolve(question, graph)

    assert (r.start, r.end, r.compare_start, r.compare_end) == (None, None, None, None)
    assert any(expected in item for item in r.needs_clarification)


@pytest.mark.parametrize(
    ("question", "tier"),
    [
        ("What caused the FCR drop in August 2025?", 4),
        ("Did the staffing change cause the FCR drop in August 2025?", 4),
        ("What is the causal effect of the staffing change on FCR in 2025?", 4),
        ("What is the root cause of the FCR drop in August 2025?", 3),
        ("FCR root-cause for August 2025", 3),
        ("What drove AHT in Sept 2025?", 3),
        ("Which channel drives the FCR drop in August 2025?", 3),
        ("What is driving AHT in Q3 2025?", 3),
        ("How much deflection did BPO agents drive in 2025?", 2),
        ("FCR in August 2025", 2),
    ],
)
def test_tier_keywords(graph, question, tier):
    assert resolve(question, graph).tier == tier
