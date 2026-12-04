"""Unit tests for the Opera Epiclese GitHub stats parser and SVG renderer."""

import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import generate_stats as gs  # noqa: E402


# Build a minimal GitHub GraphQL fixture payload for tests.
def make_payload(
    *,
    public_repos=4,
    private_repos=1,
    stars_per_repo=2,
    prs=16,
    commits=120,
    total_contrib=200,
    day_counts=None,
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

    if day_counts is None:
        day_counts = [0, 3, 5, 0, 2, 4, 1]

    weeks = [{"contributionDays": [{"contributionCount": c, "date": f"2026-11-{i + 1:02d}"} for i, c in enumerate(day_counts)]}]
    return {
        "data": {
            "user": {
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
        }
    }


class TestGenerateStats(unittest.TestCase):
    # Verify private repos are excluded and languages/streaks/28d window are accurate.
    def test_parse_filters_private_and_computes_streaks(self):
        days = [1, 2, 3, 0, 4, 5, 0]
        payload = make_payload(public_repos=5, private_repos=2, stars_per_repo=2, prs=18, commits=95, total_contrib=240, day_counts=days)
        stats = gs.parse_graphql_payload(payload, "Furina-star")

        self.assertEqual(stats.public_repos, 5)
        self.assertEqual(stats.stars, 10)
        self.assertEqual(stats.pull_requests, 18)
        self.assertEqual(stats.public_commits, 95)
        self.assertEqual(stats.total_contributions, 240)
        self.assertEqual(stats.best_streak, 3)
        # Today is 0, so active streak preserves the run ending yesterday (4, 5 -> 2).
        self.assertEqual(stats.current_streak, 2)
        self.assertEqual(stats.peak_day, 5)
        self.assertEqual(len(stats.last_28_days), 28)
        self.assertEqual(stats.last_28_days[-7:], days)
        lang_names = [name for name, _, _ in stats.languages]
        self.assertNotIn("Go", lang_names)
        self.assertEqual(lang_names[-1], "Other")

    # Verify zero/empty stats render valid SVG without ZeroDivisionError.
    def test_zero_stats_render_clean_svg(self):
        payload = make_payload(public_repos=0, private_repos=0, stars_per_repo=0, prs=0, commits=0, total_contrib=0, day_counts=[])
        stats = gs.parse_graphql_payload(payload, "Empty<User>&1")
        svg = gs.render_opera_svg(stats)

        root = ET.fromstring(svg)
        self.assertTrue(root.tag.endswith("svg"))
        self.assertNotIn("<filter", svg)
        self.assertNotIn("feGaussianBlur", svg)
        self.assertIn("Empty&lt;User&gt;&amp;1", svg)

    # Verify courtyard elements scale upward as repos, contributions, PRs, and stars grow.
    def test_dynamic_growth_scales_scene_elements(self):
        low = gs.parse_graphql_payload(
            make_payload(public_repos=2, stars_per_repo=1, prs=4, total_contrib=25, day_counts=[1, 2]),
            "Furina-star",
        )
        high = gs.parse_graphql_payload(
            make_payload(public_repos=22, stars_per_repo=1, prs=32, total_contrib=1200, day_counts=[10, 40]),
            "Furina-star",
        )

        svg_low = gs.render_opera_svg(low)
        svg_high = gs.render_opera_svg(high)

        root_low = ET.fromstring(svg_low)
        root_high = ET.fromstring(svg_high)

        def count_role(root, role):
            return sum(1 for elem in root.iter() if elem.attrib.get("data-role") == role)

        self.assertGreater(count_role(root_high, "pillar"), count_role(root_low, "pillar"))
        self.assertGreater(count_role(root_high, "bluebell"), count_role(root_low, "bluebell"))
        self.assertGreater(count_role(root_high, "note"), count_role(root_low, "note"))
        self.assertGreater(count_role(root_high, "star"), count_role(root_low, "star"))

        apex_low = next(float(e.attrib["data-apex-y"]) for e in root_low.iter() if e.attrib.get("data-role") == "fountain-arc")
        apex_high = next(float(e.attrib["data-apex-y"]) for e in root_high.iter() if e.attrib.get("data-role") == "fountain-arc")
        # Smaller SVG Y coordinate means a higher water arc.
        self.assertLess(apex_high, apex_low)


if __name__ == "__main__":
    unittest.main()
