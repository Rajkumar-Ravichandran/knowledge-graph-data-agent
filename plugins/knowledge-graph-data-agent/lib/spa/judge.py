"""L1 quality gate: deterministic checks every deliverable must pass before anyone sees it.

Checks (all against the `output-format-spec` node):
  - required sections are present, as `## ` headings, in order;
  - every SIGNAL line parses and names a known metric and segment;
  - every SIGNAL value sits inside the metric's `valid_range`;
  - direction words in the Answer ("rose", "fell", ...) agree with the SIGNAL direction.

With evidence (the file `spa rca --out` writes next to the report):
  - every number in the Answer and Evidence sections matches an evidence number, as printed
    (sign kept, tolerance set by the printed decimals, a fraction may be printed as a
    percentage). Derived numbers count only if the analysis produced them;
  - with structured facts (baseline, current, change): "from X to Y" must read baseline to
    current, the SIGNAL value must be the current value, and the SIGNAL direction must match
    the sign of the change.

Grounding is a sanity check, not proof: a fabricated number printed with one decimal matches
some evidence number by chance about 3% of the time on a typical RCA report (about 20% for a
bare integer percentage). The structured-fact checks are exact.

A FAIL means fix the report, not add a caveat.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from spa.kg.loader import Graph

REQUIRED_SECTIONS = ("Answer", "Evidence", "Method", "Caveats", "SIGNALS")
SIGNAL_RE = re.compile(
    r"^SIGNAL\s*\|\s*metric=(?P<metric>[\w\-]+)\s*\|\s*segment=(?P<segment>[\w\-]+)\s*\|\s*"
    r"direction=(?P<direction>up|down|flat)\s*\|\s*value=(?P<value>\S+)\s*$"
)
_NUM = re.compile(
    r"(?<![\w.])(?P<sign>[-+−])?(?P<num>(?:\d[\d,]*(?:\.\d+)?|\.\d+))(?![\w.]\d)"
    r"(?P<pct>\s*(?:%|pts\b|points?\b|pp\b|percent\b|percentage points\b))?",
    re.I,
)
_MONTHS = (
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
_DATES = re.compile(
    r"\b\d{4}-\d{2}-\d{2}\b"
    r"|\bQ[1-4]\s+(?:19|20)\d{2}\b"
    rf"|\b(?:{_MONTHS})\.?\s+(?:19|20)\d{{2}}\b"
    r"|\b(?:in|during|since|through|until)\s+(?:19|20)\d{2}\b"
    r"|\b(?:19|20)\d{2}\s+(?:to|through|-)\s+(?:19|20)\d{2}\b",
    re.I,
)
_UP = re.compile(
    r"\b(rose|rise|rises|risen|rising|increased?|increases|increasing|grew|grown|growing|"
    r"climbed?|climbing|jumped|jump|surged?|gained?|went up|is up|was up|up by|higher|spiked?|"
    r"doubled|tripled|ticked up|edged up|recovered|rebounded|bounced back|moved up|inched up|"
    r"crept up|trended up|trended upward|upward|upticks?|expanded|grew)\b",
    re.I,
)
_DOWN = re.compile(
    r"\b(fell|fall|falls|fallen|falling|dropped|drops?|dropping|decreased?|decreases|decreasing|"
    r"declined?|declines|declining|slipped|slid|sank|plunged|plummeted|went down|is down|"
    r"was down|down by|lower|halved|ticked down|edged down|eroded|moved down|inched down|"
    r"crept down|dipped|dips?|shrank|shrunk|contracted|trended down|trended downward|downward|"
    r"downticks?)\b",
    re.I,
)
_BETTER = re.compile(r"\b(improved?|improves|improving|improvement|better)\b", re.I)
_WORSE = re.compile(r"\b(worsened|worsens?|worsening|deteriorated?|worse)\b", re.I)
_P_VALUE = re.compile(
    r"\bp(?:[- ]value)?\s*(?P<op><=|>=|≤|≥|<|>|=|≈|~|:|\bis\b|\bof\b)\s*(?P<v>[^\s,;)]*)", re.I
)
_P_NUMBER = re.compile(r"^\d*\.?\d+(?:e-?\d+)?$", re.I)
_NOISE = re.compile(
    r"(within normal variation|\binsignifican|indistinguishab|not\s+distinguishab|"
    r"\bnot\s+(?:statistically\s+)?significan|\bno\s+(?:real|meaningful|significant|"
    r"statistically\s+significant)\s+(?:change|difference|move)|\bnoise\b|by chance|"
    r"may be chance|random variation|not meaningful)",
    re.I,
)
# A negation reaches at most two words forward and never across clause punctuation or a clause
# word: in "did not fall; it rose" the "not" negates "fall" only.
_NEG_GAP = r"[^\w;,.:!?()\u2013\u2014]+"
_NEGATION = re.compile(
    r"\b(not|never|no|didn't|did not|isn't|wasn't|hasn't|hardly)\b"
    rf"{_NEG_GAP}(?:(?!(?:but|while|whereas|although|though|yet|instead|rather|and|which)\b)"
    rf"\w+{_NEG_GAP}){{0,2}}$",
    re.I,
)
_DRIVER = re.compile(r"\b(?P<dim>[a-z_]+(?:x[a-z_]+)?)\s*=\s*(?P<slice>[A-Za-z0-9_|]+)", re.I)
_DRIVER_ANY = re.compile(
    r"\b(?P<dim>[a-z_]+(?:x[a-z_]+)?)\s*==?\s*['\"`]?(?P<slice>[A-Za-z0-9_|]+)['\"`]?", re.I
)
_TABLE_ROW = re.compile(
    r"^[ \t]*\|?[ \t]*(?P<dim>[^|\n]+?)[ \t]*\|[ \t]*(?P<slice>[^|\n]+?)[ \t]*\|", re.M
)
_WINDOW_VALUE = re.compile(
    r"(?P<v>[-+−]?\d[\d,]*(?:\.\d+)?)\s*%?\s*\((?P<s>\d{4}-\d{2}-\d{2})\s*"
    r"(?:to|through|until|-|–|—)\s*(?P<e>\d{4}-\d{2}-\d{2})"
)
_N = r"[-+−]?\d[\d,]*(?:\.\d+)?"
_HEADLINE = re.compile(
    rf"^\s*(?P<metric>[A-Za-z0-9_\-]+)\b(?P<mid>[^.]*?)\b(?P<verb>went up|went down|moved|was flat)"
    rf"\s+from\s+(?P<a>{_N})\s*%?\s+to\s+(?P<b>{_N})",
    re.I,
)
_FROM_TO = re.compile(rf"\bfrom\s+(?P<a>{_N})\s*%?\s+to\s+(?P<b>{_N})", re.I)
_TO_FROM = re.compile(rf"\bto\s+(?P<b>{_N})\s*%?\s+from\s+(?P<a>{_N})", re.I)
_FLAT = re.compile(r"\b(stable|flat|unchanged|steady|held)\b", re.I)
_CLAUSE = re.compile(r"[;,]|\b(?:while|whereas|but|although|though)\b|\(|\)", re.I)


_INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u2060\ufeff]")


def normalize_text(text: str) -> str:
    """NFKC (full-width `＝` -> `=`), invisible characters removed, markdown emphasis and HTML
    tags stripped, so formatting cannot hide a claim from the checks."""
    text = _INVISIBLE.sub("", unicodedata.normalize("NFKC", text)).replace("\u00a0", " ")
    text = re.sub(r"<[^>\n]{1,40}>", "", text)
    text = re.sub(r"\[([^\]\n]+)\]\([^)\n]*\)", r"\1", text)
    return re.sub(r"(\*\*|__|(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w))", "", text)


@dataclass
class Verdict:
    checks: list[tuple[str, bool, str]] = field(default_factory=list)
    grounding_checked: bool = False
    unverified_notes: bool = False

    @property
    def passed(self) -> bool:
        return all(ok for _, ok, _ in self.checks)

    def add(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append((name, ok, detail))

    def render(self) -> str:
        lines = [f"L1 verdict: {'PASS' if self.passed else 'FAIL'}"]
        lines += [
            f"  [{'ok' if ok else 'FAIL'}] {name}{': ' + d if d else ''}"
            for name, ok, d in self.checks
        ]
        if not self.grounding_checked:
            lines.append("  [--] numbers NOT checked against evidence (no evidence given)")
        if self.unverified_notes:
            lines.append(
                "  [--] ## Notes is narrative: only supported claims are checked; needs L2 review"
            )
        return "\n".join(lines)


def _heading(name: str) -> re.Pattern:
    return re.compile(rf"^##[ \t]+{name}[ \t]*$", re.M)


def _section(text: str, name: str) -> str:
    m = _heading(name).search(text)
    if not m:
        return ""
    rest = text[m.end() :]
    nxt = re.search(r"^##\s", rest, re.M)
    return rest[: nxt.start()] if nxt else rest


def _parse(raw: str) -> float:
    return float(raw.replace(",", "").replace("−", "-"))


def _decimals(raw: str) -> int:
    return len(raw.split(".")[1]) if "." in raw else 0


def _numbers(text: str) -> list[tuple[float, int, bool, bool]]:
    """(value, printed decimals, explicitly signed, printed as a percentage) per number."""
    text = _DATES.sub(" ", text)
    out = []
    for m in _NUM.finditer(text):
        raw = m.group("num")
        try:
            value = _parse(raw)
        except ValueError:
            continue
        if m.group("sign") in {"-", "−"}:
            value = -value
        out.append((value, _decimals(raw), m.group("sign") is not None, bool(m.group("pct"))))
    return out


def _close(printed: float, decimals: int, candidate: float) -> bool:
    return abs(printed - candidate) <= 0.5 * 10**-decimals + 1e-9


def _grounded(
    value: float, decimals: int, signed: bool, evidence: list[float], pct: bool | None = None
) -> bool:
    """Matches an evidence number as printed. A number printed with `%`/`pts` is a fraction
    times 100; one printed without is the number itself (`pct=None`: either)."""
    for e in evidence:
        scaled = (e * 100,) if pct else (e,) if pct is False else (e, e * 100)
        for c in scaled:
            if signed and _close(value, decimals, c):
                return True
            if not signed and _close(abs(value), decimals, abs(c)):
                return True
    return False


def _fold_ascii(name: str) -> str:
    return name.translate(str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"))


def _reads_as(raw: str, fact: float, pct: bool | None = None) -> bool:
    """Does the printed `raw` round from `fact`? With `pct`, as a percentage (`fact * 100`);
    with `pct=False`, as is; with None, either."""
    value, dp = _parse(raw), _decimals(raw)
    if pct is None:
        return _close(value, dp, fact) or _close(value, dp, fact * 100)
    return _close(value, dp, fact * 100 if pct else fact)


def _names(graph: Graph, metric: str) -> list[str]:
    node = graph.get(metric)
    names = {metric, metric.replace("_", " ")}
    if node is not None:
        names.add(re.sub(r"\s*\(.*?\)", "", node.title))
        names |= {str(a) for a in node.get("aliases") or []}
    return sorted((n.lower() for n in names if len(n) > 2), key=len, reverse=True)


def _asserted(pattern: re.Pattern, text: str) -> bool:
    """True if `pattern` occurs without a negation just before it ("did not decline")."""
    return any(not _NEGATION.search(text[: m.start()]) for m in pattern.finditer(text))


def _directions(text: str, higher_better: bool | None) -> set[str]:
    """Directions ("up"/"down") the words in `text` assert; negated words assert nothing."""
    found = set()
    if _asserted(_UP, text):
        found.add("up")
    if _asserted(_DOWN, text):
        found.add("down")
    if higher_better is not None:
        if _asserted(_BETTER, text):
            found.add("up" if higher_better else "down")
        if _asserted(_WORSE, text):
            found.add("down" if higher_better else "up")
    return found


_CONTINUES = re.compile(r"^\s*(?:it|this|that|which|the\s+(?:rate|metric))\b", re.I)
_CONTRAST = {"but", "yet", "though", "although", "whereas", "while"}


def _clauses_about(text: str, names: list[str]) -> list[str]:
    """Clauses naming the metric, plus the clause right after one when it continues the same
    subject: a pronoun ("..., it rose") or a subject-less verb after "but" ("... but rose")."""
    parts = re.split(f"({_CLAUSE.pattern})", text, flags=re.I)
    out: list[str] = []
    prev_hit, sep = False, ""
    for i, part in enumerate(parts):
        if i % 2:
            if part and part.strip():
                sep = part.strip().lower()
            continue
        if not part or not part.strip():
            continue
        named = any(re.search(rf"\b{re.escape(n)}\b", part.lower()) for n in names)
        bare_verb = sep in _CONTRAST and bool(_UP.match(part.strip()) or _DOWN.match(part.strip()))
        if named or (prev_hit and (_CONTINUES.match(part) or bare_verb)):
            out.append(part)
            prev_hit = True
        else:
            prev_hit = False
        sep = ""
    return out


def _sentences_about(text: str, names: list[str], whole_if_none: bool) -> str:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    hits = [p for p in parts if any(re.search(rf"\b{re.escape(n)}\b", p.lower()) for n in names)]
    return " ".join(hits) if hits else (text if whole_if_none else (parts[0] if parts else ""))


def judge_report(
    text: str,
    graph: Graph,
    evidence: list[float] | None = None,
    facts: dict[str, Any] | None = None,
    locked_sections: dict[str, str] | None = None,
) -> Verdict:
    text = normalize_text(text)
    v = Verdict(grounding_checked=evidence is not None)
    pos = {}
    repeated = []
    for name in REQUIRED_SECTIONS:
        found = list(_heading(name).finditer(text))
        pos[name] = found[0].start() if found else -1
        if len(found) > 1:
            repeated.append(f"## {name}")
    missing = [f"## {h}" for h, p in pos.items() if p < 0]
    v.add("required sections", not missing, ", ".join(missing))
    if repeated:
        v.add("each section appears once", False, ", ".join(repeated))
    present = [p for p in pos.values() if p >= 0]
    v.add("section order", present == sorted(present))

    signals = [ln.strip() for ln in _section(text, "SIGNALS").splitlines() if ln.strip()]
    v.add("at least one SIGNAL", bool(signals))
    parsed = []
    for line in signals:
        m = SIGNAL_RE.match(line)
        if not m:
            v.add("SIGNAL grammar", False, line[:80])
            continue
        try:
            value = float(m["value"])
        except ValueError:
            v.add("SIGNAL value is a number", False, m["value"][:40])
            continue
        metric = graph.get(m["metric"])
        if metric is None or metric.type != "metric":
            v.add("SIGNAL metric known", False, m["metric"])
            continue
        seg = m["segment"]
        if seg != "all" and (graph.get(seg) is None or graph.get(seg).type != "segment"):
            v.add("SIGNAL segment known", False, seg)
        rng = metric.get("valid_range")
        if math.isnan(value):
            v.add("SIGNAL with no value is flat", m["direction"] == "flat", m["direction"])
        elif isinstance(rng, list) and len(rng) == 2:
            try:
                lo, hi = float(rng[0]), float(rng[1])
            except (TypeError, ValueError):
                lo, hi = -math.inf, math.inf
            ok = lo <= value <= hi
            detail = "" if ok else f"{value} not in [{lo:g}, {hi:g}]"
            v.add(f"{metric.id} within valid range", ok, detail)
        parsed.append((m["metric"], m["direction"], value, seg, m["value"]))

    answer = _section(text, "Answer")
    single = len(parsed) == 1
    for metric, direction, *_ in parsed:
        about = _sentences_about(answer, _names(graph, metric), single)
        up, down = bool(_UP.search(about)), bool(_DOWN.search(about))
        if (direction == "up" and down and not up) or (direction == "down" and up and not down):
            v.add(
                "direction words agree with SIGNAL",
                False,
                f"SIGNAL says {direction} for {metric}, the Answer says the opposite",
            )
        if direction == "flat" and (up or down) and not _FLAT.search(about):
            v.add(
                "direction words agree with SIGNAL",
                False,
                f"SIGNAL says flat for {metric}, the Answer describes a move",
            )

    first = re.search(r"^##[ \t]", text, re.M)
    preamble = text[: first.start()] if first else ""
    extra = [ln for ln in preamble.strip().splitlines() if ln.strip()]
    if extra and (len(extra) > 1 or not extra[0].startswith("# ") or re.search(r"\d", extra[0])):
        v.add("nothing but a title before ## Answer", False, extra[0][:60])
    if evidence is not None:
        claimed = _numbers(preamble + "\n" + answer + "\n" + _section(text, "Evidence"))
        ungrounded = [
            x for x, dp, signed, pct in claimed if not _grounded(x, dp, signed, evidence, pct)
        ]
        v.add(
            "numbers grounded in evidence",
            not ungrounded,
            ", ".join(f"{x:g}" for x in ungrounded[:8]),
        )

    if locked_sections is not None:
        headings = {
            "Answer": "Answer",
            "Evidence": "Evidence",
            "Method": "Method",
            "Caveats": "Caveats",
            "SIGNALS": "SIGNALS",
        }

        def norm_section(value: str) -> str:
            return re.sub(r"\s+", " ", normalize_text(value or "")).strip()

        if preamble.strip():
            v.add("nothing before ## Answer", False, "put narrative in ## Notes")
        for key, heading in headings.items():
            ok = norm_section(_section(text, heading)) == norm_section(locked_sections[key])
            v.add(
                f"{heading} unchanged from the analysis",
                ok,
                "" if ok else "computed sections are locked; write narrative in ## Notes",
            )
        notes = _section(text, "Notes")
        if notes.strip():
            v.unverified_notes = True
            if evidence is not None:
                ungrounded_notes = [
                    value
                    for value, decimals, signed, pct in _numbers(notes)
                    if not _grounded(value, decimals, signed, evidence, pct)
                ]
                v.add(
                    "Notes numbers grounded in evidence",
                    not ungrounded_notes,
                    ", ".join(f"{value:g}" for value in ungrounded_notes[:8]),
                )

    fact_metric = (facts or {}).get("metric")
    fact_segment = (facts or {}).get("segment") or "all"
    if facts and fact_metric:
        base, cur, change = (facts.get(k) for k in ("base_value", "cur_value", "change"))
        about = _sentences_about(answer, _names(graph, fact_metric), True)
        if base is not None and cur is not None:
            b, c = float(base), float(cur)
            for m in [*_FROM_TO.finditer(about), *_TO_FROM.finditer(about)]:
                if not any(_reads_as(x, f) for x in (m["a"], m["b"]) for f in (b, c)):
                    continue  # a from-to about another quantity; plain grounding covers it
                ok = _reads_as(m["a"], b) and _reads_as(m["b"], c)
                v.add(
                    "'from X to Y' reads baseline to current",
                    ok,
                    "" if ok else f"report says {m['a']} -> {m['b']}",
                )
        node = graph.get(fact_metric)
        direction_pref = str(node.get("direction")) if node is not None else ""
        higher_better = {"higher_better": True, "lower_better": False}.get(direction_pref)
        significant = bool(facts.get("significant", True))
        if change is not None and significant and float(change):
            expected = "up" if float(change) > 0 else "down"
            opposite = "down" if expected == "up" else "up"
            clauses = _clauses_about(answer, _names(graph, fact_metric)) or [about]
            stated = set().union(*(_directions(c, higher_better) for c in clauses))
            has_pair = (
                any(
                    _reads_as(m["a"], float(base)) and _reads_as(m["b"], float(cur))
                    for m in [*_FROM_TO.finditer(about), *_TO_FROM.finditer(about)]
                )
                if base is not None and cur is not None
                else False
            )
            if opposite in stated:
                v.add(
                    "direction words match the change",
                    False,
                    f"the Answer says {opposite}; the change is {float(change):+.4g}",
                )
            elif expected not in stated and not has_pair:
                v.add(
                    "the Answer states the direction of the change",
                    False,
                    f"expected it to say {expected} (or give 'from <baseline> to <current>')",
                )
            if _NOISE.search(answer):
                v.add(
                    "significance stated correctly",
                    False,
                    "the change is significant but the Answer calls it noise",
                )
        pv = facts.get("p_value")
        if pv is not None:
            for m in _P_VALUE.finditer(text):
                raw, op = m["v"].rstrip("."), m["op"].lower()
                if not _P_NUMBER.match(raw):
                    v.add("p-value matches the test", False, f"cannot read 'p {op} {m['v']}'")
                    continue
                printed, p = float(raw), float(pv)
                if op in {"<", "≤", "<="}:
                    ok = p <= printed
                elif op in {">", "≥", ">="}:
                    ok = p >= printed
                elif op in {"≈", "~"}:
                    ok = _close(printed, _decimals(raw), p) or abs(printed - p) <= 0.2 * max(
                        p, 1e-12
                    )
                else:
                    ok = _close(printed, _decimals(raw), p)
                v.add("p-value matches the test", ok, "" if ok else f"p {op} {raw} vs {p:.4g}")
        drivers = facts.get("drivers")
        if drivers:
            allowed = {d.lower() for d in [*drivers, *(facts.get("filters") or [])]}
            for m in _DRIVER.finditer(answer):
                claim = f"{m['dim']}={m['slice']}".lower()
                if m["dim"].lower() in {"metric", "segment", "direction", "value", "p"}:
                    continue
                ok = claim in allowed
                v.add("named drivers come from the analysis", ok, "" if ok else claim)
        first_sentence = re.split(r"(?<=[.!?])\s+", answer.strip(), maxsplit=1)[0] if answer else ""
        head = _HEADLINE.match(first_sentence)
        if facts.get("empty_windows"):
            ok = bool(re.match(rf"^\s*{re.escape(fact_metric)} has no data\b", first_sentence))
            v.add(
                "headline",
                ok,
                "" if ok else f"a window has no data: open with `{fact_metric} has no data ...`",
            )
        elif not head or _fold_ascii(head["metric"]) != _fold_ascii(fact_metric):
            v.add(
                "headline",
                False,
                f"the Answer must open with `{fact_metric} went <up|down> from <baseline> to "
                "<current>` (or `moved from ... to ...` for a change that is not significant)",
            )
        elif base is not None and cur is not None and change is not None:
            verb = head["verb"].lower()
            if significant and float(change):
                want = "went up" if float(change) > 0 else "went down"
                ok = verb == want
            else:
                ok = verb in {"moved", "was flat"} or verb == (
                    "went up" if float(change) > 0 else "went down"
                )
            ok_values = _reads_as(head["a"], float(base)) and _reads_as(head["b"], float(cur))
            v.add(
                "headline direction and values match the analysis",
                ok and ok_values,
                ""
                if ok and ok_values
                else f"headline says '{verb} from {head['a']} to {head['b']}'; the analysis says "
                f"{float(base):.4g} -> {float(cur):.4g} ({'significant' if significant else 'not significant'})",
            )
        windows = {tuple(facts.get("baseline") or ()): base, tuple(facts.get("current") or ()): cur}
        for m in _WINDOW_VALUE.finditer(_section(text, "Evidence")):
            fact = windows.get((m["s"], m["e"]))
            if fact is not None:
                ok = _reads_as(m["v"], float(fact))
                v.add(
                    "Evidence values sit in the right window",
                    ok,
                    "" if ok else f"{m['v']} for {m['s']} to {m['e']}",
                )
        if facts.get("drivers"):
            allowed = {d.lower() for d in [*facts["drivers"], *(facts.get("filters") or [])]}
            evidence_text = _section(text, "Evidence")
            claims = [f"{m['dim']}={m['slice']}".lower() for m in _DRIVER.finditer(evidence_text)]
            for row in _TABLE_ROW.finditer(evidence_text):
                dim, sl = row["dim"].strip(), row["slice"].strip()
                if dim.lower() in {"dimension", ""} or set(dim) <= set("-: "):
                    continue
                claims.append(f"{dim}={sl}".lower())
            for claim in claims:
                if claim.split("=")[0] in {"metric", "segment", "direction", "value", "p"}:
                    continue
                ok = claim in allowed
                v.add("Evidence drivers come from the analysis", ok, "" if ok else claim)
        canonical = facts.get("canonical")
        if isinstance(canonical, dict):

            def norm(x: str) -> str:
                return re.sub(r"\s+", " ", normalize_text(x or "")).strip()

            if preamble.strip():
                v.add("nothing before ## Answer", False, "put narrative in ## Notes")
            headings = {
                "answer": "Answer",
                "evidence": "Evidence",
                "method": "Method",
                "caveats": "Caveats",
                "signals": "SIGNALS",
            }
            checks = {"headline": first_sentence}
            checks |= {k: _section(text, h) for k, h in headings.items() if k in canonical}
            for part, written in checks.items():
                ok = norm(written) == norm(canonical.get(part, ""))
                v.add(
                    f"{part} unchanged from the analysis",
                    ok,
                    "" if ok else "computed sections are locked; write narrative in ## Notes",
                )
        for m in re.finditer(r"\bp(?:[- ]?value)?\b[^.\d]{0,20}?(?P<v>\d*\.\d+|\d+)", answer, re.I):
            p_ok = pv is not None and _reads_as(m["v"], float(pv), False)
            if not p_ok and not _P_VALUE.match(m.group(0)):
                v.add("p-value in the Answer matches the test", False, m.group(0)[:40])
        if significant and re.search(
            r"\bnon-?significan|\bis(?:n't| not)\b[^.]{0,30}significan", answer, re.I
        ):
            v.add(
                "significance stated correctly",
                False,
                "the change is significant but the Answer says otherwise",
            )
        if not significant:
            for sentence in re.split(r"(?<=[.!?])\s+", answer):
                negated = re.search(
                    r"\b(?:not|non-?|in|isn't|is not|no)\s*(?:statistically\s+)?significan",
                    sentence,
                    re.I,
                )
                if _asserted(re.compile(r"\bsignifican", re.I), sentence) and not negated:
                    v.add(
                        "significance stated correctly",
                        False,
                        "the change is not significant but the Answer calls it significant",
                    )
                    break
        allowed_drivers = {
            d.lower() for d in [*(facts.get("drivers") or []), *(facts.get("filters") or [])]
        }
        for m in _DRIVER_ANY.finditer(answer + "\n" + _section(text, "Evidence")):
            claim = f"{m['dim']}={m['slice']}".lower()
            if m["dim"].lower() in {"metric", "segment", "direction", "value", "p"}:
                continue
            if claim not in allowed_drivers:
                v.add("named drivers come from the analysis", False, claim)
        notes = _section(text, "Notes")
        if notes.strip():
            v.unverified_notes = True
            if evidence is not None:
                loose = [
                    x
                    for x, dp, signed, pct in _numbers(notes)
                    if not _grounded(x, dp, signed, evidence, pct)
                ]
                v.add(
                    "Notes numbers grounded in evidence",
                    not loose,
                    ", ".join(f"{x:g}" for x in loose[:8]),
                )
            if change is not None and significant and float(change):
                opposite = "down" if float(change) > 0 else "up"
                said = set().union(
                    *(_directions(c, higher_better) for c in re.split(r"(?<=[.!?])\s+", notes))
                )
                if opposite in said:
                    v.add(
                        "Notes agree with the direction of the change",
                        False,
                        f"Notes say {opposite}",
                    )
            if (significant and _NOISE.search(notes)) or (
                not significant
                and re.search(r"(?<!not )(?<!non-)(?<!in)significan", notes, re.I)
                and not re.search(r"\b(?:not|non-?|in)\s*significan", notes, re.I)
            ):
                v.add("Notes state significance correctly", False, "contradicts the test")
            for m in _DRIVER_ANY.finditer(notes):
                claim = f"{m['dim']}={m['slice']}".lower()
                if (
                    m["dim"].lower() not in {"metric", "segment", "direction", "value", "p"}
                    and claim not in allowed_drivers
                ):
                    v.add("Notes drivers come from the analysis", False, claim)
        has_signal = any(m == fact_metric and seg == fact_segment for m, _, _, seg, _ in parsed)
        v.add(
            f"a SIGNAL for {fact_metric}/{fact_segment}",
            has_signal,
            "" if has_signal else "the analysed metric and segment have no SIGNAL line",
        )

    current_empty = "current" in ((facts or {}).get("empty_windows") or [])
    for metric, direction, value, seg, raw in parsed:
        if math.isnan(value):
            ok = current_empty and metric == fact_metric and seg == fact_segment
            v.add("SIGNAL value nan only when the current window has no data", ok, raw)
            continue
        digits = len(re.sub(r"[^0-9]", "", raw).lstrip("0"))
        if value != 0 and digits < 3:
            v.add("SIGNAL value has at least 3 significant digits", False, raw)
        if facts and metric == fact_metric and seg == fact_segment:
            cur, change = facts.get("cur_value"), facts.get("change")
            if cur is not None:
                ok = _close(value, _decimals(raw), float(cur))
                v.add("SIGNAL value is the current value", ok, "" if ok else f"{value} vs {cur}")
            if change is not None and facts.get("significant", True):
                expected = "up" if float(change) > 0 else "down"
                v.add(
                    "SIGNAL direction matches the change",
                    direction == expected,
                    ""
                    if direction == expected
                    else f"significant change of {float(change):+.4g} reported as {direction}",
                )
        elif evidence is not None:
            ok = _grounded(value, _decimals(raw), value < 0, evidence)
            v.add(
                f"SIGNAL value for {metric}/{seg} grounded in evidence",
                ok,
                "" if ok else str(value),
            )
    return v
