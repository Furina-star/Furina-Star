# Troubleshooting & Operations (`Furina-Star`)

Profile README repository for `Furina-star`, pairing a self-hosted, borderless 3-panel GitHub statistics SVG with the daily Fontaine verdict block.

## Structure

- [README.md](./README.md) — Profile header, About Me, Languages & Tools, Featured Projects, 3-panel GitHub stats image, and Fontaine Classified verdict block
- [scripts/generate_stats.py](./scripts/generate_stats.py) — Stdlib-only Python generator querying all active `contributionYears` via GitHub GraphQL and rendering the flat 3-panel SVG
- [tests/test_generate_stats.py](./tests/test_generate_stats.py) — Unit tests for multi-year summation, 12-month aggregation/padding, Y-axis scaling, borderless/no-gradient SVG invariants, and edge cases
- [assets/github-stats.svg](./assets/github-stats.svg) — Rendered flat 3-panel GitHub stats card (`820×340`) embedded in `README.md`
- [.github/workflows/update-stats.yml](./.github/workflows/update-stats.yml) — Daily job regenerating `assets/github-stats.svg`
- [.github/workflows/fontaine-verdict.yml](./.github/workflows/fontaine-verdict.yml) — Daily job rotating the verdict blockquote inside `README.md`

## 3-Panel Stats Card

`scripts/generate_stats.py` sums `contributionCalendar.totalContributions` and `totalCommitContributions` across every year in `contributionsCollection.contributionYears` so totals persist across calendar years, and renders three borderless, flat matte panels (`#181d27` / `#121720`, zero gradients, zero border strokes):

- **Top Panel — Activity:** 12-month contribution area trend (`contributionCalendar.weeks` aggregated into the latest 12 months), all-time contributions/commits, peak day, and active days
- **Bottom-Left Panel — Overview & Streaks:** Public repos, pull requests, stars, best streak, and current streak
- **Bottom-Right Panel — Top Languages:** Primary-language breakdown across non-fork public repositories (`Python`, `Rust`, `Web`, `Other`) rendered as a flat donut chart and percentage legend

## Local Regeneration & Tests

Run the unit tests:

```bash
python3 -m unittest discover -s tests -v
```

Regenerate `assets/github-stats.svg` locally using an environment token (`GITHUB_TOKEN` or `GH_TOKEN`) or a saved GraphQL JSON fixture:

```bash
python3 scripts/generate_stats.py --username Furina-star --output assets/github-stats.svg
python3 scripts/generate_stats.py --username Furina-star --fixture /path/to/payload.json --output assets/github-stats.svg
```

Validate the output XML:

```bash
python3 -c 'import xml.etree.ElementTree as ET; ET.parse("assets/github-stats.svg")'
```

## GitHub Actions Workflows

- **`update-stats.yml`** runs daily at `00:00 UTC` (and on `workflow_dispatch`). It uses `secrets.STATS_TOKEN` if configured, falling back automatically to the built-in `github.token`.
  - **Public-only (default):** `github.token` works out of the box with zero extra configuration and counts public repositories, public commits, pull requests, and public stars.
  - **Public + private contributions (optional):** Create a fine-grained or classic Personal Access Token with `read:user` scope and add it to repository secrets as `STATS_TOKEN` under **Settings → Secrets and variables → Actions**.
- **`fontaine-verdict.yml`** requires the exact markers `<!-- FONTAINE_VERDICT_START -->` and `<!-- FONTAINE_VERDICT_END -->` to appear once in `README.md` in order. Do not remove or duplicate those comments when editing `README.md`.
