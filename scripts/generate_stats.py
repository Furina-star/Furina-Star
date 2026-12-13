"""Fetch all-time GitHub profile metrics and render the flat 3-panel stats SVG."""

import argparse
import dataclasses
import html
import json
import math
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

BASE_GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false) {
      nodes {
        name
        isPrivate
        stargazerCount
        primaryLanguage {
          name
        }
      }
    }
    pullRequests(first: 1) {
      totalCount
    }
    contributionsCollection {
      contributionYears
      totalCommitContributions
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            contributionCount
            date
          }
        }
      }
    }
  }
}
"""

LANG_PALETTE = {
    "Python": "#4f7da8",
    "Rust": "#c4855c",
    "Web": "#5da3b8",
    "Other": "#5a6578",
}

WEB_LANGUAGES = {"TypeScript", "JavaScript", "HTML", "CSS"}
MONTH_ABBR = ("", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclasses.dataclass(frozen=True)
class ProfileStats:
    username: str
    public_repos: int
    all_time_contributions: int
    all_time_commits: int
    pull_requests: int
    stars: int
    best_streak: int
    current_streak: int
    peak_day: int
    active_days: int
    languages: list[tuple[str, int, str]]
    monthly_contributions: list[tuple[str, int]]


# Execute one GraphQL request against GitHub API and validate errors.
def _post_graphql(query: str, variables: dict, token: str) -> dict:
    body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=body,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "github-stats-generator",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL HTTP {exc.code}: {detail}") from exc

    if payload.get("errors"):
        raise RuntimeError(f"GitHub GraphQL error: {payload['errors']}")
    return payload


# Fetch base profile metrics plus every active year's contribution totals for all-time sums.
def fetch_github_stats(username: str, token: str) -> dict:
    base_payload = _post_graphql(BASE_GRAPHQL_QUERY, {"login": username}, token)
    user = (base_payload.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user not found: {username}")

    years = (user.get("contributionsCollection") or {}).get("contributionYears") or []
    yearly: dict[str, dict] = {}
    if years:
        aliases = []
        for year in years:
            y_int = int(year)
            aliases.append(
                f'y{y_int}: contributionsCollection(from: "{y_int}-01-01T00:00:00Z", '
                f'to: "{y_int}-12-31T23:59:59Z") {{ totalCommitContributions contributionCalendar {{ totalContributions }} }}'
            )
        yearly_query = "query($login: String!) { user(login: $login) { " + " ".join(aliases) + " } }"
        yearly_payload = _post_graphql(yearly_query, {"login": username}, token)
        yearly_user = (yearly_payload.get("data") or {}).get("user") or {}
        yearly = {k: v for k, v in yearly_user.items() if isinstance(v, dict)}

    user["yearlyContributions"] = yearly
    return base_payload


# Compute best and active daily contribution streaks (tolerates 0 today if yesterday was active).
def _compute_streaks(days: list[int]) -> tuple[int, int]:
    best = 0
    run = 0
    for count in days:
        if count > 0:
            run += 1
            if run > best:
                best = run
        else:
            run = 0

    current = 0
    if days:
        idx = len(days) - 1
        if days[idx] == 0 and idx >= 1 and days[idx - 1] > 0:
            idx -= 1
        while idx >= 0 and days[idx] > 0:
            current += 1
            idx -= 1
    return best, current


# Aggregate daily calendar entries into the latest 12 chronological month buckets.
def _aggregate_monthly_contributions(day_entries: list[tuple[str, int]]) -> list[tuple[str, int]]:
    totals: dict[tuple[int, int], int] = {}
    for date_str, count in day_entries:
        if len(date_str) < 7 or date_str[4] != "-":
            continue
        try:
            year = int(date_str[:4])
            month = int(date_str[5:7])
        except ValueError:
            continue
        if not 1 <= month <= 12:
            continue
        key = (year, month)
        totals[key] = totals.get(key, 0) + count

    if not totals:
        return [(MONTH_ABBR[m], 0) for m in range(1, 13)]

    keys = sorted(totals)[-12:]
    while len(keys) < 12:
        year, month = keys[0]
        month -= 1
        if month == 0:
            month = 12
            year -= 1
        keys.insert(0, (year, month))

    return [(MONTH_ABBR[month], totals.get((year, month), 0)) for year, month in keys]


# Compute an even, clean Y-axis ceiling >= peak for crisp mid-line division.
def _nice_axis_max(peak: int) -> int:
    if peak < 10:
        return 10
    scale = 10 ** int(math.floor(math.log10(peak)))
    step = max(2, scale // 5)
    return int(math.ceil(peak / step) * step)


# Allocate integer percentages summing to 100 using largest-remainder rounding.
def _largest_remainder_percents(counts: list[int]) -> list[int]:
    total = sum(counts)
    if total <= 0:
        return [0] * len(counts)
    exact = [(c * 100.0) / total for c in counts]
    floors = [int(x) for x in exact]
    remainder = 100 - sum(floors)
    order = sorted(range(len(counts)), key=lambda i: (exact[i] - floors[i], counts[i]), reverse=True)
    for idx in order[:remainder]:
        floors[idx] += 1
    return floors


# Aggregate GraphQL payload into normalized all-time ProfileStats.
def parse_graphql_payload(payload: dict, username: str) -> ProfileStats:
    user = (payload.get("data") or payload).get("user")
    if not user:
        raise RuntimeError(f"Missing user payload for {username}")

    repos = [r for r in (user.get("repositories") or {}).get("nodes", []) if not r.get("isPrivate")]
    stars = sum(int(r.get("stargazerCount") or 0) for r in repos)

    grouped: dict[str, int] = {}
    for repo in repos:
        lang_obj = repo.get("primaryLanguage")
        lang_name = lang_obj.get("name") if lang_obj else None
        if not lang_name:
            continue
        if lang_name in ("Python", "Rust"):
            bucket = lang_name
        elif lang_name in WEB_LANGUAGES:
            bucket = "Web"
        else:
            bucket = "Other"
        grouped[bucket] = grouped.get(bucket, 0) + 1

    named = sorted([(k, v) for k, v in grouped.items() if k != "Other" and v > 0], key=lambda item: (-item[1], item[0]))
    if grouped.get("Other", 0) > 0:
        named.append(("Other", grouped["Other"]))
    languages = [(name, count, LANG_PALETTE[name]) for name, count in named]

    prs = int((user.get("pullRequests") or {}).get("totalCount") or 0)
    cc = user.get("contributionsCollection") or {}
    cal = cc.get("contributionCalendar") or {}

    # Sum yearly contributions when available; otherwise fall back to rolling 1-year window.
    yearly = user.get("yearlyContributions")
    if isinstance(yearly, dict) and yearly:
        yearly_items = [v for v in yearly.values() if isinstance(v, dict)]
    elif isinstance(yearly, list) and yearly:
        yearly_items = [v for v in yearly if isinstance(v, dict)]
    else:
        yearly_items = []

    if yearly_items:
        all_time_commits = sum(int(item.get("totalCommitContributions") or 0) for item in yearly_items)
        all_time_contribs = sum(int((item.get("contributionCalendar") or {}).get("totalContributions") or 0) for item in yearly_items)
    else:
        all_time_commits = int(cc.get("totalCommitContributions") or 0)
        all_time_contribs = int(cal.get("totalContributions") or 0)

    day_entries = [
        (str(d.get("date") or ""), int(d.get("contributionCount") or 0))
        for w in cal.get("weeks", [])
        for d in w.get("contributionDays", [])
    ]
    day_counts = [count for _, count in day_entries]
    best_streak, current_streak = _compute_streaks(day_counts)
    peak_day = max(day_counts) if day_counts else 0
    active_days = sum(1 for count in day_counts if count > 0)
    monthly_contributions = _aggregate_monthly_contributions(day_entries)

    return ProfileStats(
        username=username,
        public_repos=len(repos),
        all_time_contributions=all_time_contribs,
        all_time_commits=all_time_commits,
        pull_requests=prs,
        stars=stars,
        best_streak=best_streak,
        current_streak=current_streak,
        peak_day=peak_day,
        active_days=active_days,
        languages=languages,
        monthly_contributions=monthly_contributions,
    )


# Render the 12-month flat area chart, dots, and axis labels inside Panel 1.
def _render_activity_panel(stats: ProfileStats) -> str:
    months = stats.monthly_contributions
    max_month = max((val for _, val in months), default=0)
    axis_max = _nice_axis_max(max_month)
    axis_mid = axis_max // 2

    x_start, x_end = 52.0, 796.0
    y_top, y_base = 54.0, 138.0
    span_x = (x_end - x_start) / max(1, len(months) - 1)

    points: list[tuple[float, float, str, int]] = []
    for idx, (label, val) in enumerate(months):
        x = x_start + idx * span_x
        y = y_base - (val / axis_max) * (y_base - y_top)
        points.append((round(x, 1), round(y, 1), label, val))

    # Horizontal-tangent cubic curves keep flat zero runs from dipping below the baseline.
    dx = 26.0
    segments = [f"M {points[0][0]} {points[0][1]}"]
    for i in range(1, len(points)):
        x0, y0, _, _ = points[i - 1]
        x1, y1, _, _ = points[i]
        segments.append(f"C {x0 + dx:.1f} {y0:.1f}, {x1 - dx:.1f} {y1:.1f}, {x1:.1f} {y1:.1f}")
    line_path = " ".join(segments)
    area_path = f"{line_path} L {points[-1][0]} {y_base:.0f} L {points[0][0]} {y_base:.0f} Z"

    peak_idx = max(range(len(points)), key=lambda i: points[i][3]) if max_month > 0 else -1
    dots_svg: list[str] = []
    labels_svg: list[str] = []
    for idx, (x, y, label, val) in enumerate(points):
        if idx == peak_idx:
            dots_svg.append(f'<circle cx="{x}" cy="{y}" r="3.5" fill="#e5c886"/>')
            peak_y = max(44.0, y - 9.0)
            dots_svg.append(
                f'<text x="{x}" y="{peak_y:.1f}" text-anchor="middle" fill="#e5c886" '
                f'font-family="\'Segoe UI\', system-ui, -apple-system, sans-serif" font-size="10" font-weight="600">{val:,}</text>'
            )
            labels_svg.append(f'<text x="{x}" y="155" fill="#e6edf3">{html.escape(label)}</text>')
        elif val > 0:
            dots_svg.append(f'<circle cx="{x}" cy="{y}" r="2.5" fill="#5da3b8"/>')
            labels_svg.append(f'<text x="{x}" y="155">{html.escape(label)}</text>')
        else:
            dots_svg.append(f'<circle cx="{x}" cy="{y}" r="2" fill="#3a4559"/>')
            labels_svg.append(f'<text x="{x}" y="155">{html.escape(label)}</text>')

    header_left = html.escape(f"· {stats.all_time_contributions:,} all-time")
    header_right = html.escape(
        f"{stats.all_time_commits:,} commits · Peak {stats.peak_day:,}/d · {stats.active_days} active days"
    )

    return f'''  <rect x="0" y="0" width="820" height="168" rx="10" fill="#181d27"/>
  <text x="22" y="28" fill="#e6edf3" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="14" font-weight="600">Activity</text>
  <text x="78" y="28" fill="#8b949e" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="12.5">{header_left}</text>
  <text x="798" y="28" text-anchor="end" fill="#8b949e" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="11.5">{header_right}</text>

  <line x1="50" y1="54" x2="796" y2="54" stroke="#222a3a" stroke-dasharray="3 4"/>
  <line x1="50" y1="96" x2="796" y2="96" stroke="#222a3a" stroke-dasharray="3 4"/>
  <line x1="50" y1="138" x2="796" y2="138" stroke="#252d3c"/>
  <g fill="#6e7681" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="10" text-anchor="end">
    <text x="42" y="57">{axis_max:,}</text>
    <text x="42" y="99">{axis_mid:,}</text>
    <text x="42" y="141">0</text>
  </g>

  <path d="{area_path}" fill="#4f7da8" fill-opacity="0.14"/>
  <path d="{line_path}" fill="none" stroke="#5da3b8" stroke-width="2" stroke-linecap="round"/>

  <g>
    {" ".join(dots_svg)}
  </g>
  <g fill="#6e7681" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="10.5" text-anchor="middle">
    {" ".join(labels_svg)}
  </g>'''


# Render the borderless 2x2 KPI tiles and streak footer inside Panel 2.
def _render_overview_panel(stats: ProfileStats) -> str:
    tiles = [
        (18, 216, f"{stats.public_repos:,}", "Public Repos", "#e6edf3"),
        (206, 216, f"{stats.pull_requests:,}", "Pull Requests", "#e6edf3"),
        (18, 268, f"{stats.stars:,}", "Stars", "#e6edf3"),
        (206, 268, f"{stats.best_streak}d", "Best Streak", "#e5c886"),
    ]
    tiles_svg: list[str] = []
    for tx, ty, val_text, label_text, val_color in tiles:
        label_x = tx + 14 + max(36, len(val_text) * 11 + 10)
        tiles_svg.append(
            f'    <rect x="{tx}" y="{ty}" width="180" height="44" rx="8" fill="#121720"/>\n'
            f'    <text x="{tx + 14}" y="{ty + 27}" fill="{val_color}" font-size="18" font-weight="700">{html.escape(val_text)}</text>\n'
            f'    <text x="{label_x}" y="{ty + 26}" fill="#8b949e" font-size="11.5">{html.escape(label_text)}</text>'
        )

    footer = html.escape(f"Current streak: {stats.current_streak}d · All-time commits: {stats.all_time_commits:,}")
    return f'''  <rect x="0" y="180" width="404" height="160" rx="10" fill="#181d27"/>
  <text x="20" y="205" fill="#e6edf3" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="13.5" font-weight="600">Overview &amp; Streaks</text>
  <g font-family="'Segoe UI', system-ui, -apple-system, sans-serif">
{chr(10).join(tiles_svg)}
  </g>
  <text x="20" y="328" fill="#6e7681" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="11">{footer}</text>'''


# Render the flat language donut and percentage legend inside Panel 3.
def _render_languages_panel(stats: ProfileStats) -> str:
    total_repos = sum(count for _, count, _ in stats.languages)
    radius = 38.0
    circ = 2.0 * math.pi * radius

    arcs_svg = ['    <circle cx="492" cy="272" r="38" stroke="#121720"/>']
    legend_svg: list[str] = []

    if total_repos > 0:
        counts = [count for _, count, _ in stats.languages]
        percents = _largest_remainder_percents(counts)
        offset = 0.0
        for idx, ((name, count, color), pct) in enumerate(zip(stats.languages, percents)):
            seg_total = (count / total_repos) * circ
            if len(stats.languages) == 1:
                dash = circ
            else:
                dash = max(1.0, seg_total - 2.0)
            arcs_svg.append(
                f'    <circle cx="492" cy="272" r="38" stroke="{color}" '
                f'stroke-dasharray="{dash:.2f} {circ:.2f}" stroke-dashoffset="{-offset:.2f}"/>'
            )
            offset += seg_total

            ly = 234 + idx * 25
            legend_svg.append(
                f'    <circle cx="576" cy="{ly}" r="4.5" fill="{color}"/>\n'
                f'    <text x="590" y="{ly + 4}" fill="#e6edf3">{html.escape(name)}</text>\n'
                f'    <text x="796" y="{ly + 4}" text-anchor="end" fill="#8b949e">{count} · {pct}%</text>'
            )
    else:
        legend_svg.append('    <text x="576" y="276" fill="#6e7681">No public repos yet</text>')

    return f'''  <rect x="416" y="180" width="404" height="160" rx="10" fill="#181d27"/>
  <text x="436" y="205" fill="#e6edf3" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="13.5" font-weight="600">Top Languages</text>
  <text x="798" y="205" text-anchor="end" fill="#6e7681" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="11">by repo</text>

  <g transform="rotate(-90 492 272)" fill="none" stroke-width="13">
{chr(10).join(arcs_svg)}
  </g>
  <text x="492" y="271" text-anchor="middle" fill="#e6edf3" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="17" font-weight="700">{total_repos:,}</text>
  <text x="492" y="285" text-anchor="middle" fill="#8b949e" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="10">repos</text>

  <g font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="12">
{chr(10).join(legend_svg)}
  </g>'''


# Render the complete borderless, flat 3-panel Option A1 SVG document.
def render_stats_svg(stats: ProfileStats) -> str:
    label = html.escape(f"GitHub Statistics · {stats.username}")
    return f'''<svg viewBox="0 0 820 340" width="820" height="340" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{label}">
{_render_activity_panel(stats)}

{_render_overview_panel(stats)}

{_render_languages_panel(stats)}
</svg>
'''


# Parse CLI flags and write the rendered 3-panel stats SVG to disk.
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate flat 3-panel GitHub stats SVG")
    parser.add_argument("--username", default="Furina-star")
    parser.add_argument("--output", default="assets/github-stats.svg")
    parser.add_argument("--fixture", default=None, help="Optional path to saved GraphQL JSON payload")
    args = parser.parse_args(argv)

    if args.fixture:
        payload = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
    else:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not token:
            print("GITHUB_TOKEN or --fixture is required.", file=sys.stderr)
            return 1
        payload = fetch_github_stats(args.username, token)

    stats = parse_graphql_payload(payload, args.username)
    svg = render_stats_svg(stats)

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(svg, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
