"""Unit tests for the 5-Act all-time Opera Epiclese GitHub stats generator."""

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

    if day_counts is None:
        day_counts = [0, 3, 5, 0, 2, 4, 1]

    weeks = [{"contributionDays": [{"contributionCount": c, "date": f"2026-11-{i + 1:02d}"} for i, c in enumerate(day_counts)]}]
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


def count_role(root: ET.Element, role: str) -> int:
    return sum(1 for elem in root.iter() if elem.attrib.get("data-role") == role)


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
        self.assertEqual(stats.best_streak, 3)
        self.assertEqual(stats.current_streak, 2)
        self.assertEqual(len(stats.last_28_days), 28)

        fallback = gs.parse_graphql_payload(make_payload(commits=77, total_contrib=144), "Furina-star")
        self.assertEqual(fallback.all_time_commits, 77)
        self.assertEqual(fallback.all_time_contributions, 144)

    # Verify 5-Act boundaries match the specification.
    def test_determine_act_boundaries(self):
        expected = [
            (0, 1),
            (249, 1),
            (250, 2),
            (999, 2),
            (1000, 3),
            (2499, 3),
            (2500, 4),
            (5999, 4),
            (6000, 5),
        ]
        for contribs, act_num in expected:
            got_num, _ = gs.determine_act(contribs)
            self.assertEqual(got_num, act_num)

    # Verify progressive growth across all 5 Acts: monotonic elements and landmark unlocks.
    def test_five_act_progressive_growth_and_landmarks(self):
        tiers = [
            (1, 4, 100, 4, 2),
            (2, 12, 450, 12, 5),
            (3, 22, 1209, 29, 11),
            (4, 40, 3200, 65, 35),
            (5, 65, 7000, 140, 100),
        ]
        prev_counts = (-1, -1, -1, -1)
        for act_num, repos, contribs, prs, stars in tiers:
            stats = gs.parse_graphql_payload(
                make_payload(public_repos=repos, stars_per_repo=1, prs=prs, total_contrib=contribs, day_counts=[5, 10]),
                "Furina-star",
            )
            stats = gs.ProfileStats(**{**stats.__dict__, "stars": stars})
            svg = gs.render_opera_svg(stats)
            root = ET.fromstring(svg)
            self.assertEqual(root.attrib.get("data-act"), str(act_num))
            self.assertNotIn("<filter", svg)
            self.assertNotIn("feGaussianBlur", svg)

            counts = (
                count_role(root, "pillar"),
                count_role(root, "bluebell"),
                count_role(root, "note"),
                count_role(root, "star"),
            )
            for cur, prev in zip(counts, prev_counts):
                self.assertGreater(cur, prev)
            prev_counts = counts

            self.assertEqual(count_role(root, "balustrade") > 0, act_num >= 3)
            self.assertEqual(count_role(root, "proscenium") > 0, act_num >= 4)
            self.assertEqual(count_role(root, "reflecting-pool") > 0, act_num >= 4)
            self.assertEqual(count_role(root, "opera-dome") > 0, act_num >= 5)

    # Verify zero/empty inputs render valid XML without division errors and escape special chars.
    def test_zero_stats_render_clean_svg(self):
        payload = make_payload(public_repos=0, private_repos=0, stars_per_repo=0, prs=0, commits=0, total_contrib=0, day_counts=[])
        stats = gs.parse_graphql_payload(payload, "Empty<User>&1")
        svg = gs.render_opera_svg(stats)

        root = ET.fromstring(svg)
        self.assertEqual(root.attrib.get("data-act"), "1")
        self.assertIn("Empty&lt;User&gt;&amp;1", svg)
        self.assertEqual(count_role(root, "pillar"), 0)
        self.assertEqual(count_role(root, "bluebell"), 0)


if __name__ == "__main__":
    unittest.main()
