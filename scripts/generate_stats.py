"""Fetch GitHub profile metrics and render the Opera Epiclese stats SVG."""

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

GRAPHQL_QUERY = """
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

PILLAR_SLOTS_LEFT = [
    (362, 107),
    (332, 119),
    (302, 131),
    (272, 143),
    (242, 155),
    (212, 167),
]

PILLAR_SLOTS_RIGHT = [
    (458, 107),
    (488, 119),
    (518, 131),
    (548, 143),
    (578, 155),
    (608, 167),
]

# Deterministic terrace positions inside the isometric courtyard diamond, clear of fountain and back rim.
BLUEBELL_SLOTS = [
    (258, 181), (286, 210), (336, 229), (408, 234), (472, 217), (518, 201),
    (544, 194), (312, 156), (484, 154), (376, 242), (452, 233), (274, 171),
    (306, 218), (354, 213), (424, 248), (496, 222), (562, 181), (344, 145),
    (510, 166), (322, 201), (392, 246), (438, 240), (532, 174), (296, 163),
    (350, 237), (464, 228), (548, 184), (244, 188), (272, 204), (364, 222),
    (414, 226), (486, 208), (506, 182), (576, 176), (328, 164), (364, 140),
    (462, 142), (496, 158), (296, 226), (342, 200), (440, 214), (528, 208),
    (398, 254), (264, 194),
]

NOTE_SLOTS = [
    (338, 118, True),
    (480, 122, True),
    (374, 102, False),
    (446, 104, False),
    (304, 134, True),
    (516, 136, False),
]

STAR_SLOTS = [
    (152, 108, 6.0),
    (668, 106, 6.0),
    (410, 68, 7.0),
    (244, 84, 4.7),
    (576, 84, 4.7),
    (120, 146, 4.4),
    (700, 144, 4.4),
    (292, 66, 4.2),
    (528, 66, 4.2),
]


@dataclasses.dataclass(frozen=True)
class ProfileStats:
    username: str
    public_repos: int
    total_contributions: int
    public_commits: int
    pull_requests: int
    stars: int
    best_streak: int
    current_streak: int
    peak_day: int
    languages: list[tuple[str, int, str]]
    last_28_days: list[int]


# Fetch raw user repository and contribution calendar JSON from GitHub GraphQL.
def fetch_github_stats(username: str, token: str) -> dict:
    body = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=body,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "opera-stats-generator",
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
    if not (payload.get("data") or {}).get("user"):
        raise RuntimeError(f"GitHub user not found: {username}")
    return payload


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


# Aggregate GraphQL response into normalized ProfileStats for rendering.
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
    public_commits = int(cc.get("totalCommitContributions") or 0)
    cal = cc.get("contributionCalendar") or {}
    total_contrib = int(cal.get("totalContributions") or 0)

    days = [int(d.get("contributionCount") or 0) for w in cal.get("weeks", []) for d in w.get("contributionDays", [])]
    best_streak, current_streak = _compute_streaks(days)
    peak_day = max(days) if days else 0
    tail = days[-28:]
    last_28_days = ([0] * max(0, 28 - len(tail))) + tail

    return ProfileStats(
        username=username,
        public_repos=len(repos),
        total_contributions=total_contrib,
        public_commits=public_commits,
        pull_requests=prs,
        stars=stars,
        best_streak=best_streak,
        current_streak=current_streak,
        peak_day=peak_day,
        languages=languages,
        last_28_days=last_28_days,
    )


# Render one 3D isometric marble column at base (cx, cy) with a language-tinted capital.
def _render_pillar(cx: int, cy: int, height: int, cap_color: str) -> str:
    top_y = cy - height
    plinth = f'<polygon points="{cx - 7},{cy - 2} {cx},{cy - 5} {cx + 7},{cy - 2} {cx},{cy + 1}" fill="#3d4a61"/>'
    left_face = f'<polygon points="{cx - 5},{top_y} {cx},{top_y + 2} {cx},{cy - 1} {cx - 5},{cy - 3}" fill="#3a465c"/>'
    right_face = f'<polygon points="{cx},{top_y + 2} {cx + 5},{top_y} {cx + 5},{cy - 3} {cx},{cy - 1}" fill="#2a3345"/>'
    cap = f'<polygon points="{cx - 6},{top_y - 3} {cx},{top_y - 6} {cx + 6},{top_y - 3} {cx},{top_y}" fill="{cap_color}"/>'
    return f'<g data-role="pillar">{plinth}{left_face}{right_face}{cap}</g>'


# Render one stemmed Lumidouce bluebell at (x, y) without blur filters.
def _render_bluebell(x: int, y: int, variant: int) -> str:
    stem = f'<line x1="{x}" y1="{y}" x2="{x}" y2="{y - 8}" stroke="#4c6b82" stroke-width="1.1"/>'
    if variant % 2 == 0:
        petals = (
            f'<circle cx="{x - 1.5}" cy="{y - 9}" r="1.7" fill="#7db0d8"/>'
            f'<circle cx="{x + 1.5}" cy="{y - 9}" r="1.7" fill="#a9cceb"/>'
            f'<circle cx="{x}" cy="{y - 11}" r="1.5" fill="#5b8fb9"/>'
        )
    else:
        petals = (
            f'<circle cx="{x - 1.4}" cy="{y - 9}" r="1.5" fill="#a9cceb"/>'
            f'<circle cx="{x + 1.4}" cy="{y - 9}" r="1.5" fill="#7db0d8"/>'
        )
    return f'<g data-role="bluebell">{stem}{petals}</g>'


# Render one flat-shaded musical note glyph for pull request activity.
def _render_note(x: int, y: int, beamed: bool) -> str:
    if beamed:
        return (
            f'<g data-role="note" fill="#a9cceb" stroke="#a9cceb">'
            f'<path d="M {x} {y} v -11 l 8 -2 v 10" fill="none" stroke-width="1.3"/>'
            f'<ellipse cx="{x - 2}" cy="{y}" rx="2.2" ry="1.6" stroke="none"/>'
            f'<ellipse cx="{x + 6}" cy="{y - 2}" rx="2.2" ry="1.6" stroke="none"/>'
            f'</g>'
        )
    return (
        f'<g data-role="note" fill="#a9cceb" stroke="#a9cceb">'
        f'<path d="M {x} {y} v -9" fill="none" stroke-width="1.2"/>'
        f'<ellipse cx="{x - 2}" cy="{y}" rx="2.0" ry="1.5" stroke="none"/>'
        f'</g>'
    )


# Render one crisp 4-point golden starlight crest at (x, y).
def _render_star(x: int, y: int, radius: float) -> str:
    inner = round(radius * 0.28, 2)
    pts = (
        f"{x},{y - radius} {x + inner},{y - inner} {x + radius},{y} "
        f"{x + inner},{y + inner} {x},{y + radius} {x - inner},{y + inner} "
        f"{x - radius},{y} {x - inner},{y - inner}"
    )
    return f'<g data-role="star"><polygon points="{pts}" fill="#e5c886"/></g>'


# Build the language colors assigned to the visible pillars in proportion to public repos.
def _pillar_colors(languages: list[tuple[str, int, str]], count: int) -> list[str]:
    if count <= 0:
        return []
    total = sum(c for _, c, _ in languages)
    if total <= 0:
        return ["#4f7da8"] * count

    colors: list[str] = []
    for _, lang_count, color in languages:
        share = max(1, round((lang_count / total) * count)) if lang_count > 0 else 0
        colors.extend([color] * share)
    if len(colors) < count:
        colors.extend([languages[0][2]] * (count - len(colors)))
    return colors[:count]


# Render the complete Option A2 Opera Epiclese matte editorial SVG string.
def render_opera_svg(stats: ProfileStats) -> str:
    safe_user = html.escape(stats.username)

    pillar_count = 0 if stats.public_repos <= 0 else min(12, max(2, round(stats.public_repos / 2)))
    left_n = math.ceil(pillar_count / 2)
    right_n = pillar_count - left_n
    chosen_slots = PILLAR_SLOTS_LEFT[:left_n] + PILLAR_SLOTS_RIGHT[:right_n]
    colors = _pillar_colors(stats.languages, len(chosen_slots))

    # Draw back-most center pillars first so nearer ones layer naturally in isometric order.
    pillars_sorted = sorted(zip(chosen_slots, colors), key=lambda item: item[0][1])
    pillars_svg = "\n  ".join(
        _render_pillar(cx, cy, 31 + (idx % 3) * 2, color)
        for idx, ((cx, cy), color) in enumerate(pillars_sorted)
    )

    energy = 0.0 if stats.total_contributions <= 0 else min(1.0, math.log1p(stats.total_contributions) / math.log1p(2500))
    outer_apex_y = round(124 - 24 * energy, 1)
    inner_apex_y = round(128 - 14 * energy, 1)
    plume_y = round(128 - 20 * energy, 1)

    if stats.total_contributions > 0:
        arcs_svg = (
            f'<g data-role="fountain-arc" data-apex-y="{outer_apex_y}" fill="none" stroke="#7db0d8" stroke-width="1.25" stroke-linecap="round">\n'
            f'    <path d="M 410 132 Q 394 {outer_apex_y} 378 174"/>\n'
            f'    <path d="M 410 132 Q 426 {outer_apex_y} 442 174"/>\n'
            f'    <path d="M 410 132 Q 400 {inner_apex_y} 395 149" stroke="#a9cceb"/>\n'
            f'    <path d="M 410 132 Q 420 {inner_apex_y} 425 149" stroke="#a9cceb"/>\n'
            f'    <line x1="410" y1="132" x2="410" y2="{plume_y}" stroke="#a9cceb" stroke-width="1.4"/>\n'
            f'  </g>'
        )
    else:
        arcs_svg = f'<g data-role="fountain-arc" data-apex-y="132.0"></g>'

    flower_count = 0 if stats.total_contributions <= 0 else min(len(BLUEBELL_SLOTS), max(3, round(4 + 40 * energy)))
    flowers_svg = "\n  ".join(_render_bluebell(x, y, idx) for idx, (x, y) in enumerate(BLUEBELL_SLOTS[:flower_count]))

    note_count = 0 if stats.pull_requests <= 0 else min(len(NOTE_SLOTS), max(1, round(stats.pull_requests / 8)))
    notes_svg = "\n  ".join(_render_note(x, y, beamed) for x, y, beamed in NOTE_SLOTS[:note_count])

    star_count = 0 if stats.stars <= 0 else min(len(STAR_SLOTS), max(1, round(stats.stars / 2)))
    stars_svg = "\n  ".join(_render_star(x, y, rad) for x, y, rad in STAR_SLOTS[:star_count])

    # Render flat 4px segmented language bar across width=366.
    bar_width = 366
    total_lang = sum(c for _, c, _ in stats.languages)
    if total_lang > 0:
        segments = []
        cursor_x = 28.0
        for idx, (lang_name, count, color) in enumerate(stats.languages):
            seg_w = (bar_width - (cursor_x - 28.0)) if idx == len(stats.languages) - 1 else round(bar_width * (count / total_lang), 1)
            rx_attr = ' rx="2"' if idx in (0, len(stats.languages) - 1) else ""
            segments.append(f'<rect x="{cursor_x:.1f}" y="372" width="{max(2.0, seg_w):.1f}" height="4"{rx_attr} fill="{color}"/>')
            cursor_x += seg_w
        lang_bar_svg = "\n  ".join(segments)
        lang_legend = html.escape(" · ".join(f"{name} {count}" for name, count, _ in stats.languages))
    else:
        lang_bar_svg = f'<rect x="28" y="372" width="{bar_width}" height="4" rx="2" fill="#2a3242"/>'
        lang_legend = "No public language data yet"

    # Render flat 28-day sparkline bars anchored along baseline y=378.
    spark_max = max(stats.last_28_days) if stats.last_28_days else 0
    spark_bars = []
    for idx, count in enumerate(stats.last_28_days):
        bx = 598 + idx * 7
        if spark_max > 0 and count > 0:
            ratio = count / spark_max
            bh = max(3, round(2 + 15 * ratio))
            by = 378 - bh
            if count == spark_max:
                spark_bars.append(f'<rect x="{bx}" y="{by}" width="4" height="{bh}" fill="#7db0d8"/>')
            else:
                op = round(0.32 + 0.58 * ratio, 2)
                spark_bars.append(f'<rect x="{bx}" y="{by}" width="4" height="{bh}" opacity="{op}"/>')
        else:
            spark_bars.append(f'<rect x="{bx}" y="376" width="4" height="2" opacity="0.2"/>')
    spark_svg = "\n    ".join(spark_bars)

    header_right = html.escape(f"{stats.public_commits:,} public commits · {stats.best_streak}d best streak")
    rhythm_caption = html.escape(f"28d rhythm · Peak {stats.peak_day}/d · Active {stats.current_streak}d")

    return f'''<svg viewBox="0 0 820 420" width="820" height="420" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Opera Epiclese GitHub stats for {safe_user}">
  <rect x="0.5" y="0.5" width="819" height="419" rx="12" fill="#181d27" stroke="#252c3b"/>

  <text x="28" y="38" fill="#e6edf3" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="20" font-weight="600">GitHub stats</text>
  <text x="28" y="56" fill="#8b949e" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="12">Opera Epiclese · {safe_user}</text>
  <text x="792" y="38" text-anchor="end" fill="#6e7681" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="11.5">{header_right}</text>

  <g fill="none" stroke="#283042" stroke-width="1">
    <path d="M 110 144 Q 195 74 280 114"/>
    <path d="M 540 114 Q 625 74 710 144"/>
    <path d="M 326 88 Q 410 42 494 88"/>
    <path d="M 344 92 Q 410 56 476 92" stroke-opacity="0.6"/>
  </g>

  <polygon points="186,178 410,268 410,278 186,188" fill="#252e3f"/>
  <polygon points="410,268 634,178 634,188 410,278" fill="#1b2230"/>
  <polygon points="410,88 634,178 410,268 186,178" fill="#313b4d" stroke="#3d495f" stroke-width="1"/>
  <polygon points="410,138 515,180 410,222 305,180" fill="#2a3446" stroke="#3c4961" stroke-width="0.9"/>

  <path d="M 248 192 C 308 184, 344 168, 410 176 C 476 184, 520 162, 576 164 L 592 172 C 526 174, 480 198, 410 189 C 342 181, 304 198, 266 204 Z" fill="#495264" opacity="0.65"/>

  {pillars_svg}

  <ellipse cx="410" cy="182" rx="54" ry="23" fill="#252e3e" stroke="#425169" stroke-width="1.2"/>
  <ellipse cx="410" cy="180" rx="46" ry="18" fill="#3d6588"/>
  <ellipse cx="410" cy="180" rx="34" ry="13" fill="none" stroke="#7db0d8" stroke-opacity="0.5" stroke-width="0.9"/>
  <polygon points="402,179 418,179 414,151 406,151" fill="#374357"/>
  <ellipse cx="410" cy="151" rx="20" ry="8" fill="#2a3548" stroke="#4f5f7a" stroke-width="1"/>
  <ellipse cx="410" cy="150" rx="14" ry="5.5" fill="#5b8fb9"/>
  <polygon points="407,149 413,149 411,132 409,132" fill="#4f5f7a"/>
  {arcs_svg}

  {flowers_svg}
  {notes_svg}
  {stars_svg}

  <line x1="28" y1="292" x2="792" y2="292" stroke="#2a3242" stroke-width="1"/>

  <g font-family="'Segoe UI', system-ui, -apple-system, sans-serif">
    <text x="32" y="324" fill="#e5c886" font-size="22" font-weight="600">{stats.public_repos:,}</text>
    <text x="32" y="343" fill="#8b949e" font-size="11.5">Public repos · pillars</text>

    <line x1="205" y1="306" x2="205" y2="348" stroke="#252d3d" stroke-width="1"/>
    <text x="225" y="324" fill="#e5c886" font-size="22" font-weight="600">{stats.total_contributions:,}</text>
    <text x="225" y="343" fill="#8b949e" font-size="11.5">Contributions · bluebells</text>

    <line x1="408" y1="306" x2="408" y2="348" stroke="#252d3d" stroke-width="1"/>
    <text x="428" y="324" fill="#e5c886" font-size="22" font-weight="600">{stats.pull_requests:,}</text>
    <text x="428" y="343" fill="#8b949e" font-size="11.5">Pull requests · notes</text>

    <line x1="600" y1="306" x2="600" y2="348" stroke="#252d3d" stroke-width="1"/>
    <text x="620" y="324" fill="#e5c886" font-size="22" font-weight="600">{stats.stars:,}</text>
    <text x="620" y="343" fill="#8b949e" font-size="11.5">Stars · starlight</text>
  </g>

  <line x1="28" y1="358" x2="792" y2="358" stroke="#202736" stroke-width="1"/>

  {lang_bar_svg}
  <text x="28" y="394" fill="#6e7681" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="11">{lang_legend}</text>

  <g fill="#5b8fb9">
    {spark_svg}
  </g>
  <text x="791" y="394" text-anchor="end" fill="#6e7681" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="11">{rhythm_caption}</text>
</svg>
'''


# Parse CLI flags and write the rendered Opera Epiclese SVG to disk.
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Opera Epiclese GitHub stats SVG")
    parser.add_argument("--username", default="Furina-star")
    parser.add_argument("--output", default="assets/opera-stats.svg")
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
    svg = render_opera_svg(stats)

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(svg, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
