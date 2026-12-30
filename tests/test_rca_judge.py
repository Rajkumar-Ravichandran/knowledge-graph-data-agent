import json

import pandas as pd
import pytest

from spa.judge import judge_report
from spa.rca import run_rca, volume_contributions

FCR_DROP = ("fcr_rate", ("2025-07-21", "2025-08-03"), ("2025-08-04", "2025-08-17"))


@pytest.fixture(scope="module")
def fcr_rca(graph):
    return run_rca(graph, *FCR_DROP)


def test_rca_localises_the_vendor_channel_cell(fcr_rca):
    assert fcr_rca.direction == "down" and fcr_rca.test.significant
    assert fcr_rca.cell is not None
    assert (fcr_rca.cell.dimension, fcr_rca.cell.slice) == ("vendorxchannel", "partner_b|chat")
    assert fcr_rca.drivers[0].dimension in {"vendor", "channel"}
    report = fcr_rca.to_markdown()
    assert "vendorxchannel = partner_b|chat (vendor × channel: partner_b × chat)" in report
    assert "Shares can overlap; do not add them." in report
    assert all(q.count("c.is_test = FALSE") for q in fcr_rca.queries)


def test_rca_finds_volume_spike_topic(graph):
    r = run_rca(graph, "contact_volume", ("2025-09-29", "2025-10-05"), ("2025-10-06", "2025-10-12"))
    assert r.direction == "up" and (r.drivers[0].dimension, r.drivers[0].slice) == (
        "topic",
        "login",
    )


def test_rca_reports_mix_effect_for_aht(graph):
    r = run_rca(
        graph,
        "aht_minutes",
        ("2025-01-01", "2025-06-30"),
        ("2025-07-01", "2025-12-31"),
        dims=["channel", "topic"],
    )
    top = r.drivers[0]
    assert top.mechanism == "mix" and top.dimension == "channel" and top.explained > 0.6
    assert "mix effect across channel" in r.to_markdown()


def test_rca_stops_at_noise_and_flags_incidents(graph):
    noise = run_rca(graph, "fcr_rate", ("2025-03-03", "2025-03-09"), ("2025-03-10", "2025-03-16"))
    assert noise.direction == "flat" and not noise.drivers
    gap = run_rca(graph, "csat_rate", ("2025-11-17", "2025-11-30"), ("2025-12-01", "2025-12-14"))
    assert any("survey-gap-2025-12" in c for c in gap.caveats)


def test_rca_with_injected_runner_records_queries(graph):
    seen = []

    def runner(sql):
        seen.append(sql)
        return pd.DataFrame(
            {
                "period": ["2025-01-01"],
                "fcr_rate": [0.5],
                "volume": [10],
                "numerator": [5],
                "denominator": [10],
            }
        )

    r = run_rca(
        graph, "fcr_rate", ("2025-01-01", "2025-01-01"), ("2025-01-02", "2025-01-02"), runner=runner
    )
    assert r.queries == seen and len(seen) == 2 and r.direction == "flat"
    assert any("minimum" in c for c in r.caveats)


def test_volume_contributions_normalise_by_days():
    b = pd.DataFrame({"slice": ["a", "b"], "volume": [70, 70]})
    c = pd.DataFrame({"slice": ["a", "b"], "volume": [14, 28]})
    out = volume_contributions(b, c, 7, 1).set_index("slice")
    assert out.loc["a", "total"] == pytest.approx(4.0) and out.loc["b", "total"] == pytest.approx(
        18.0
    )


def test_judge_passes_real_report_and_fails_fabricated_number(graph, fcr_rca):
    md, ev = fcr_rca.to_markdown(), fcr_rca.evidence_numbers()
    assert judge_report(md, graph, ev).passed
    bad = md.replace(fcr_rca.fmt(fcr_rca.cur_value), "61.2%", 1)
    v = judge_report(bad, graph, ev)
    assert not v.passed and any("grounded" in n and not ok for n, ok, _ in v.checks)


def test_judge_structure_and_signal_checks(graph):
    good_signal = "SIGNAL | metric=fcr_rate | segment=all | direction=down | value=0.662"
    body = "## Answer\n\nx\n\n## Evidence\n\ny\n\n## Method\n\nz\n\n## Caveats\n\n- none\n\n## SIGNALS\n\n"
    assert judge_report(body + good_signal, graph).passed
    out_of_range = good_signal.replace("0.662", "66.2")
    assert not judge_report(body + out_of_range, graph).passed
    unknown = good_signal.replace("fcr_rate", "revenue")
    assert not judge_report(body + unknown, graph).passed
    bad_segment = good_signal.replace("segment=all", "segment=vip")
    assert not judge_report(body + bad_segment, graph).passed
    assert not judge_report(body + "SIGNAL | nonsense", graph).passed
    missing = body.replace("## Method\n\nz\n\n", "") + good_signal
    assert not judge_report(missing, graph).passed
    swapped = (
        body.replace("## Answer", "## TMP")
        .replace("## Evidence", "## Answer")
        .replace("## TMP", "## Evidence")
        + good_signal
    )
    assert not judge_report(swapped, graph).passed


def test_judge_locks_business_review_sections_and_checks_notes(graph):
    sections = {
        "Answer": "Overall, FCR is below target.",
        "Evidence": "FCR actual: 0.75; prior: 0.80.",
        "Method": "Compared the completed week with its prior week.",
        "Caveats": "No material data incidents were found.",
        "SIGNALS": "SIGNAL | metric=fcr_rate | segment=all | direction=down | value=0.750",
    }
    report = "\n\n".join(f"## {name}\n\n{body}" for name, body in sections.items())
    report = report.replace("## SIGNALS", "## Notes\n\nThe actual was 0.75.\n\n## SIGNALS")
    verdict = judge_report(report, graph, [0.75, 0.8], locked_sections=sections)
    assert verdict.passed and verdict.unverified_notes

    changed = report.replace("actual: 0.75", "actual: 0.70")
    verdict = judge_report(changed, graph, [0.75, 0.8], locked_sections=sections)
    assert not verdict.passed
    assert any(
        name == "Evidence unchanged from the analysis" and not ok for name, ok, _ in verdict.checks
    )

    ungrounded_note = report.replace("actual was 0.75", "actual was 0.99")
    verdict = judge_report(ungrounded_note, graph, [0.75, 0.8], locked_sections=sections)
    assert not verdict.passed
    assert any(
        name == "Notes numbers grounded in evidence" and not ok for name, ok, _ in verdict.checks
    )


def test_evidence_file_round_trip(tmp_path, fcr_rca):
    path = tmp_path / "e.json"
    path.write_text(json.dumps({"numbers": fcr_rca.evidence_numbers()}))
    assert all(isinstance(x, float) for x in json.loads(path.read_text())["numbers"])


def _attacked(md: str, base: str, cur: str) -> dict[str, str]:
    return {
        "sign flip": md.replace("change -", "change +", 1),
        "swapped values": md.replace(f"from {base} to {cur}", f"from {cur} to {base}", 1),
        "direction word": md.replace("went down", "went up", 1),
        "fabricated percent": md.replace("## Method", "Also, 12.0% of chats stalled.\n\n## Method"),
        "fabricated points": md.replace("## Method", "Tier 2 lost 3.9 pts.\n\n## Method"),
        "fake heading": md.replace("## Answer", "### Answer", 1),
        "bad signal value": md.replace("value=0.6682", "value=1.2.3"),
        # round 2
        "to-from reversal": md.replace(
            f"went down from {base} to {cur}",
            f"rose to {base} from {cur}, while transfers were lower",
            1,
        ),
        "flat laundering": md.replace("direction=down", "direction=flat"),
        "extra fabricated signal": md.rstrip() + "\nSIGNAL | metric=aht_minutes | segment=all | "
        "direction=down | value=9.9\n",
        "leading-dot number": md.replace("## Method", "Share fell by .97 points.\n\n## Method"),
    }


def test_judge_rejects_the_review_attacks(graph, fcr_rca):
    md, ev, facts = fcr_rca.to_markdown(), fcr_rca.evidence_numbers(), fcr_rca.facts()
    assert judge_report(md, graph, ev, facts).passed
    base, cur = fcr_rca.fmt(fcr_rca.base_value), fcr_rca.fmt(fcr_rca.cur_value)
    for name, text in _attacked(md, base, cur).items():
        assert text != md, name
        assert not judge_report(text, graph, ev, facts).passed, name


def _with_notes(md: str, notes: str) -> str:
    return md.replace("## SIGNALS", f"## Notes\n\n{notes}\n\n## SIGNALS", 1)


def test_judge_accepts_legitimate_variations(graph, fcr_rca):
    """For `spa rca --out` reports the computed sections are locked; narrative lives in
    `## Notes`, which is grounded and contradiction-checked and flagged for L2 review."""
    md, ev = fcr_rca.to_markdown(), fcr_rca.evidence_numbers()
    facts = {**fcr_rca.facts(), "canonical": fcr_rca.canonical()}
    vol0, vol1 = f"{fcr_rca.base_volume:,}", f"{fcr_rca.cur_volume:,}"
    variants = {
        "other quantity from-to": f"Contact volume fell from {vol0} to {vol1}.",
        "percentage points": f"That is {abs(fcr_rca.change) * 100:.1f} percentage points.",
        "plain narrative": "The partner briefed its team on the new chat macros.",
    }
    for name, notes in variants.items():
        v = judge_report(_with_notes(md, notes), graph, ev, facts)
        assert v.passed and v.unverified_notes, (name, v.render())
        assert "needs L2 review" in v.render()
    assert judge_report(md, graph, ev, facts).passed  # no Notes: nothing unverified


def test_judge_round8_locked_sections_and_notes(graph, fcr_rca):
    md, ev = fcr_rca.to_markdown(), fcr_rca.evidence_numbers()
    facts = {**fcr_rca.facts(), "canonical": fcr_rca.canonical()}
    base, cur = fcr_rca.fmt(fcr_rca.base_value), fcr_rca.fmt(fcr_rca.cur_value)
    line = md.split("\n")[2]
    attacks = {
        "sentence appended to Answer": md.replace(line, line + " Overall fcr_rate moved up.", 1),
        "values restated in Answer": md.replace(
            line, line + f" fcr_rate was {cur} in the baseline and {base} now.", 1
        ),
        "title line": "# fcr_rate went up\n\n" + md,
        "Method edited": md.replace("## Caveats", "The p-value was 0.81.\n\n## Caveats", 1),
        "Notes contradict direction": _with_notes(md, "fcr_rate moved up this fortnight."),
        "Notes bold fake driver": _with_notes(md, "The real driver is vendor = **partner_a**."),
        "Notes zero-width fake driver": _with_notes(md, "vendor\u200b = partner_a"),
        "Notes full-width equals": _with_notes(md, "vendor ＝ partner_a"),
        "Notes call it noise": _with_notes(md, "The change is not statistically significant."),
        "Notes fabricated number": _with_notes(md, "Chat FCR hit 12.3% at one point."),
        "soft hyphen in Answer": md.replace("went down", "went\u00addown", 1),
    }
    for name, text in attacks.items():
        assert text != md, name
        assert not judge_report(text, graph, ev, facts).passed, name


def test_random_numbers_are_rarely_grounded(graph, fcr_rca):
    md, ev = fcr_rca.to_markdown(), fcr_rca.evidence_numbers()

    def rate(values: list[str]) -> float:
        hits = sum(
            judge_report(
                md.replace("## Method", f"Another figure: {x}%.\n\n## Method"), graph, ev
            ).passed
            for x in values
        )
        return hits / len(values)

    # Before sign-aware matching without pairwise differences: 86% and 62%.
    assert rate([f"{x / 10:.1f}" for x in range(1001)]) <= 0.05
    assert rate([str(x) for x in range(101)]) <= 0.25  # integer precision is inherently loose


def test_judge_without_evidence_says_so(graph, fcr_rca):
    v = judge_report(fcr_rca.to_markdown(), graph)
    assert v.passed and not v.grounding_checked and "NOT checked" in v.render()


def _frames(period_rows, dim_rows):
    """A runner serving one daily frame (no `by`) or one sliced frame (with `by`)."""

    def runner(sql):
        current = ">= DATE '2025-01-02'" in sql
        if "AS channel" in sql:
            rows = dim_rows["current" if current else "baseline"]
            return pd.DataFrame(
                rows, columns=["channel", "fcr_rate", "volume", "numerator", "denominator"]
            )
        rows = period_rows["current" if current else "baseline"]
        return pd.DataFrame(
            rows, columns=["period", "fcr_rate", "volume", "numerator", "denominator"]
        )

    return runner


def test_rca_picks_the_slice_moving_with_the_change_not_the_offset(graph):
    daily = {
        "baseline": [["2025-01-01", 0.5, 3000, 1500, 3000]],
        "current": [["2025-01-02", 0.6, 3000, 1800, 3000]],
    }
    sliced = {  # phone and chat improve a lot, email gets a bit worse
        "baseline": [
            ["phone", 0.5, 1000, 500, 1000],
            ["chat", 0.5, 1000, 500, 1000],
            ["email", 0.5, 1000, 500, 1000],
        ],
        "current": [
            ["phone", 0.7, 1000, 700, 1000],
            ["chat", 0.7, 1000, 700, 1000],
            ["email", 0.4, 1000, 400, 1000],
        ],
    }
    r = run_rca(
        graph,
        "fcr_rate",
        ("2025-01-01", "2025-01-01"),
        ("2025-01-02", "2025-01-02"),
        dims=["channel"],
        runner=_frames(daily, sliced),
    )
    top = r.drivers[0]
    assert top.slice in {"phone", "chat"} and top.score > 0 and top.explained > 0


def test_count_metric_averages_over_calendar_days(graph):
    r = run_rca(
        graph,
        "contact_volume",
        ("2025-09-29", "2025-10-05"),
        ("2025-10-06", "2025-10-12"),
        segment="enterprise",
        filters={"topic": "cancel", "channel": "email"},
    )
    assert r.base_value == pytest.approx(r.base_volume / 7)
    assert r.cur_value == pytest.approx(r.cur_volume / 7)


def test_empty_window_is_reported_not_compared(graph):
    r = run_rca(graph, "fcr_rate", ("2025-03-01", "2025-03-31"), ("2026-03-01", "2026-03-31"))
    assert r.empty_windows == ["current"] and not r.drivers
    md = r.to_markdown()
    assert md.startswith("## Answer\n\nfcr_rate has no data") and "direction=flat | value=nan" in md
    assert not judge_report(md, graph).passed  # without the facts a nan SIGNAL is not shippable
    v = judge_report(md, graph, r.evidence_numbers(), r.facts())
    assert v.passed, v.render()


def test_judge_round3_attacks(graph, fcr_rca):
    md, ev, facts = fcr_rca.to_markdown(), fcr_rca.evidence_numbers(), fcr_rca.facts()
    base, cur = fcr_rca.fmt(fcr_rca.base_value), fcr_rca.fmt(fcr_rca.cur_value)
    first_line = md.split("\n")[2]
    attacks = {
        "signal moved to another segment": md.replace("went down", "went up", 1).replace(
            "segment=all | direction=down", "segment=enterprise | direction=up"
        ),
        "metric named by title, flipped": md.replace(
            first_line, f"Summary below. First-contact resolution went up from {cur} to {base}."
        ),
        "second contradicting from-to": md.replace(
            "## Evidence", f"Net, fcr_rate rose from {cur} to {base}.\n\n## Evidence", 1
        ),
        "coarse signal value": md.replace("value=0.6682", "value=1"),
        "repeated heading": md + "\n## Answer\n\nfcr_rate went up.\n",
    }
    for name, text in attacks.items():
        assert text != md, name
        assert not judge_report(text, graph, ev, facts).passed, name


def test_judge_passes_every_planted_anomaly_report(graph):
    cases = [
        ("fcr_rate", ("2025-07-21", "2025-08-03"), ("2025-08-04", "2025-08-17"), {}),
        ("contact_volume", ("2025-09-29", "2025-10-05"), ("2025-10-06", "2025-10-12"), {}),
        ("aht_minutes", ("2025-01-01", "2025-06-30"), ("2025-07-01", "2025-12-31"), {}),
        ("csat_rate", ("2025-11-17", "2025-11-30"), ("2025-12-01", "2025-12-14"), {}),
        (
            "fcr_rate",
            ("2025-07-21", "2025-08-03"),
            ("2025-08-04", "2025-08-17"),
            {"segment": "enterprise"},
        ),
        (
            "fcr_rate",
            ("2025-07-21", "2025-08-03"),
            ("2025-08-04", "2025-08-17"),
            {"filters": {"vendor": "partner_b"}},
        ),
    ]
    for metric, b, c, kw in cases:
        r = run_rca(graph, metric, b, c, **kw)
        v = judge_report(r.to_markdown(), graph, r.evidence_numbers(), r.facts())
        assert v.passed, (metric, kw, v.render())


def test_judge_round4_attacks(graph):
    r = run_rca(graph, "fcr_rate", ("2025-07-07", "2025-07-20"), ("2025-08-04", "2025-08-17"))
    md, ev, facts = r.to_markdown(), r.evidence_numbers(), r.facts()
    base, cur = r.fmt(r.base_value), r.fmt(r.cur_value)
    answer_line = md.split("\n")[2]
    attacks = {
        "unlisted verb": md.replace("went down", "climbed", 1),
        "improvement wording": md.replace(
            answer_line, f"fcr_rate was {base} in the baseline and {cur} now, an improvement."
        ),
        "negation cancels": md.replace(
            answer_line, f"fcr_rate rose to {cur} (it never fell), concentrated in chat."
        ),
        "fabricated p-value": md.replace("p = 0.0000", "p = 0.9000").replace(
            answer_line, answer_line + " This is within normal variation."
        ),
        "fabricated driver": md.replace(f"= {(r.cell or r.drivers[0]).slice}", "= phone|partner_a"),
    }
    for name, text in attacks.items():
        assert text != md, name
        assert not judge_report(text, graph, ev, facts).passed, name


def test_judge_clause_scoping_avoids_false_fails(graph, fcr_rca):
    md, ev, facts = fcr_rca.to_markdown(), fcr_rca.evidence_numbers(), fcr_rca.facts()
    line = md.split("\n")[2]
    text = md.replace(line, line + " Transfers rose, while handle time was flat.", 1)
    assert judge_report(text, graph, ev, facts).passed


def test_judge_round5_attacks(graph):
    r = run_rca(graph, "fcr_rate", ("2025-07-01", "2025-07-31"), ("2025-08-01", "2025-08-31"))
    assert r.test.significant
    md, ev, facts = r.to_markdown(), r.evidence_numbers(), r.facts()
    line = md.split("\n")[2]
    p_text = f"p = {r.test.p_value:.4f}"
    assert p_text in md
    attacks = {
        "negated expected word": md.replace(
            line, "fcr_rate did not decline; it ticked up by 1.8 pts this month."
        ),
        "negation plus unlisted verb": md.replace(
            line, "fcr_rate did not decline at all this month and stayed put."
        ),
        "p greater than": md.replace(p_text, "p > 0.05"),
        "p approx": md.replace(p_text, "p ≈ 0.69"),
        "p is": md.replace(p_text, "p-value is 0.69, so the move may be chance"),
        "unreadable p": md.replace(p_text, "p = n/a"),
        "fabricated headline": "# FCR rose to 80.0%\n\n" + md,
    }
    for name, text in attacks.items():
        assert text != md, name
        assert not judge_report(text, graph, ev, facts).passed, name


def test_judge_negation_stops_at_clause_boundary(graph):
    """'did not fall; it rose' asserts a rise; the negation must not reach across the ';'."""
    r = run_rca(graph, "fcr_rate", ("2025-07-01", "2025-07-31"), ("2025-08-01", "2025-08-31"))
    assert r.direction == "down"
    md, ev, facts = r.to_markdown(), r.evidence_numbers(), r.facts()
    line = md.split("\n")[2]
    for extra in (
        " FCR did not fall; it rose.",
        " FCR did not fall, it rose.",
        " FCR did not fall but rose.",
        " FCR did not fall. It rose.",
    ):
        assert not judge_report(md.replace(line, line + extra), graph, ev, facts).passed, extra
    still_negated = md.replace(line, line + " It did not rise.")
    assert judge_report(still_negated, graph, ev, facts).passed


def test_judge_round6_attacks(graph, fcr_rca):
    md, ev, facts = fcr_rca.to_markdown(), fcr_rca.evidence_numbers(), fcr_rca.facts()
    base, cur = fcr_rca.fmt(fcr_rca.base_value), fcr_rca.fmt(fcr_rca.cur_value)
    line = md.split("\n")[2]
    cell = fcr_rca.cell
    attacks = {
        "interposed clause flips direction": md.replace(
            line, f"fcr_rate, despite lower volume, went up from {base} to {cur} (all contacts)."
        ),
        "unlisted verb with pair": md.replace("went down", "soared", 1),
        "statistically insignificant": md.replace(
            line, line + " The move is statistically insignificant."
        ),
        "indistinguishable": md.replace(
            line, line + " This is statistically indistinguishable from zero."
        ),
        "capitalised fake driver": md.replace(
            f"{cell.dimension} = {cell.slice}", "Vendor = partner_a", 1
        ),
        "fake driver in evidence": md.replace(
            f"Joint drill-down: {cell.dimension} = {cell.slice}",
            f"Joint drill-down: {cell.dimension} = partner_a|phone",
        ),
        "fake driver in table": md.replace("| vendor | partner_b |", "| vendor | partner_a |"),
        "evidence windows swapped": md.replace(
            f"{base} ({fcr_rca.baseline[0]}", f"{cur} ({fcr_rca.baseline[0]}", 1
        ),
    }
    for name, text in attacks.items():
        assert text != md, name
        assert not judge_report(text, graph, ev, facts).passed, name


def test_empty_window_keeps_incident_caveats_and_passes_the_judge(graph):
    """The survey gap empties the current window; the report must still carry the incident
    (it explains the gap) and be a flat, judge-clean report rather than one with no SIGNAL."""
    r = run_rca(graph, "csat_rate", ("2025-11-24", "2025-11-30"), ("2025-12-01", "2025-12-03"))
    assert r.empty_windows == ["current"]
    assert any("survey-gap-2025-12" in c for c in r.caveats)
    md = r.to_markdown()
    assert "survey-gap-2025-12" in md
    assert md.rstrip().endswith("direction=flat | value=nan")
    v = judge_report(md, graph, r.evidence_numbers(), r.facts())
    assert v.passed, v.render()
    tampered = md.replace("direction=flat", "direction=down")
    assert not judge_report(tampered, graph, r.evidence_numbers(), r.facts()).passed


def test_nan_signal_is_rejected_when_the_current_window_has_data(graph, fcr_rca):
    import re

    md = re.sub(r"value=\S+", "value=nan", fcr_rca.to_markdown())
    assert not judge_report(md, graph, fcr_rca.evidence_numbers(), fcr_rca.facts()).passed


def test_segment_dimension_is_not_a_driver_candidate(graph, monkeypatch):
    import re

    import spa.rca as rca

    assert rca.segment_dimensions(graph, "enterprise") == {"plan_tier"}
    assert rca.segment_dimensions(graph, "self_serve") == set()  # IN ('basic', 'pro') varies
    seen = {}
    original = rca.candidate_dimensions

    def spy(g, metric, exclude):
        seen["exclude"] = set(exclude)
        return original(g, metric, exclude)

    def runner(sql):
        current = ">= DATE '2025-01-02'" in sql
        k, n = (600, 1000) if current else (500, 1000)
        dims = re.findall(r"\n  [\w.]+ AS (\w+),", sql) or ["period"]
        keys = ["2025-01-02"] if dims == ["period"] else ["x"] * len(dims)
        cols = [*dims, "fcr_rate", "volume", "numerator", "denominator"]
        return pd.DataFrame([[*keys, k / n, n, k, n]], columns=cols)

    monkeypatch.setattr(rca, "candidate_dimensions", spy)
    r = run_rca(
        graph,
        "fcr_rate",
        ("2025-01-01", "2025-01-01"),
        ("2025-01-02", "2025-01-02"),
        segment="enterprise",
        runner=runner,
    )
    assert r.test.significant and "plan_tier" in seen["exclude"]
    assert all("AS plan_tier" not in q for q in r.queries)
