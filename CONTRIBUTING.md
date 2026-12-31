# Contributing & release flow

This repository uses a lightweight **Git Flow**.

## Branches

| Branch | Purpose |
|--------|---------|
| `main` | Production only. Updated by release (or hotfix) merges. Every production landing is tagged `vX.Y.Z`. |
| `develop` | Integration branch. Feature work merges here via pull request. |
| `feature/<name>` | Branched from `develop`. One feature / change set per branch. |
| `release/<version>` | Branched from `develop` when preparing a version (changelog polish, version bump). Merges into `main` and back into `develop`. |
| `hotfix/<name>` | Branched from `main` for urgent production fixes. Merges into `main` (tag) and back into `develop`. |

```
main ─────────────────────────────────────────────►  (tags: v1.0.0, v1.0.1, …)
  \                                  ↑ merge + tag
   develop ───────●────────●─────────●────────────►
                   \      /         /
                    feature/*   release/x.y.z
```

## Day-to-day feature work

```bash
git fetch origin
git checkout develop
git pull origin develop
git checkout -b feature/my-change
# … commit …
git push -u origin feature/my-change
# open a PR: feature/my-change → develop
```

CI (lint + tests) must pass on the PR before merge.

## Cutting a release

1. Ensure `develop` is green and ready.
2. Branch: `git checkout -b release/1.0.0 develop`
3. Bump version strings if any, finalize `CHANGELOG.md` (`Unreleased` → `1.0.0` with date).
4. Open a PR: `release/1.0.0` → `main` (review / CI).
5. Merge into `main`, then tag and push the tag:

   ```bash
   git checkout main
   git pull origin main
   git tag -a v1.0.0 -m "Release v1.0.0"
   git push origin v1.0.0
   ```

6. Merge `main` (or the release branch) back into `develop` so develop stays ahead.
7. The **Release** GitHub Action builds an installable artifact when the `v*` tag is pushed.

## Hotfix

1. `git checkout -b hotfix/fix-description main`
2. Fix, update changelog, bump patch version.
3. PR into `main`, merge, tag `vX.Y.Z`, push tag.
4. Merge the hotfix back into `develop`.

## Branch protection (manual — owner settings)

GitHub settings this repo should use (owner must enable; agents cannot change them):

- **`main`**: require pull request, require status checks (`CI`), dismiss stale reviews, restrict who can push, **block force pushes**, **block deletions**. Prefer “require linear history” or merge commits as you prefer; releases should be the only merges.
- **`develop`**: require pull request, require status checks (`CI`), block force pushes.
- Do **not** allow direct pushes to `main` for feature work.

## Local development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check .
```

Serve the kiosk UI + API locally (not as a public web app):

```bash
coloring-kiosk-daemon --config ./packaging/config.example.json --data-dir /tmp/coloring-kiosk-data --static ./app
```

Open `http://127.0.0.1:8765/` in a browser. Default PIN in the example config is `1234`.

Public preview (phone-friendly, no power-off):

```bash
PYTHONPATH=daemon python3 -m coloring_kiosk.server --demo --static app --port 8765
```

## Packaging

See `packaging/install.sh` and `README.md` for Ubuntu kiosk installation. Uninstall with `packaging/uninstall.sh`.
