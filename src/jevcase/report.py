"""One symbol, one period, two arms: the calibration report.

A single self-contained HTML page for Leif. Calibration leads, in the order
agreed for spec 008: `big_move` reliability for Jev beside the heuristic, then
`up`, then both equity curves, then Jev's latency and cost, then a sample of
the trace. Charts are inline SVG, so the page opens offline.

Latency and cost are measured on fresh calls only: a cached answer carries
neither (spec 005). The page says how many answers came from the cache.
"""

from __future__ import annotations

import io
import math
import statistics
from dataclasses import dataclass

import jinja2
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from jevcase.backtest import BacktestResult  # noqa: E402
from jevcase.calibration import (  # noqa: E402
    Bin,
    base_rate,
    brier,
    brier_skill,
    reliability,
)
from jevcase.scoring import QuestionScore, ScoredRun, check_comparable  # noqa: E402

PRICE_PER_M_INPUT_TOKENS = 0.042
"""USD per million input tokens, from TypeSafe's pricing page: reported, not
verified against an invoice. Output tokens are free."""

TRACE_SAMPLE = 20
"""Rows in the trace sample, evenly spaced over the run."""


@dataclass(frozen=True)
class QuestionStats:
    n: int
    base_rate: float
    brier: float
    skill: float | None
    bins: tuple[Bin, ...]
    excluded: dict[str, int]


@dataclass(frozen=True)
class UsageStats:
    """`fresh` answers were called for; `cached` came from the response cache.
    Latency, tokens and cost are over fresh answers, None when none measured."""

    decisions: int
    fresh: int
    cached: int
    median_ms: float | None
    p95_ms: float | None
    mean_input_tokens: float | None
    cost_usd: float | None


@dataclass(frozen=True)
class Arm:
    label: str
    result: BacktestResult
    scored: ScoredRun


@dataclass(frozen=True)
class ReportInput:
    symbol: str
    start: pd.Timestamp
    end: pd.Timestamp
    snapshot: str
    command: str
    run_date: str
    jev: Arm
    heuristic: Arm


def question_stats(score: QuestionScore) -> QuestionStats:
    """Every figure the page shows for one question and one arm.

    Raises:
        ValueError: nothing was scored.

    Author: Leif Naess
    """
    if not score.ps:
        raise ValueError(f"empty score: every decision was excluded ({score.excluded})")
    return QuestionStats(
        n=len(score.ps),
        base_rate=base_rate(score.ys),
        brier=brier(score.ps, score.ys),
        skill=brier_skill(score.ps, score.ys),
        bins=reliability(score.ps, score.ys),
        excluded=dict(score.excluded),
    )


def usage_stats(result: BacktestResult) -> UsageStats:
    """Decisions, the cache share, and latency and cost over fresh answers.

    Author: Leif Naess
    """
    decided = [r for r in result.rows if r.model is not None]
    fresh = [r for r in decided if not r.cached]
    latencies = [r.latency_ms for r in fresh if r.latency_ms is not None]
    tokens = [r.input_tokens for r in fresh if r.input_tokens is not None]
    return UsageStats(
        decisions=len(decided),
        fresh=len(fresh),
        cached=len(decided) - len(fresh),
        median_ms=statistics.median(latencies) if latencies else None,
        p95_ms=float(pd.Series(latencies).quantile(0.95)) if latencies else None,
        mean_input_tokens=statistics.fmean(tokens) if tokens else None,
        cost_usd=sum(tokens) * PRICE_PER_M_INPUT_TOKENS / 1e6 if tokens else None,
    )


# --------------------------------------------------------------------------- #
# Charts
# --------------------------------------------------------------------------- #


def _svg(fig: plt.Figure) -> str:  # pyright: ignore[reportPrivateImportUsage]
    buf = io.StringIO()
    fig.savefig(buf, format="svg", metadata={"Date": None}, bbox_inches="tight")
    plt.close(fig)
    text = buf.getvalue()
    return text[text.index("<svg") :]


def _reliability_chart(
    stats: tuple[QuestionStats, QuestionStats], labels: tuple[str, str]
) -> str:
    fig, axes = plt.subplots(1, 2, figsize=(9, 4.2), sharey=True)
    for ax, s, label in zip(axes, stats, labels, strict=True):
        ax.plot([0, 1], [0, 1], color="#999", lw=1, ls="--")
        filled = [b for b in s.bins if b.n > 0]
        xs = [b.mean_p for b in filled]
        ys = [b.freq for b in filled]
        err = [
            [b.freq - b.ci_lo for b in filled],  # type: ignore[operator]
            [b.ci_hi - b.freq for b in filled],  # type: ignore[operator]
        ]
        ax.errorbar(xs, ys, yerr=err, fmt="o", color="#1f5fa8", capsize=3, ms=5)
        for b in filled:
            ax.annotate(
                str(b.n),
                (b.mean_p, b.freq),
                textcoords="offset points",  # type: ignore[arg-type]
                xytext=(6, -10),
                fontsize=7,
                color="#555",
            )
        ax.axhline(s.base_rate, color="#c77", lw=1, ls=":")
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.set_title(f"{label}: n={s.n}, Brier {s.brier:.4f}", fontsize=10)
        ax.set_xlabel("stated probability (bin mean)")
        ax.grid(alpha=0.2)
    axes[0].set_ylabel("observed frequency, 95% Wilson")
    return _svg(fig)


def _equity_chart(arms: tuple[Arm, Arm]) -> str:
    fig, ax = plt.subplots(figsize=(9, 3.2))
    for arm, colour in zip(arms, ("#1f5fa8", "#b5651d"), strict=True):
        ax.plot(
            [r.equity for r in arm.result.rows], label=arm.label, color=colour, lw=1.2
        )
    ax.axhline(0, color="#999", lw=0.8)
    ax.set_xlabel("bar in run (sessions joined; overnight gaps removed)")
    ax.set_ylabel("equity, price units, 1 share")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2)
    return _svg(fig)


# --------------------------------------------------------------------------- #
# The page
# --------------------------------------------------------------------------- #


def _fmt(value: float | None, spec: str = ".4f") -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "n/a"
    return format(value, spec)


def _trace_sample(jev: Arm, heur: Arm) -> list[dict[str, str]]:
    n = len(jev.result.rows)
    picks = (
        sorted(
            {round(k * (n - 1) / max(TRACE_SAMPLE - 1, 1)) for k in range(TRACE_SAMPLE)}
        )
        if n
        else []
    )
    out = []
    for i in picks:
        a, b = jev.result.rows[i], heur.result.rows[i]
        out.append(
            {
                "time": f"{a.timestamp.tz_convert('America/New_York'):%Y-%m-%d %H:%M}",
                "jev_up": _fmt(a.up, ".2f"),
                "jev_big": _fmt(a.big_move, ".2f"),
                "jev_action": f"{a.action.value}{' (' + a.reason + ')' if a.reason else ''}",
                "heur_up": _fmt(b.up, ".2f"),
                "heur_big": _fmt(b.big_move, ".2f"),
                "heur_action": f"{b.action.value}{' (' + b.reason + ')' if b.reason else ''}",
            }
        )
    return out


_TEMPLATE = jinja2.Environment(
    autoescape=True, undefined=jinja2.StrictUndefined
).from_string(
    """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>{{ d.symbol }} {{ period }} calibration</title>
<style>
body { font: 14px/1.45 system-ui, sans-serif; max-width: 980px; margin: 2rem auto; padding: 0 16px; color: #222; background: #fcfcfb; }
h1 { font-size: 1.4rem; margin-bottom: .2rem; } h2 { font-size: 1.1rem; margin-top: 2.2rem; border-bottom: 1px solid #ddd; }
table { border-collapse: collapse; margin: .6rem 0; font-variant-numeric: tabular-nums; }
th, td { padding: 3px 10px; border-bottom: 1px solid #eee; text-align: right; } th:first-child, td:first-child { text-align: left; }
.meta td { text-align: left; } .note { color: #555; font-size: 13px; } code { font-size: 12px; }
.wide { overflow-x: auto; }
</style></head><body>
<h1>{{ d.symbol }}, {{ period }}: does Jev's probability mean what it says?</h1>
<p class="note">Jev is not deterministic, so this page is one draw: a single run of it, against a deterministic heuristic, over the same bars. Both arms are scored on the decisions both made; a bar one arm could not answer is dropped from the other and counted there as other_arm.</p>
<table class="meta">
<tr><td>Symbol</td><td>{{ d.symbol }}</td></tr>
<tr><td>Period</td><td>{{ period }} (UTC, end exclusive)</td></tr>
<tr><td>Snapshot</td><td><code>{{ d.snapshot }}</code>, price basis {{ basis }}</td></tr>
<tr><td>Models</td><td>{{ jev_model }} beside {{ heur_model }}</td></tr>
<tr><td>Run date</td><td>{{ d.run_date }}</td></tr>
<tr><td>Command</td><td><code>{{ d.command }}</code></td></tr>
</table>
{% for q in questions %}
<h2 id="{{ q.id }}">{{ q.title }}</h2>
<p class="note">{{ q.text }}</p>
<table>
<tr><th></th><th>{{ d.jev.label }}</th><th>{{ d.heuristic.label }}</th></tr>
<tr><td>Scored decisions (n)</td><td data-k="jev-{{ q.id }}-n">{{ q.jev.n }}</td><td data-k="heur-{{ q.id }}-n">{{ q.heur.n }}</td></tr>
<tr><td>Base rate</td><td data-k="jev-{{ q.id }}-base">{{ fmt(q.jev.base_rate, ".3f") }}</td><td data-k="heur-{{ q.id }}-base">{{ fmt(q.heur.base_rate, ".3f") }}</td></tr>
<tr><td>Brier</td><td data-k="jev-{{ q.id }}-brier">{{ fmt(q.jev.brier) }}</td><td data-k="heur-{{ q.id }}-brier">{{ fmt(q.heur.brier) }}</td></tr>
<tr><td>Skill vs base rate</td><td data-k="jev-{{ q.id }}-skill">{{ fmt(q.jev.skill, "+.4f") }}</td><td data-k="heur-{{ q.id }}-skill">{{ fmt(q.heur.skill, "+.4f") }}</td></tr>
<tr><td>Excluded</td><td data-k="jev-{{ q.id }}-excluded">{{ excl(q.jev.excluded) }}</td><td data-k="heur-{{ q.id }}-excluded">{{ excl(q.heur.excluded) }}</td></tr>
</table>
<div class="wide">{{ q.chart | safe }}</div>
<div class="wide"><table>
<tr><th>Bin</th><th>{{ d.jev.label }} n</th><th>stated</th><th>observed</th><th>95% CI</th><th>{{ d.heuristic.label }} n</th><th>stated</th><th>observed</th><th>95% CI</th></tr>
{% for a, b in q.bins %}<tr><td>[{{ fmt(a.lo, ".1f") }}, {{ fmt(a.hi, ".1f") }}{{ "]" if loop.last else ")" }}</td>
<td data-k="jev-{{ q.id }}-bin{{ loop.index0 }}-n">{{ a.n }}</td><td data-k="jev-{{ q.id }}-bin{{ loop.index0 }}-stated">{{ fmt(a.mean_p, ".3f") }}</td><td data-k="jev-{{ q.id }}-bin{{ loop.index0 }}-observed">{{ fmt(a.freq, ".3f") }}</td><td data-k="jev-{{ q.id }}-bin{{ loop.index0 }}-ci">{{ ci(a) }}</td>
<td data-k="heur-{{ q.id }}-bin{{ loop.index0 }}-n">{{ b.n }}</td><td data-k="heur-{{ q.id }}-bin{{ loop.index0 }}-stated">{{ fmt(b.mean_p, ".3f") }}</td><td data-k="heur-{{ q.id }}-bin{{ loop.index0 }}-observed">{{ fmt(b.freq, ".3f") }}</td><td data-k="heur-{{ q.id }}-bin{{ loop.index0 }}-ci">{{ ci(b) }}</td></tr>
{% endfor %}</table></div>
{% endfor %}
<h2 id="equity">Equity, secondary</h2>
<p class="note">The policy is stated and untuned (spec 007); this is where the decisions led, not a strategy result.</p>
<table>
<tr><th></th><th>{{ d.jev.label }}</th><th>{{ d.heuristic.label }}</th></tr>
<tr><td>Fills</td><td data-k="jev-fills">{{ d.jev.result.summary.fills }}</td><td data-k="heur-fills">{{ d.heuristic.result.summary.fills }}</td></tr>
<tr><td>Total cost</td><td>{{ fmt(d.jev.result.summary.total_cost, ".2f") }}</td><td>{{ fmt(d.heuristic.result.summary.total_cost, ".2f") }}</td></tr>
<tr><td>Final equity</td><td data-k="jev-equity">{{ fmt(d.jev.result.summary.final_equity, "+.2f") }}</td><td data-k="heur-equity">{{ fmt(d.heuristic.result.summary.final_equity, "+.2f") }}</td></tr>
<tr><td>Days ended early</td><td>{{ d.jev.result.summary.days_ended_early }}</td><td>{{ d.heuristic.result.summary.days_ended_early }}</td></tr>
</table>
<div class="wide">{{ equity_chart | safe }}</div>
<h2 id="usage">Latency and cost</h2>
<table>
<tr><th></th><th>{{ d.jev.label }}</th></tr>
<tr><td>Decisions</td><td>{{ usage.decisions }}</td></tr>
<tr><td>Fresh calls / from cache</td><td data-k="usage-fresh">{{ usage.fresh }} / {{ usage.cached }}</td></tr>
<tr><td>Latency, median / p95 (fresh calls), ms</td><td><span data-k="usage-median">{{ fmt(usage.median_ms, ".0f") }}</span> / <span data-k="usage-p95">{{ fmt(usage.p95_ms, ".0f") }}</span></td></tr>
<tr><td>Mean input tokens (fresh calls)</td><td>{{ fmt(usage.mean_input_tokens, ".0f") }}</td></tr>
<tr><td>Input-token cost (fresh calls)</td><td>${{ fmt(usage.cost_usd, ".4f") }} at ${{ price }}/M, a reported rate</td></tr>
</table>
<h2 id="trace">Trace sample</h2>
<p class="note">{{ trace | length }} rows evenly spaced over the run; times New York.</p>
<div class="wide"><table>
<tr><th>Time</th><th>{{ d.jev.label }} up</th><th>big_move</th><th>action</th><th>{{ d.heuristic.label }} up</th><th>big_move</th><th>action</th></tr>
{% for r in trace %}<tr><td>{{ r.time }}</td><td data-k="trace{{ loop.index0 }}-jev-up">{{ r.jev_up }}</td><td data-k="trace{{ loop.index0 }}-jev-big">{{ r.jev_big }}</td><td>{{ r.jev_action }}</td><td data-k="trace{{ loop.index0 }}-heur-up">{{ r.heur_up }}</td><td data-k="trace{{ loop.index0 }}-heur-big">{{ r.heur_big }}</td><td>{{ r.heur_action }}</td></tr>
{% endfor %}</table></div>
</body></html>
"""
)

_QUESTIONS = (
    (
        "big_move",
        "big_move: a move of more than 1.5 rvol20 in the next 15 minutes",
        "The headline. The market answers this one with signal (spec 006).",
    ),
    (
        "up",
        "up: a higher close 15 minutes on",
        "Second. At this horizon the market gives `up` almost no signal (spec 006), so a Brier near the base-rate reference is the expected result.",
    ),
)


def render(data: ReportInput) -> str:
    """The report page as one HTML string.

    Raises:
        ValueError: the arms ran over different bars or were scored on
            different decisions, or a question has nothing scored.

    Author: Leif Naess
    """
    check_comparable(data.jev.result, data.heuristic.result)
    for q in ("big_move", "up"):
        if (
            getattr(data.jev.scored, q).stamps
            != getattr(data.heuristic.scored, q).stamps
        ):
            raise ValueError(
                f"{q}: the arms were not scored on the same decisions; score them "
                "with scoring.score_pair"
            )
    plt.rcParams["svg.hashsalt"] = "jevcase"
    plt.rcParams["svg.fonttype"] = "none"  # text stays text: searchable, smaller
    questions = []
    for qid, title, text in _QUESTIONS:
        js = question_stats(getattr(data.jev.scored, qid))
        hs = question_stats(getattr(data.heuristic.scored, qid))
        questions.append(
            {
                "id": qid,
                "title": title,
                "text": text,
                "jev": js,
                "heur": hs,
                "chart": _reliability_chart(
                    (js, hs), (data.jev.label, data.heuristic.label)
                ),
                "bins": list(zip(js.bins, hs.bins, strict=True)),
            }
        )
    return _TEMPLATE.render(
        d=data,
        period=f"{data.start:%Y-%m-%d %H:%M} to {data.end:%Y-%m-%d %H:%M}",
        basis=data.jev.result.summary.price_basis,
        jev_model=data.jev.scored.model,
        heur_model=data.heuristic.scored.model,
        questions=questions,
        equity_chart=_equity_chart((data.jev, data.heuristic)),
        usage=usage_stats(data.jev.result),
        trace=_trace_sample(data.jev, data.heuristic),
        price=PRICE_PER_M_INPUT_TOKENS,
        fmt=_fmt,
        excl=lambda e: ", ".join(f"{k} {v}" for k, v in sorted(e.items())) or "none",
        ci=lambda b: "n/a" if b.n == 0 else f"{b.ci_lo:.2f}–{b.ci_hi:.2f}",
    )
