# Troubleshooting & Operations (`Furina-Star`)

Profile README repository for `Furina-star`, pairing a self-hosted dynamic stats card with the daily Fontaine verdict block.

## Structure

- [README.md](./README.md) — Profile overview, featured projects, Opera Epiclese stats image, and Fontaine verdict block
- [scripts/generate_stats.py](./scripts/generate_stats.py) — Stdlib-only Python generator that queries GitHub GraphQL and renders the SVG
- [tests/test_generate_stats.py](./tests/test_generate_stats.py) — Unit tests for metric parsing, language grouping, streaks, and dynamic SVG scaling
- [assets/opera-stats.svg](./assets/opera-stats.svg) — Rendered Opera Epiclese stats card embedded in `README.md`
- [.github/workflows/update-stats.yml](./.github/workflows/update-stats.yml) — Daily job regenerating `assets/opera-stats.svg`
- [.github/workflows/fontaine-verdict.yml](./.github/workflows/fontaine-verdict.yml) — Daily job rotating the verdict inside `README.md`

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
