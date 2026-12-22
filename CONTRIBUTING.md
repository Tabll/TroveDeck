# Contributing to TroveDeck

Read [README](README.md), [current context](docs/development/CONTEXT.md) and
[development setup](docs/development/START_HERE.md) before changing the project.
The default branch is `main`; use short-lived `codex/<description>` branches.

## Development workflow

1. Inspect the working tree and preserve unrelated edits. Fetch the remote and
   start from an up-to-date `main`.
2. Record the scope in [TODO](TODO.md). Implement the change with the relevant
   permission, transaction and recovery constraints.
3. Run checks appropriate to the change. Backend tests **truncate their configured
   database**: use the separate regression environment and all three `KC_TEST_*`
   variables in START_HERE. Never run them against the preview or production.
4. Update the corresponding design, user guide or runbook. Record actual results
   in PROGRESS and reusable lessons in LESSONS. Documentation-only changes need
   source/link/consistency checks; they do not require resetting a business database.
5. Inspect the complete diff and staged files, then commit and open a PR targeting
   `main`. Fix all seven required checks and resolve conversations before merging.
6. Squash merge, verify the resulting `main` checks, then return the local checkout
   to `main` and fast-forward it. A successful merge does not deploy the service.
   Deploy only within the authorized scope using the deployment runbook.

Use an English Conventional Commits title with a scope:

```text
feat(todos): add due-date filters
fix(vault): reject expired client access
docs(workflow): refresh development and recovery guides
ci(github): add automated checks
build(deps): update Python dependencies
```

Supported types: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`,
`build`, `ci`, `chore`, `revert`. Breaking changes may use `!` before the colon.
PR descriptions may be Chinese or English. Explain the resulting behavior,
actual validation, compatibility and operational impact. Do not infer deployment
or production verification from a successful build.

## Branches and dependency PRs

Remove the merged PR's remote and local development branches after verifying
the PR state and exact source tip. Squash merges do not preserve branch ancestry;
`git branch --merged` alone is insufficient. Keep a recovery bundle under
`.local/branch-maintenance/` before deleting branches that require forced local
removal. Never delete a branch with new, unreviewed commits.

Preserve open PR branches, including Dependabot updates. A consolidated dependency
upgrade may close a bot PR only after its proposed change is covered or deliberately
superseded, with the reason recorded. Do not close new PRs solely because an earlier
batch was completed.

Personal repository contributions do not require a second person's approval.
The default branch still requires a PR, all seven checks, an up-to-date base and
resolved conversations. Do not disable rules or bypass checks to finish a change.

## Data and evidence

Do not commit `.local/`, real environment files, private keys, recovery material,
runtime databases, originals, backups or model weights. Use synthetic fixtures.
Gitleaks findings must remain redacted. Never paste credentials into PRs or logs.

Keep current instructions separate from dated evidence; follow the maintenance map
in the [documentation index](docs/README.md). See [GitHub checks](docs/development/GITHUB_CI.md)
for required jobs and [deployment](docs/operations/DEPLOYMENT.md) for manual releases.
