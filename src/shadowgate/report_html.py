"""Standalone single-file HTML/SVG executive pilot scorecard generator."""

from __future__ import annotations

import html
from pathlib import Path

from shadowgate.models import (
    DriftLevel,
    DriftReport,
    FlywheelRunSummary,
    GateDecision,
    GateStatus,
    Scorecard,
    SmeOverride,
)


def _status_color(status: GateStatus) -> tuple[str, str]:
    if status == GateStatus.PROMOTE:
        return "#1f6f4a", "#e8f5ee"
    if status == GateStatus.CANARY:
        return "#9a6700", "#fff4d6"
    if status == GateStatus.HOLD:
        return "#b35900", "#ffedd8"
    return "#a12626", "#fdeaea"


def _drift_badge(level: DriftLevel) -> str:
    colors = {
        DriftLevel.OK: ("#1f6f4a", "#e8f5ee"),
        DriftLevel.WARN: ("#9a6700", "#fff4d6"),
        DriftLevel.ALERT: ("#a12626", "#fdeaea"),
    }
    fg, bg = colors[level]
    return (
        f'<span style="display:inline-block;padding:2px 8px;border-radius:4px;'
        f'font-size:12px;font-weight:600;color:{fg};background:{bg};">'
        f"{html.escape(level.value)}</span>"
    )


def _waterfall_svg(stages: list[tuple[str, float, str]]) -> str:
    """Render a pure inline SVG dollar-cost-per-1k waterfall / step comparison chart."""
    width = 760
    height = 240
    pad_l, pad_r, pad_t, pad_b = 70, 24, 24, 56
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    max_val = max((abs(v) for _, v, _ in stages), default=1000.0)
    max_val = max(max_val * 1.18, 12000.0)
    step = plot_w / max(len(stages), 1)
    bar_w = min(78.0, step * 0.62)

    bars: list[str] = []
    for i, (label, val, color) in enumerate(stages):
        x = pad_l + i * step + (step - bar_w) / 2.0
        clamped = max(0.0, val)
        h = (clamped / max_val) * plot_h
        y = pad_t + plot_h - h
        lbl_y = max(pad_t + 10, y - 6)
        bars.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{max(h, 2.0):.1f}" '
            f'rx="3" fill="{color}" />'
        )
        bars.append(
            f'<text x="{x + bar_w / 2:.1f}" y="{lbl_y:.1f}" text-anchor="middle" '
            f'font-size="11" font-weight="600" fill="#1f2328">${val:,.0f}</text>'
        )
        bars.append(
            f'<text x="{x + bar_w / 2:.1f}" y="{height - 26}" text-anchor="middle" '
            f'font-size="11" fill="#4b5563">{html.escape(label)}</text>'
        )

    grid_lines: list[str] = []
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        gy = pad_t + plot_h - frac * plot_h
        gv = frac * max_val
        grid_lines.append(
            f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{width - pad_r}" y2="{gy:.1f}" '
            f'stroke="#e5e7eb" stroke-width="1" />'
        )
        grid_lines.append(
            f'<text x="{pad_l - 8}" y="{gy + 4:.1f}" text-anchor="end" '
            f'font-size="10" fill="#6b7280">${gv:,.0f}</text>'
        )

    return (
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
        f'aria-label="Expected Cost per 1,000 Cases by Pipeline Stage">'
        + "".join(grid_lines)
        + "".join(bars)
        + "</svg>"
    )


def _matrix_table(title: str, matrix: dict[str, dict[str, int]], row_label: str) -> str:
    cols = ["AUTO_APPROVE", "AUTO_DENY", "ESCALATE_TO_HUMAN"]
    short = {
        "AUTO_APPROVE": "APPROVE",
        "AUTO_DENY": "DENY",
        "ESCALATE_TO_HUMAN": "ESCALATE",
    }
    head = "".join(f"<th>{short[c]}</th>" for c in cols)
    rows: list[str] = []
    for r in cols:
        cells = "".join(f"<td class='num'>{matrix.get(r, {}).get(c, 0)}</td>" for c in cols)
        rows.append(f"<tr><td class='row-lbl'>{short[r]}</td>{cells}</tr>")
    return (
        f"<div class='card'><h3>{html.escape(title)}</h3>"
        f"<table><thead><tr><th>{html.escape(row_label)}</th>{head}</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def render_scorecard_html(suite: dict[str, object]) -> str:
    """Build a standalone single-file HTML/SVG executive pilot scorecard."""
    model_label = str(suite["model_label"])
    overall = suite["overall_scorecards"]
    assert isinstance(overall, dict)
    human_sc: Scorecard = overall["all_human"]
    legacy_sc: Scorecard = overall["legacy_rules"]
    raw_sc: Scorecard = overall["raw_model"]
    gated_sc: Scorecard = overall["dollar_gated"]
    clean_sc: Scorecard = overall["sme_clean_gated"]
    noisy_sc: Scorecard = overall["sme_noisy_15pct"]

    overall_gates = suite["overall_gates"]
    assert isinstance(overall_gates, list)
    gates: list[GateDecision] = [g for g in overall_gates if isinstance(g, GateDecision)]
    headline_gate = gates[-1] if gates else gates[0]
    raw_acc_gate = gates[0]
    raw_dol_gate = gates[1]

    drift_day15 = suite["drift_day15"]
    drift_day30 = suite["drift_day30"]
    assert isinstance(drift_day15, DriftReport)
    assert isinstance(drift_day30, DriftReport)

    fw_clean = suite["flywheel_clean"]
    fw_noisy = suite["flywheel_noisy"]
    assert isinstance(fw_clean, FlywheelRunSummary)
    assert isinstance(fw_noisy, FlywheelRunSummary)

    ovr_list = suite["overrides_noisy"]
    assert isinstance(ovr_list, list)
    overrides: list[SmeOverride] = [o for o in ovr_list if isinstance(o, SmeOverride)][:12]

    fg, bg = _status_color(headline_gate.status)
    waterfall_stages = [
        ("All-Human", human_sc.mean_cost_usd * 1000.0, "#64748b"),
        ("Legacy v1", legacy_sc.mean_cost_usd * 1000.0, "#94a3b8"),
        ("Raw Model", raw_sc.mean_cost_usd * 1000.0, "#b45309"),
        ("Dollar-Gated", gated_sc.mean_cost_usd * 1000.0, "#0f766e"),
        ("SME Clean", clean_sc.mean_cost_usd * 1000.0, "#1f6f4a"),
        ("SME 15% Noisy", noisy_sc.mean_cost_usd * 1000.0, "#a12626"),
    ]
    svg_waterfall = _waterfall_svg(waterfall_stages)

    # Slice table rows
    slice_map = suite["slice_scorecards"]
    assert isinstance(slice_map, dict)
    slice_rows: list[str] = []
    for sname, sc_list in slice_map.items():
        for sc in sc_list:
            if not isinstance(sc, Scorecard):
                continue
            slice_rows.append(
                "<tr>"
                f"<td>{html.escape(sname)}</td>"
                f"<td>{html.escape(sc.model_name)}</td>"
                f"<td class='num'>{sc.accuracy.point:.1%} "
                f"<span class='muted'>[{sc.accuracy.low:.1%}, {sc.accuracy.high:.1%}]</span></td>"
                f"<td class='num'>{sc.escalation_rate:.1%}</td>"
                f"<td class='num'>${sc.mean_cost_usd:,.2f}</td>"
                f"<td class='num'>${sc.max_loss_usd:,.0f}</td>"
                f"<td class='num'>${sc.savings_vs_legacy_per_1k.point:,.0f}</td>"
                "</tr>"
            )

    override_rows = "".join(
        "<tr>"
        f"<td>{html.escape(o.override_id)}</td>"
        f"<td>{html.escape(o.case_id)}</td>"
        f"<td>{html.escape(o.failure_category.value)}</td>"
        f"<td>{html.escape(o.original_action.value)} &rarr; "
        f"<strong>{html.escape(o.corrected_action.value)}</strong></td>"
        f"<td>{'NOISY' if o.is_noisy_edit else 'CLEAN'}</td>"
        f"<td>{html.escape(o.reason)}</td>"
        "</tr>"
        for o in overrides
    )

    patch_rows = "".join(
        "<tr>"
        f"<td>{html.escape(fw_label)}</td>"
        f"<td>{html.escape(p.patch_id)}</td>"
        f"<td>{html.escape(p.rule.name)}</td>"
        f"<td>{'ACCEPT' if p.accepted else 'BLOCK'}</td>"
        f"<td class='num'>${p.day1_delta_cost_usd:+,.2f}</td>"
        f"<td>{'MISSED' if p.missed_harmful_update else html.escape(p.blocked_reason or 'OK')}</td>"
        "</tr>"
        for fw_label, fw in (("Clean SME", fw_clean), ("Noisy 15%", fw_noisy))
        for p in fw.patches
    )

    gate_reasons_html = "".join(f"<li>{html.escape(r)}</li>" for r in headline_gate.reasons)
    drift_alerts_html = "".join(
        f"<li>{html.escape(a)}</li>" for a in (drift_day30.alerts or ["No active drift alerts."])
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>ShadowGate Executive Pilot Scorecard</title>
<style>
  :root {{
    --bg: #f8f7f4;
    --surface: #ffffff;
    --ink: #1f2328;
    --muted: #656d76;
    --line: #e2e0da;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 28px 20px 60px;
    background: var(--bg);
    color: var(--ink);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    line-height: 1.45;
  }}
  .wrap {{ max-width: 1080px; margin: 0 auto; }}
  header {{
    display: flex; flex-wrap: wrap; justify-content: space-between;
    align-items: baseline; border-bottom: 1px solid var(--line);
    padding-bottom: 14px; margin-bottom: 20px;
  }}
  h1 {{ font-size: 22px; margin: 0; letter-spacing: -0.02em; }}
  h2 {{ font-size: 16px; margin: 26px 0 10px; }}
  h3 {{ font-size: 14px; margin: 0 0 10px; color: var(--ink); }}
  .sub {{ color: var(--muted); font-size: 13px; }}
  .banner {{
    border: 1px solid {fg}; background: {bg}; color: {fg};
    border-radius: 6px; padding: 14px 16px; margin-bottom: 20px;
  }}
  .banner strong {{ font-size: 16px; margin-right: 8px; }}
  .banner ul {{ margin: 6px 0 0 18px; padding: 0; font-size: 13px; }}
  .grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 20px; }}
  .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-top: 14px; }}
  .card {{
    background: var(--surface); border: 1px solid var(--line);
    border-radius: 6px; padding: 14px 16px;
  }}
  .kpi-lbl {{ font-size: 11px; text-transform: uppercase; letter-spacing: .04em;
    color: var(--muted); }}
  .kpi-val {{ font-size: 22px; font-weight: 600; margin-top: 4px;
    font-variant-numeric: tabular-nums; }}
  .kpi-note {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  th, td {{ border-bottom: 1px solid var(--line); padding: 7px 8px; text-align: left; }}
  th {{ font-weight: 600; color: var(--muted); font-size: 11.5px; text-transform: uppercase; }}
  td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  td.row-lbl {{ font-weight: 600; }}
  .muted {{ color: var(--muted); font-size: 11px; }}
  @media (max-width: 800px) {{
    .grid {{ grid-template-columns: repeat(2, 1fr); }}
    .grid-2 {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>ShadowGate Executive Pilot Scorecard</h1>
      <div class="sub">B2B Invoice Dispute &amp; Warranty Claim Triage &middot;
        Model: <strong>{html.escape(model_label)}</strong> &middot;
        Cases: {suite["n_cases_matched"]}/{suite["n_cases_total"]}</div>
    </div>
    <div class="sub">Synthetic benchmark fixtures &middot; Not human-reviewed</div>
  </header>

  <section class="banner">
    <strong>GATE DECISION: {html.escape(headline_gate.status.value)}</strong>
    <span>(Dollar-gated + Clean SME vs Legacy v1 &middot; Day-30 drift:
      {html.escape(drift_day30.level.value)})</span>
    <ul>{gate_reasons_html}</ul>
  </section>

  <section class="grid">
    <div class="card">
      <div class="kpi-lbl">Net Savings vs Legacy / 1k</div>
      <div class="kpi-val">${clean_sc.savings_vs_legacy_per_1k.point:,.0f}</div>
      <div class="kpi-note">95% CI [${clean_sc.savings_vs_legacy_per_1k.low:,.0f},
        ${clean_sc.savings_vs_legacy_per_1k.high:,.0f}]</div>
    </div>
    <div class="card">
      <div class="kpi-lbl">3-Way Accuracy (Gated+SME)</div>
      <div class="kpi-val">{clean_sc.accuracy.point:.1%}</div>
      <div class="kpi-note">Wilson [{clean_sc.accuracy.low:.1%}, {clean_sc.accuracy.high:.1%}]
        &middot; Esc: {clean_sc.escalation_rate:.1%}</div>
    </div>
    <div class="card">
      <div class="kpi-lbl">Gate Disagreement (Raw Model)</div>
      <div class="kpi-val">{raw_acc_gate.status.value} vs {raw_dol_gate.status.value}</div>
      <div class="kpi-note">Accuracy-only vs Dollar-weighted (max loss
        ${raw_sc.max_loss_usd:,.0f})</div>
    </div>
    <div class="card">
      <div class="kpi-lbl">Day-30 Drift {_drift_badge(drift_day30.level)}</div>
      <div class="kpi-val">PSI {drift_day30.amount_psi:.3f}</div>
      <div class="kpi-note">KS {drift_day30.amount_ks:.3f} &middot;
        P90 ${drift_day30.amount_p90_baseline:,.0f} &rarr;
        ${drift_day30.amount_p90_current:,.0f}</div>
    </div>
  </section>

  <section class="card">
    <h3>Expected Cost per 1,000 Cases (Lower is Better)</h3>
    {svg_waterfall}
    <div class="sub">All-human baseline = $12,000/1k ($12/case). False auto-approval loses
      full claim value ($150&ndash;$8,000). False denial incurs $45 + 8% churn/rework.</div>
  </section>

  <div class="grid-2">
    {
        _matrix_table(
            "Confusion Matrix (Ground Truth vs Gated+SME)",
            clean_sc.confusion_matrix,
            "Truth \\ Pred",
        )
    }
    {
        _matrix_table(
            "Agreement Matrix (Legacy v1 vs Gated+SME)",
            clean_sc.agreement_with_legacy,
            "Legacy \\ Cand",
        )
    }
  </div>

  <h2>Slice-by-Slice Performance</h2>
  <div class="card">
    <table>
      <thead>
        <tr>
          <th>Slice</th><th>Pipeline</th><th>Accuracy [95% CI]</th>
          <th>Esc %</th><th>Mean Cost</th><th>Max Loss</th><th>Sav vs Leg /1k</th>
        </tr>
      </thead>
      <tbody>{"".join(slice_rows)}</tbody>
    </table>
  </div>

  <div class="grid-2">
    <section class="card">
      <h3>Distribution Drift Alerts (Day-1 &rarr; Day-30)</h3>
      <p class="sub">Day-15 drift: {_drift_badge(drift_day15.level)}
        (PSI {drift_day15.amount_psi:.3f}, KS {drift_day15.amount_ks:.3f})</p>
      <ul>{drift_alerts_html}</ul>
    </section>
    <section class="card">
      <h3>SME Flywheel Summary (Day-1 Golden Regression Gate)</h3>
      <table>
        <thead><tr><th>Mode</th><th>Overrides</th><th>Proposed</th>
          <th>Blocked</th><th>Harmful Missed</th></tr></thead>
        <tbody>
          <tr><td>Clean (0% noise)</td><td class="num">{fw_clean.n_overrides}</td>
            <td class="num">{fw_clean.n_patches_proposed}</td>
            <td class="num">{fw_clean.n_patches_blocked}</td>
            <td class="num">{fw_clean.n_harmful_missed}</td></tr>
          <tr><td>Noisy (15% noise)</td><td class="num">{fw_noisy.n_overrides}</td>
            <td class="num">{fw_noisy.n_patches_proposed}</td>
            <td class="num">{fw_noisy.n_patches_blocked}</td>
            <td class="num">{fw_noisy.n_harmful_missed}</td></tr>
        </tbody>
      </table>
    </section>
  </div>

  <h2>Regression Gate Patch Log</h2>
  <div class="card">
    <table>
      <thead><tr><th>Run</th><th>Patch</th><th>Guardrail Rule</th>
        <th>Decision</th><th>Day-1 &Delta;$</th><th>Note</th></tr></thead>
      <tbody>{patch_rows}</tbody>
    </table>
  </div>

  <h2>SME Override Triage Queue (Sample)</h2>
  <div class="card">
    <table>
      <thead><tr><th>ID</th><th>Case</th><th>Category</th>
        <th>Override</th><th>Type</th><th>Reason</th></tr></thead>
      <tbody>{override_rows}</tbody>
    </table>
  </div>
</div>
</body>
</html>
"""


def write_scorecard_html(suite: dict[str, object], out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_scorecard_html(suite), encoding="utf-8")
    return out_path
