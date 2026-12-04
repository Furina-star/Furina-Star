# Troubleshooting & Operations (`Furina-Star`)

Profile README repository for `Furina-star`, pairing a self-hosted 5-Act all-time stats card with the daily Fontaine verdict block.

## Structure

- [README.md](./README.md) — Profile overview, featured projects, Opera Epiclese stats image, and Fontaine verdict block
- [scripts/generate_stats.py](./scripts/generate_stats.py) — Stdlib-only Python generator querying all active `contributionYears` via GitHub GraphQL and rendering the 5-Act SVG
- [tests/test_generate_stats.py](./tests/test_generate_stats.py) — Unit tests for multi-year summation, Act thresholds, language grouping, streaks, and progressive SVG scaling
- [assets/opera-stats.svg](./assets/opera-stats.svg) — Rendered Opera Epiclese stats card embedded in `README.md`
- [.github/workflows/update-stats.yml](./.github/workflows/update-stats.yml) — Daily job regenerating `assets/opera-stats.svg`
- [.github/workflows/fontaine-verdict.yml](./.github/workflows/fontaine-verdict.yml) — Daily job rotating the verdict inside `README.md`

## 5-Act All-Time Progression

`scripts/generate_stats.py` sums `contributionCalendar.totalContributions` and `totalCommitContributions` across every year in `contributionsCollection.contributionYears` so totals persist across calendar years. The courtyard widens (`660px` span) and unlocks new landmarks as all-time contributions grow:

- **Act I — Prologue** (`< 250`): Flat isometric stone slab, 1-tier fountain basin, short marble pillars, sparse stemmed bluebells
- **Act II — Overture** (`250–999`): Curved stone promenade, stepped inner fountain terrace, 2-tier fountain
- **Act III — Interlude** (`1,000–2,499`): Back stone balustrade, flanking corner obelisks, Opera dome skyline silhouette
- **Act IV — Crescendo** (`2,500–5,999`): Grand Opera Proscenium Arch, inlaid left/right reflecting wing pools, score lecterns, 3-tier fountain
- **Act V — Grand Finale** (`6,000+`): Grand Opera Epiclese dome & twin spires, golden Hydro crest, gilded pillar finials, cascade ripples, golden-tipped accent blooms

Continuous scaling caps at `16` language-tinted pillars (`public_repos`), `160` stemmed bluebells (`all_time_contributions`), `10` musical notes (`pull_requests`), and `15` golden starlight crests (`stars`).

## Local Regeneration & Tests

Run the unit tests:

```bash
python3 -m unittest discover -s tests -v
```

Regenerate `assets/opera-stats.svg` locally using an environment token (`GITHUB_TOKEN` or `GH_TOKEN`) or a saved GraphQL JSON fixture:

```bash
python3 scripts/generate_stats.py --username Furina-star --output assets/opera-stats.svg
python3 scripts/generate_stats.py --username Furina-star --fixture /path/to/payload.json --output assets/opera-stats.svg
```

Validate the output XML:

```bash
python3 -c 'import xml.etree.ElementTree as ET; ET.parse("assets/opera-stats.svg")'
```

## GitHub Actions Workflows

- **`update-stats.yml`** runs daily at `00:00 UTC` (and on `workflow_dispatch`). It uses `secrets.STATS_TOKEN` if configured, falling back automatically to the built-in `github.token`.
  - **Public-only (default):** `github.token` works out of the box with zero extra configuration and counts public repositories, public commits, pull requests, and public stars.
  - **Public + private contributions (optional):** Create a fine-grained or classic Personal Access Token with `read:user` scope and add it to repository secrets as `STATS_TOKEN` under **Settings → Secrets and variables → Actions**.
- **`fontaine-verdict.yml`** requires the exact markers `<!-- FONTAINE_VERDICT_START -->` and `<!-- FONTAINE_VERDICT_END -->` to appear once in `README.md` in order. Do not remove or duplicate those comments when editing `README.md`.
