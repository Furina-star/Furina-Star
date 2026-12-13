"""Unit tests for the flat 3-panel GitHub stats generator."""

import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import generate_stats as gs  # noqa: E402


# Build a minimal GitHub GraphQL fixture payload with optional multi-year history.
def make_payload(
    *,
    public_repos=4,
    private_repos=1,
    stars_per_repo=2,
    prs=16,
    commits=120,
    total_contrib=200,
    day_counts=None,
    day_entries=None,
    yearly=None,
):
    nodes = []
    langs = ["Python", "Rust", "TypeScript", "Java"]
    for i in range(public_repos):
        nodes.append(
            {
                "name": f"pub-{i}",
                "isPrivate": False,
                "stargazerCount": stars_per_repo,
                "primaryLanguage": {"name": langs[i % len(langs)]},
            }
        )
    for i in range(private_repos):
        nodes.append(
            {
                "name": f"priv-{i}",
                "isPrivate": True,
                "stargazerCount": 99,
                "primaryLanguage": {"name": "Go"},
            }
        )

    if day_entries is not None:
        days = [{"contributionCount": c, "date": d} for d, c in day_entries]
    else:
        if day_counts is None:
            day_counts = [0, 3, 5, 0, 2, 4, 1]
        days = [{"contributionCount": c, "date": f"2026-11-{i + 1:02d}"} for i, c in enumerate(day_counts)]

    weeks = [{"contributionDays": days}] if days else []
    user_obj = {
        "repositories": {"nodes": nodes},
        "pullRequests": {"totalCount": prs},
        "contributionsCollection": {
            "totalCommitContributions": commits,
            "contributionCalendar": {
                "totalContributions": total_contrib,
                "weeks": weeks,
            },
        },
    }
    if yearly is not None:
        user_obj["yearlyContributions"] = yearly
    return {"data": {"user": user_obj}}


class TestGenerateStats(unittest.TestCase):
    # Verify yearlyContributions sums across multiple years and falls back when omitted.
    def test_parse_all_time_sums_and_fallback(self):
        yearly = {
            "y2024": {"totalCommitContributions": 10, "contributionCalendar": {"totalContributions": 15}},
            "y2025": {"totalCommitContributions": 40, "contributionCalendar": {"totalContributions": 85}},
            "y2026": {"totalCommitContributions": 800, "contributionCalendar": {"totalContributions": 1109}},
        }
        payload = make_payload(
            public_repos=5,
            private_repos=2,
            stars_per_repo=2,
            prs=18,
            commits=999,
            total_contrib=999,
            day_counts=[1, 2, 3, 0, 4, 5, 0],
            yearly=yearly,
        )
        stats = gs.parse_graphql_payload(payload, "Furina-star")
        self.assertEqual(stats.all_time_commits, 850)
        self.assertEqual(stats.all_time_contributions, 1209)
        self.assertEqual(stats.public_repos, 5)
        self.assertEqual(stats.stars, 10)
        self.assertEqual(stats.pull_requests, 18)
        self.assertEqual(stats.best_streak, 3)
        self.assertEqual(stats.current_streak, 2)
        self.assertEqual(stats.peak_day, 5)
        self.assertEqual(stats.active_days, 5)

        fallback = gs.parse_graphql_payload(make_payload(commits=77, total_contrib=144), "Furina-star")
        self.assertEqual(fallback.all_time_commits, 77)
        self.assertEqual(fallback.all_time_contributions, 144)

    # Verify 13-month calendars drop the oldest month and short calendars pad to 12 slots.
    def test_monthly_contributions_truncates_13_months_and_pads_short(self):
        months_13 = [
            ("2025-12-01", 99),
            ("2026-01-01", 6),
            ("2026-02-01", 23),
            ("2026-03-01", 23),
            ("2026-04-01", 122),
            ("2026-05-01", 0),
            ("2026-06-01", 0),
            ("2026-07-01", 0),
            ("2026-08-01", 0),
            ("2026-09-01", 30),
            ("2026-10-01", 300),
            ("2026-10-15", 68),
            ("2026-11-01", 478),
            ("2026-12-01", 297),
        ]
        stats = gs.parse_graphql_payload(make_payload(day_entries=months_13), "Furina-star")
        self.assertEqual(
            stats.monthly_contributions,
            [
                ("Jan", 6),
                ("Feb", 23),
                ("Mar", 23),
                ("Apr", 122),
                ("May", 0),
                ("Jun", 0),
                ("Jul", 0),
                ("Aug", 0),
                ("Sep", 30),
                ("Oct", 368),
                ("Nov", 478),
                ("Dec", 297),
            ],
        )

        short_stats = gs.parse_graphql_payload(
            make_payload(day_entries=[("2026-02-03", 12), ("2026-03-04", 7)]),
            "Furina-star",
        )
        self.assertEqual(len(short_stats.monthly_contributions), 12)
        self.assertEqual(short_stats.monthly_contributions[-2:], [("Feb", 12), ("Mar", 7)])
        self.assertEqual(short_stats.monthly_contributions[0], ("Apr", 0))

    # Verify clean Y-axis ceiling values stay >= peak and evenly divisible by 2.
    def test_nice_axis_max(self):
        self.assertEqual(gs._nice_axis_max(0), 10)
        self.assertEqual(gs._nice_axis_max(7), 10)
        self.assertEqual(gs._nice_axis_max(478), 480)
        self.assertEqual(gs._nice_axis_max(125), 140)

    # Verify Option A1 SVG renders without gradients, filters, or rect border outlines.
    def test_render_stats_svg_a1_flat_borderless(self):
        stats = gs.ProfileStats(
            username="Furina-star",
            public_repos=23,
            all_time_contributions=1403,
            all_time_commits=890,
            pull_requests=29,
            stars=11,
            best_streak=26,
            current_streak=1,
            peak_day=139,
            active_days=99,
            languages=[
                ("Python", 10, "#4f7da8"),
                ("Rust", 5, "#c4855c"),
                ("Web", 4, "#5da3b8"),
                ("Other", 3, "#5a6578"),
            ],
            monthly_contributions=[
                ("Jan", 6),
                ("Feb", 23),
                ("Mar", 23),
                ("Apr", 122),
                ("May", 0),
                ("Jun", 0),
                ("Jul", 0),
                ("Aug", 0),
                ("Sep", 30),
                ("Oct", 368),
                ("Nov", 478),
                ("Dec", 297),
            ],
        )
        svg = gs.render_stats_svg(stats)
        root = ET.fromstring(svg)

        self.assertNotIn("<linearGradient", svg)
        self.assertNotIn("<radialGradient", svg)
        self.assertNotIn("<filter", svg)
        self.assertNotIn("feGaussianBlur", svg)

        for elem in root.iter():
            if elem.tag.endswith("rect"):
                self.assertNotIn("stroke", elem.attrib)

        for token in ("1,403", "890", "23", "29", "11", "26d", "99", "139/d", "478", "45%", "23%", "18%", "14%", "Jan", "Nov", "Dec"):
            self.assertIn(token, svg)

    # Verify zero stats and single-language repos render clean valid XML without division errors.
    def test_zero_and_single_language_edge_cases(self):
        zero_payload = make_payload(
            public_repos=0,
            private_repos=0,
            stars_per_repo=0,
            prs=0,
            commits=0,
            total_contrib=0,
            day_entries=[],
        )
        zero_stats = gs.parse_graphql_payload(zero_payload, "Empty<User>&1")
        zero_svg = gs.render_stats_svg(zero_stats)
        ET.fromstring(zero_svg)
        self.assertIn("No public repos yet", zero_svg)
        self.assertIn("Empty&lt;User&gt;&amp;1", zero_svg)

        single_stats = gs.ProfileStats(
            username="Solo",
            public_repos=3,
            all_time_contributions=50,
            all_time_commits=40,
            pull_requests=2,
            stars=1,
            best_streak=5,
            current_streak=1,
            peak_day=10,
            active_days=8,
            languages=[("Python", 3, "#4f7da8")],
            monthly_contributions=[("Jan", 5)] + [("Feb", 0)] * 11,
        )
        single_svg = gs.render_stats_svg(single_stats)
        ET.fromstring(single_svg)
        self.assertIn("100%", single_svg)


if __name__ == "__main__":
    unittest.main()
