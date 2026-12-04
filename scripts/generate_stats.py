"""Fetch all-time GitHub profile metrics and render the 5-Act Opera Epiclese stats SVG."""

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

NOTE_SLOTS = [
    (338, 128, True),
    (482, 130, True),
    (372, 108, False),
    (448, 110, False),
    (296, 146, True),
    (524, 148, False),
    (254, 162, False),
    (566, 162, True),
    (356, 92, True),
    (464, 94, False),
]

STAR_SLOTS = [
    (132, 110, 6.0),
    (688, 110, 6.0),
    (410, 68, 7.0),
    (220, 86, 4.8),
    (600, 86, 4.8),
    (100, 148, 4.4),
    (720, 148, 4.4),
    (275, 64, 4.2),
    (545, 64, 4.2),
    (176, 132, 3.8),
    (644, 132, 3.8),
    (344, 54, 4.0),
    (476, 54, 4.0),
    (74, 118, 3.6),
    (746, 118, 3.6),
]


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
    languages: list[tuple[str, int, str]]
    last_28_days: list[int]


# Project normalized courtyard coordinates (u, v in [0, 1]) onto the 660px-wide isometric diamond.
def iso(u: float, v: float) -> tuple[float, float]:
    return (410.0 + 330.0 * (u - v), 102.0 + 98.0 * (u + v))


# Generate 165 deterministic, well-spaced terrace positions strictly inside the courtyard diamond.
def _build_bluebell_slots() -> list[tuple[float, float, int]]:
    slots: list[tuple[float, float, int]] = []

    def halton(idx: int, base: int) -> float:
        factor = 1.0
        result = 0.0
        n = idx
        while n > 0:
            factor /= base
            result += factor * (n % base)
            n //= base
        return result

    idx = 1
    while len(slots) < 165 and idx < 4000:
        u = 0.07 + 0.86 * halton(idx, 2)
        v = 0.07 + 0.86 * halton(idx, 3)
        idx += 1

        # Keep clear of back colonnade rim, center terrace, curved promenade, and wing pools.
        if u < 0.14 or v < 0.14 or u > 0.89 or v > 0.89:
            continue
        if 0.32 <= u <= 0.68 and 0.32 <= v <= 0.68:
            continue
        if abs((u + v) - 1.0) < 0.115:
            continue
        if 0.15 <= u <= 0.37 and 0.60 <= v <= 0.84:
            continue
        if 0.60 <= u <= 0.84 and 0.15 <= v <= 0.37:
            continue

        x, y = iso(u, v)
        if any((x - sx) ** 2 + (y - sy) ** 2 < 81.0 for sx, sy, _ in slots):
            continue
        slots.append((round(x, 1), round(y, 1), idx))
    return slots


BLUEBELL_SLOTS = _build_bluebell_slots()


# Execute one GraphQL request against GitHub API and validate errors.
def _post_graphql(query: str, variables: dict, token: str) -> dict:
    body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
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

    days = [int(d.get("contributionCount") or 0) for w in cal.get("weeks", []) for d in w.get("contributionDays", [])]
    best_streak, current_streak = _compute_streaks(days)
    peak_day = max(days) if days else 0
    tail = days[-28:]
    last_28_days = ([0] * max(0, 28 - len(tail))) + tail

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
        languages=languages,
        last_28_days=last_28_days,
    )


# Map all-time contribution count to one of the 5 Opera Epiclese Acts.
def determine_act(all_time_contributions: int) -> tuple[int, str]:
    if all_time_contributions < 250:
        return (1, "Act I — Prologue")
    if all_time_contributions < 1000:
        return (2, "Act II — Overture")
    if all_time_contributions < 2500:
        return (3, "Act III — Interlude")
    if all_time_contributions < 6000:
        return (4, "Act IV — Crescendo")
    return (5, "Act V — Grand Finale")


# Render one 3D isometric marble column at base (cx, cy) with optional gold Act V finial.
def _render_pillar(cx: float, cy: float, height: float, cap_color: str, gilded: bool) -> str:
    top_y = cy - height
    plinth = f'<polygon points="{cx - 8:.1f},{cy - 2:.1f} {cx:.1f},{cy - 5:.1f} {cx + 8:.1f},{cy - 2:.1f} {cx:.1f},{cy + 1:.1f}" fill="#3d4a61"/>'
    left_face = f'<polygon points="{cx - 5.5:.1f},{top_y:.1f} {cx:.1f},{top_y + 2.2:.1f} {cx:.1f},{cy - 1:.1f} {cx - 5.5:.1f},{cy - 3.2:.1f}" fill="#3b475e"/>'
    right_face = f'<polygon points="{cx:.1f},{top_y + 2.2:.1f} {cx + 5.5:.1f},{top_y:.1f} {cx + 5.5:.1f},{cy - 3.2:.1f} {cx:.1f},{cy - 1:.1f}" fill="#293244"/>'
    cap = f'<polygon points="{cx - 6.5:.1f},{top_y - 3:.1f} {cx:.1f},{top_y - 6:.1f} {cx + 6.5:.1f},{top_y - 3:.1f} {cx:.1f},{top_y:.1f}" fill="{cap_color}"/>'
    finial = ""
    if gilded:
        finial = f'<polygon points="{cx:.1f},{top_y - 10:.1f} {cx + 2.2:.1f},{top_y - 6:.1f} {cx:.1f},{top_y - 4.5:.1f} {cx - 2.2:.1f},{top_y - 6:.1f}" fill="#e5c886"/>'
    return f'<g data-role="pillar">{plinth}{left_face}{right_face}{cap}{finial}</g>'


# Render one crisp stemmed Lumidouce bluebell at (x, y) without blur filters.
def _render_bluebell(x: float, y: float, variant: int, allow_gold_tip: bool) -> str:
    stem = f'<line x1="{x}" y1="{y}" x2="{x}" y2="{y - 10:.1f}" stroke="#4c6b82" stroke-width="1.25"/>'
    tip_color = "#e5c886" if (allow_gold_tip and variant % 13 == 0) else "#5b8fb9"
    if variant % 2 == 0:
        petals = (
            f'<circle cx="{x - 2.0:.1f}" cy="{y - 10.8:.1f}" r="2.1" fill="#7db0d8"/>'
            f'<circle cx="{x + 2.0:.1f}" cy="{y - 10.8:.1f}" r="2.1" fill="#a9cceb"/>'
            f'<circle cx="{x}" cy="{y - 13.0:.1f}" r="1.9" fill="{tip_color}"/>'
        )
    else:
        petals = (
            f'<circle cx="{x - 1.8:.1f}" cy="{y - 10.6:.1f}" r="1.9" fill="#a9cceb"/>'
            f'<circle cx="{x + 1.8:.1f}" cy="{y - 10.6:.1f}" r="1.9" fill="#7db0d8"/>'
            f'<circle cx="{x}" cy="{y - 12.6:.1f}" r="1.5" fill="{tip_color}"/>'
        )
    return f'<g data-role="bluebell">{stem}{petals}</g>'


# Render one flat-shaded musical note glyph for pull request activity.
def _render_note(x: float, y: float, beamed: bool) -> str:
    if beamed:
        return (
            f'<g data-role="note" fill="#a9cceb" stroke="#a9cceb">'
            f'<path d="M {x} {y} v -12 l 9 -2.2 v 11" fill="none" stroke-width="1.4"/>'
            f'<ellipse cx="{x - 2.2}" cy="{y}" rx="2.4" ry="1.7" stroke="none"/>'
            f'<ellipse cx="{x + 6.8}" cy="{y - 2.2}" rx="2.4" ry="1.7" stroke="none"/>'
            f'</g>'
        )
    return (
        f'<g data-role="note" fill="#a9cceb" stroke="#a9cceb">'
        f'<path d="M {x} {y} v -10" fill="none" stroke-width="1.3"/>'
        f'<ellipse cx="{x - 2.1}" cy="{y}" rx="2.2" ry="1.6" stroke="none"/>'
        f'</g>'
    )


# Render one crisp 4-point golden starlight crest at (x, y).
def _render_star(x: float, y: float, radius: float) -> str:
    inner = round(radius * 0.28, 2)
    pts = (
        f"{x},{y - radius} {x + inner},{y - inner} {x + radius},{y} "
        f"{x + inner},{y + inner} {x},{y + radius} {x - inner},{y + inner} "
        f"{x - radius},{y} {x - inner},{y - inner}"
    )
    return f'<g data-role="star"><polygon points="{pts}" fill="#e5c886"/></g>'


# Assign language colors proportionally across visible courtyard pillars.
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


# Render skyline silhouettes and Opera landmarks unlocked across Acts III-V.
def _render_skyline(act: int) -> str:
    lines = [
        '<path d="M 90 156 Q 190 88 290 124" fill="none" stroke="#283042" stroke-width="1"/>',
        '<path d="M 530 124 Q 630 88 730 156" fill="none" stroke="#283042" stroke-width="1"/>',
    ]
    if act >= 3:
        lines.append('<path d="M 318 96 Q 410 46 502 96" fill="none" stroke="#2f3a50" stroke-width="1.1"/>')
    if act >= 4:
        lines.append(
            '<g data-role="proscenium">'
            '<path d="M 326 116 C 326 52, 494 52, 494 116" fill="none" stroke="#3b4963" stroke-width="2.2"/>'
            '<path d="M 336 116 C 336 62, 484 62, 484 116" fill="none" stroke="#4c5d7d" stroke-width="1.1"/>'
            '<line x1="322" y1="116" x2="342" y2="116" stroke="#3b4963" stroke-width="2"/>'
            '<line x1="478" y1="116" x2="498" y2="116" stroke="#3b4963" stroke-width="2"/>'
            '</g>'
        )
    if act >= 5:
        lines.append(
            '<g data-role="opera-dome">'
            '<path d="M 358 68 C 358 26, 462 26, 462 68" fill="#202838" stroke="#4f6080" stroke-width="1.3"/>'
            '<line x1="410" y1="36" x2="410" y2="20" stroke="#e5c886" stroke-width="1.4"/>'
            '<polygon points="410,14 414,20 410,24 406,20" fill="#e5c886"/>'
            '<line x1="312" y1="114" x2="312" y2="76" stroke="#3d4c66" stroke-width="1.4"/>'
            '<polygon points="312,68 315,76 309,76" fill="#4f6080"/>'
            '<line x1="508" y1="114" x2="508" y2="76" stroke="#3d4c66" stroke-width="1.4"/>'
            '<polygon points="508,68 511,76 505,76" fill="#4f6080"/>'
            '</g>'
        )
    return "\n  ".join(lines)


# Render Act-specific courtyard architecture (promenade, balustrade, reflecting pools, lecterns).
def _render_courtyard_extras(act: int) -> str:
    extras: list[str] = []
    if act >= 2:
        extras.append(
            '<path d="M 152 214 C 245 204, 312 184, 410 194 C 508 204, 578 182, 668 184 '
            'L 686 194 C 588 196, 514 220, 410 210 C 308 200, 244 218, 174 228 Z" fill="#495264" opacity="0.62"/>'
        )
        t_top, t_right, t_bot, t_left = iso(0.32, 0.32), iso(0.68, 0.32), iso(0.68, 0.68), iso(0.32, 0.68)
        extras.append(
            f'<polygon points="{t_top[0]},{t_top[1]} {t_right[0]},{t_right[1]} {t_bot[0]},{t_bot[1]} {t_left[0]},{t_left[1]}" '
            f'fill="#283142" stroke="#3d4a62" stroke-width="0.9"/>'
        )
    if act >= 3:
        b_l, b_c, b_r = iso(0.06, 0.62), iso(0.06, 0.06), iso(0.62, 0.06)
        obelisks = []
        for ou, ov in [(0.05, 0.90), (0.90, 0.05)]:
            ox, oy = iso(ou, ov)
            obelisks.append(f'<polygon points="{ox - 4},{oy} {ox},{oy - 18} {ox + 4},{oy} {ox},{oy + 2}" fill="#3c495e"/>')
        extras.append(
            f'<g data-role="balustrade">'
            f'<polyline points="{b_l[0]},{b_l[1]} {b_c[0]},{b_c[1]} {b_r[0]},{b_r[1]}" fill="none" stroke="#45536b" stroke-width="2.2"/>'
            f'{"".join(obelisks)}</g>'
        )
    if act >= 4:
        for u0, u1, v0, v1 in [(0.16, 0.35, 0.62, 0.82), (0.62, 0.82, 0.16, 0.35)]:
            q1, q2, q3, q4 = iso(u0, v0), iso(u1, v0), iso(u1, v1), iso(u0, v1)
            ripple = ""
            if act >= 5:
                mx, my = iso((u0 + u1) / 2, (v0 + v1) / 2)
                ripple = f'<ellipse cx="{mx:.1f}" cy="{my:.1f}" rx="18" ry="6" fill="none" stroke="#a9cceb" stroke-opacity="0.45" stroke-width="0.8"/>'
            extras.append(
                f'<g data-role="reflecting-pool">'
                f'<polygon points="{q1[0]:.1f},{q1[1]:.1f} {q2[0]:.1f},{q2[1]:.1f} {q3[0]:.1f},{q3[1]:.1f} {q4[0]:.1f},{q4[1]:.1f}" '
                f'fill="#355a7a" stroke="#5b8fb9" stroke-width="0.9"/>{ripple}</g>'
            )
        for lu, lv in [(0.26, 0.48), (0.48, 0.26)]:
            lx, ly = iso(lu, lv)
            extras.append(
                f'<rect x="{lx - 2:.1f}" y="{ly - 10:.1f}" width="4" height="10" fill="#46546b"/>'
                f'<polygon points="{lx - 5:.1f},{ly - 11:.1f} {lx + 5:.1f},{ly - 13:.1f} {lx + 5:.1f},{ly - 9:.1f} {lx - 5:.1f},{ly - 7:.1f}" fill="#e5c886" opacity="0.85"/>'
            )
    return "\n  ".join(extras)


# Render the tiered Fontaine fountain scaled by Act and contribution momentum.
def _render_fountain(act: int, all_time_contributions: int) -> str:
    parts = [
        '<ellipse cx="410" cy="200" rx="64" ry="26" fill="#252e3e" stroke="#425169" stroke-width="1.2"/>',
        '<ellipse cx="410" cy="198" rx="55" ry="21" fill="#3d6588"/>',
        '<ellipse cx="410" cy="198" rx="40" ry="15" fill="none" stroke="#7db0d8" stroke-opacity="0.5" stroke-width="0.9"/>',
    ]
    if all_time_contributions <= 0:
        parts.append('<polygon points="404,196 416,196 412,174 408,174" fill="#374357"/>')
        parts.append('<g data-role="fountain-arc" data-apex-y="174.0"></g>')
        return "\n  ".join(parts)

    energy = min(1.0, math.log1p(all_time_contributions) / math.log1p(7000))
    if act == 1:
        apex_y = round(164.0 - 12.0 * energy, 1)
        parts.append('<polygon points="404,196 416,196 412,174 408,174" fill="#374357"/>')
        parts.append(
            f'<g data-role="fountain-arc" data-apex-y="{apex_y}" fill="none" stroke="#7db0d8" stroke-width="1.2" stroke-linecap="round">'
            f'<path d="M 410 174 Q 396 {apex_y} 384 194"/><path d="M 410 174 Q 424 {apex_y} 436 194"/>'
            f'</g>'
        )
    elif act in (2, 3):
        apex_y = round(128.0 - 20.0 * energy, 1)
        parts.extend([
            '<polygon points="402,196 418,196 414,166 406,166" fill="#374357"/>',
            '<ellipse cx="410" cy="166" rx="22" ry="8.5" fill="#2a3548" stroke="#4f5f7a" stroke-width="1"/>',
            '<ellipse cx="410" cy="165" rx="16" ry="6" fill="#5b8fb9"/>',
            '<polygon points="407,164 413,164 411,144 409,144" fill="#4f5f7a"/>',
            f'<g data-role="fountain-arc" data-apex-y="{apex_y}" fill="none" stroke="#7db0d8" stroke-width="1.3" stroke-linecap="round">'
            f'<path d="M 410 144 Q 392 {apex_y} 374 192"/><path d="M 410 144 Q 428 {apex_y} 446 192"/>'
            f'<path d="M 410 144 Q 400 {apex_y + 14:.1f} 394 164" stroke="#a9cceb"/>'
            f'<path d="M 410 144 Q 420 {apex_y + 14:.1f} 426 164" stroke="#a9cceb"/>'
            f'<line x1="410" y1="144" x2="410" y2="{apex_y + 8:.1f}" stroke="#a9cceb"/>'
            f'</g>',
        ])
    else:
        apex_y = round(106.0 - 18.0 * energy, 1)
        parts.extend([
            '<polygon points="400,196 420,196 415,164 405,164" fill="#374357"/>',
            '<ellipse cx="410" cy="164" rx="24" ry="9" fill="#2a3548" stroke="#4f5f7a" stroke-width="1"/>',
            '<ellipse cx="410" cy="163" rx="18" ry="6.5" fill="#5b8fb9"/>',
            '<polygon points="406,162 414,162 412,142 408,142" fill="#3d4a61"/>',
            '<ellipse cx="410" cy="142" rx="13" ry="5" fill="#2a3548" stroke="#607394" stroke-width="0.9"/>',
            '<ellipse cx="410" cy="141" rx="9" ry="3.5" fill="#7db0d8"/>',
            '<polygon points="408,140 412,140 411,126 409,126" fill="#4f5f7a"/>',
            f'<g data-role="fountain-arc" data-apex-y="{apex_y}" fill="none" stroke="#7db0d8" stroke-width="1.35" stroke-linecap="round">'
            f'<path d="M 410 126 Q 382 {apex_y} 364 192"/><path d="M 410 126 Q 438 {apex_y} 456 192"/>'
            f'<path d="M 410 126 Q 394 {apex_y + 10:.1f} 390 162" stroke="#a9cceb"/>'
            f'<path d="M 410 126 Q 426 {apex_y + 10:.1f} 430 162" stroke="#a9cceb"/>'
            f'<line x1="410" y1="126" x2="410" y2="{apex_y + 4:.1f}" stroke="#a9cceb"/>'
            f'</g>',
        ])
    return "\n  ".join(parts)


# Render the complete 5-Act Opera Epiclese matte editorial SVG string.
def render_opera_svg(stats: ProfileStats) -> str:
    safe_user = html.escape(stats.username)
    act, act_name = determine_act(stats.all_time_contributions)

    pillar_count = 0 if stats.public_repos <= 0 else min(16, max(2, 2 * round(1.18 * math.sqrt(stats.public_repos))))
    half = pillar_count // 2
    slots: list[tuple[float, float]] = []
    for i in range(half):
        t = 0.14 + (0.64 * i / max(1, half - 1)) if half > 1 else 0.35
        slots.append(iso(0.08, t))
        slots.append(iso(t, 0.08))
    slots.sort(key=lambda pt: pt[1])

    colors = _pillar_colors(stats.languages, len(slots))
    pillar_height = 24.0 + act * 3.5
    pillars_svg = "\n  ".join(
        _render_pillar(px, py, pillar_height + (idx % 2) * 2.0, colors[idx], gilded=(act == 5))
        for idx, (px, py) in enumerate(slots)
    )

    if stats.all_time_contributions <= 0:
        flower_count = 0
    else:
        ratio = min(stats.all_time_contributions, 7000) / 7000.0
        flower_count = min(160, max(3, round(160 * (ratio ** 0.34))))
    chosen_flowers = sorted(BLUEBELL_SLOTS[:flower_count], key=lambda pt: pt[1])
    flowers_svg = "\n  ".join(
        _render_bluebell(x, y, var, allow_gold_tip=(act == 5))
        for x, y, var in chosen_flowers
    )

    note_count = 0 if stats.pull_requests <= 0 else min(len(NOTE_SLOTS), max(1, round(0.85 * math.sqrt(stats.pull_requests))))
    notes_svg = "\n  ".join(_render_note(x, y, beamed) for x, y, beamed in NOTE_SLOTS[:note_count])

    star_count = 0 if stats.stars <= 0 else min(len(STAR_SLOTS), max(1, round(1.55 * math.sqrt(stats.stars))))
    stars_svg = "\n  ".join(_render_star(x, y, rad) for x, y, rad in STAR_SLOTS[:star_count])

    # Render flat 4px segmented language bar across width=366.
    bar_width = 366.0
    total_lang = sum(c for _, c, _ in stats.languages)
    if total_lang > 0:
        segments = []
        cursor_x = 28.0
        for idx, (_, count, color) in enumerate(stats.languages):
            seg_w = (bar_width - (cursor_x - 28.0)) if idx == len(stats.languages) - 1 else round(bar_width * (count / total_lang), 1)
            rx_attr = ' rx="2"' if idx in (0, len(stats.languages) - 1) else ""
            segments.append(f'<rect x="{cursor_x:.1f}" y="392" width="{max(2.0, seg_w):.1f}" height="4"{rx_attr} fill="{color}"/>')
            cursor_x += seg_w
        lang_bar_svg = "\n  ".join(segments)
        lang_legend = html.escape(" · ".join(f"{name} {count}" for name, count, _ in stats.languages))
    else:
        lang_bar_svg = f'<rect x="28" y="392" width="{int(bar_width)}" height="4" rx="2" fill="#2a3242"/>'
        lang_legend = "No public language data yet"

    # Render flat 28-day sparkline bars anchored along baseline y=398.
    spark_max = max(stats.last_28_days) if stats.last_28_days else 0
    spark_bars = []
    for idx, count in enumerate(stats.last_28_days):
        bx = 598 + idx * 7
        if spark_max > 0 and count > 0:
            ratio = count / spark_max
            bh = max(3, round(2 + 15 * ratio))
            by = 398 - bh
            if count == spark_max:
                spark_bars.append(f'<rect x="{bx}" y="{by}" width="4" height="{bh}" fill="#7db0d8"/>')
            else:
                op = round(0.32 + 0.58 * ratio, 2)
                spark_bars.append(f'<rect x="{bx}" y="{by}" width="4" height="{bh}" opacity="{op}"/>')
        else:
            spark_bars.append(f'<rect x="{bx}" y="396" width="4" height="2" opacity="0.2"/>')
    spark_svg = "\n    ".join(spark_bars)

    p_top, p_right, p_bot, p_left = iso(0, 0), iso(1, 0), iso(1, 1), iso(0, 1)
    slab_svg = (
        f'<polygon points="{p_left[0]},{p_left[1]} {p_bot[0]},{p_bot[1]} {p_bot[0]},{p_bot[1] + 12} {p_left[0]},{p_left[1] + 12}" fill="#232b3a"/>\n  '
        f'<polygon points="{p_bot[0]},{p_bot[1]} {p_right[0]},{p_right[1]} {p_right[0]},{p_right[1] + 12} {p_bot[0]},{p_bot[1] + 12}" fill="#1a202c"/>\n  '
        f'<polygon points="{p_top[0]},{p_top[1]} {p_right[0]},{p_right[1]} {p_bot[0]},{p_bot[1]} {p_left[0]},{p_left[1]}" fill="#303a4c" stroke="#3c485e" stroke-width="1"/>'
    )

    subtitle = html.escape(f"Opera Epiclese · {stats.username} · {act_name}")
    header_right = html.escape(f"{stats.all_time_commits:,} all-time commits · {stats.best_streak}d best streak")
    rhythm_caption = html.escape(f"28d rhythm · Peak {stats.peak_day}/d · Active {stats.current_streak}d")

    return f'''<svg viewBox="0 0 820 440" width="820" height="440" data-act="{act}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{subtitle}">
  <rect x="0.5" y="0.5" width="819" height="439" rx="12" fill="#181d27" stroke="#252c3b"/>

  <text x="28" y="38" fill="#e6edf3" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="20" font-weight="600">GitHub stats</text>
  <text x="28" y="56" fill="#8b949e" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="12">{subtitle}</text>
  <text x="792" y="38" text-anchor="end" fill="#6e7681" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="11.5">{header_right}</text>

  {_render_skyline(act)}
  {slab_svg}
  {_render_courtyard_extras(act)}
  {pillars_svg}
  {_render_fountain(act, stats.all_time_contributions)}
  {flowers_svg}
  {notes_svg}
  {stars_svg}

  <line x1="28" y1="312" x2="792" y2="312" stroke="#2a3242" stroke-width="1"/>

  <g font-family="'Segoe UI', system-ui, -apple-system, sans-serif">
    <text x="32" y="344" fill="#e5c886" font-size="22" font-weight="600">{stats.public_repos:,}</text>
    <text x="32" y="363" fill="#8b949e" font-size="11.5">Public repos · pillars</text>

    <line x1="205" y1="326" x2="205" y2="368" stroke="#252d3d" stroke-width="1"/>
    <text x="225" y="344" fill="#e5c886" font-size="22" font-weight="600">{stats.all_time_contributions:,}</text>
    <text x="225" y="363" fill="#8b949e" font-size="11.5">All-time contribs · bluebells</text>

    <line x1="408" y1="326" x2="408" y2="368" stroke="#252d3d" stroke-width="1"/>
    <text x="428" y="344" fill="#e5c886" font-size="22" font-weight="600">{stats.pull_requests:,}</text>
    <text x="428" y="363" fill="#8b949e" font-size="11.5">Pull requests · notes</text>

    <line x1="600" y1="326" x2="600" y2="368" stroke="#252d3d" stroke-width="1"/>
    <text x="620" y="344" fill="#e5c886" font-size="22" font-weight="600">{stats.stars:,}</text>
    <text x="620" y="363" fill="#8b949e" font-size="11.5">Stars · starlight</text>
  </g>

  <line x1="28" y1="378" x2="792" y2="378" stroke="#202736" stroke-width="1"/>

  {lang_bar_svg}
  <text x="28" y="414" fill="#6e7681" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="11">{lang_legend}</text>

  <g fill="#5b8fb9">
    {spark_svg}
  </g>
  <text x="791" y="414" text-anchor="end" fill="#6e7681" font-family="'Segoe UI', system-ui, -apple-system, sans-serif" font-size="11">{rhythm_caption}</text>
</svg>
'''


# Parse CLI flags and write the rendered Opera Epiclese SVG to disk.
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate 5-Act Opera Epiclese GitHub stats SVG")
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
