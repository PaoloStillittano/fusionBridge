# Development, privacy checks and CI

[README](../README.md) · [Repository rules](../AGENTS.md)

## Local checks

```bash
python3 scripts/check.py
```

This runs the unit suite, Python 3.9 syntax compatibility, shell syntax, local Markdown file
links, skill metadata checks and a clean-copy installation/help/uninstall smoke test. The
native installer smoke test runs on macOS; other test runners explicitly skip it. Installer
unit tests use temporary directories. No checks need Autodesk/Bambu applications, cloud
accounts or printers. The skill metadata check validates the repository's current simple
frontmatter and references; it does not prove agent behavior.

`--skip-tests` runs only static checks and the installer smoke test. It is useful for docs
iterations; run the full command for behavioral changes. Live application checks and physical
printing remain separate from CI.

## Check exactly what will be committed

```bash
python3 scripts/check_privacy.py --staged
python3 scripts/check_privacy.py --staged --json
```

The default audits **the entire index**, including unchanged tracked files: these are the
blobs in the next commit, even when your working copy differs. Untracked/unstaged changes
are not part of that snapshot. Review `git diff --cached` too; stage only explicit files.

The audit checks file paths, supported text content, credentials, personal home paths,
nonpublic emails, private network addresses, private/generated file names, effective Git
author/committer emails and conflicted or unexpected file modes. Binary/non-UTF-8 files and
files larger than 2 MiB require review and are rejected conservatively. An `.env.example`
filename or obvious placeholder does not exempt actual credentials inside it.

GitHub noreply identities, GitHub's generated merge identity and reserved documentation
email domains in source examples are accepted. Reserved example emails are not accepted
as commit identities. An intentionally public attribution email can be allowed explicitly
with `--allow-email`; review the exception and apply the same policy in CI if adopted.

Findings contain a redacted path, line number and category, without matched values or source
snippets. Exit codes are 0 (pass), 1 (findings), or 2 (audit incomplete). Regex checks cannot
recognize every secret or decide whether arbitrary text is private: review still matters.

## Optional local hooks

Hooks are supplied but **never enabled by the application installer**. First inspect any
existing hook setup:

```bash
git config --get core.hooksPath
```

If this repository has no other hook integration to preserve, opt in explicitly:

```bash
git config --local core.hooksPath .githooks
```

`pre-commit` checks the index and effective identities. `commit-msg` also checks the pending
commit message. If you already use hooks elsewhere, integrate the checker commands into
that setup instead of replacing it. Hooks can be bypassed; they supplement review and CI.
Removing this local config setting restores Git's default hooks directory; if you replaced
a previous explicit setting, restore that value instead.

## Check a commit or reachable history

```bash
python3 scripts/check_privacy.py --revision HEAD
python3 scripts/check_privacy.py --history HEAD
```

Committed checks use stored author/committer emails and commit messages, not the current
Git config. History mode also examines earlier snapshots: deleting a secret in a later
commit does not make its history safe. It scans only the requested reachable history, not
unreachable Git objects, remote caches, forks or outside copies. A revision range is accepted
by `--history` when a narrower review is appropriate.

A failure stops publication; it does not rewrite history, rotate credentials or upload
anything. Findings never contain the original value. See the repository rules before
responding to a real exposure.

## GitHub Actions

[The workflow](../.github/workflows/ci.yml) runs on pushes and pull requests with read-only
repository access. It checks committed history, then runs the same local validation command.
Linux/Python 3.9 exercises the minimum Python version; macOS/Python 3.13 also exercises native
installation. This tests portable plumbing, not Fusion/Studio support on Linux.

The workflow uses the official [checkout](https://github.com/actions/checkout) and
[setup-python](https://github.com/actions/setup-python) actions. Credentials are not persisted,
no account secrets are required, and no manufacturing artifacts or raw diagnostic logs are
uploaded. Pull-request code runs without write permissions or `pull_request_target`.

A locally passing validation is not an observed GitHub Actions run. The workflow can run on
GitHub only after an explicitly authorized commit/push or pull request publishes it.
