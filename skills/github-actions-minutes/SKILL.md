---
name: github-actions-minutes
description: "Find where a repository's GitHub Actions minutes go and cut the waste without quietly losing safety. Use when a GitHub bill or Actions usage is too high, when asked to 'reduce CI minutes / CI cost', 'why is Actions so expensive', 'stop burning Actions minutes', 'remove duplicate or unnecessary checks', or 'are we paying for CodeQL / Code Security / Code Quality', when included minutes run out, and BEFORE adding or changing a workflow (new job, cron, per-push scan, matrix) in a private repo so it isn't wasteful from the start. Covers measuring billed minutes per workflow and event, draft PRs, repeat runs on main, heavy checks moved to release, duplicate deployment events, whole-minute rounding, CodeQL default setup, required checks stuck on Pending, self-hosted trade-offs, and budgets."
metadata:
  author: stealth-factory
  co-author: wiiiimm
  version: "1.0.0"
---

# GitHub Actions minutes

Most waste is the same check running again on code it has already checked. Measure
first, cut the biggest rows, and tell the user what each cut gives up.

Prices and product rules below were read in GitHub's docs in December 2026. Check the
linked pages before quoting a figure.

## What costs money

- **Every job rounds up to a whole minute.** Five 10-second jobs bill 5 minutes; one job
  with the same five steps bills 1.
- [Per minute](https://docs.github.com/en/billing/reference/actions-runner-pricing):
  Linux 2-core US$0.006, Linux 1-core US$0.002, Windows 2-core US$0.010, macOS US$0.062.
- **Free:** standard runners in public repositories, self-hosted runners, Dependabot's own
  jobs on standard runners, and jobs that `if:` skips. Larger runners always bill.
- **Licences are separate from minutes.** Code Security (US$30 per active committer a
  month) and Code Quality (US$10) both run CodeQL, and their scans use minutes on top.

## 1. Measure

```bash
python3 scripts/measure-minutes.py OWNER/REPO --days 7
```

The path is relative to this skill. It is read-only and needs `gh` signed in with read
access to Actions. It estimates billed minutes per workflow **and event**, which shows
the same workflow running on both the PR and `main`. Rows are ordered by likely cost,
with a total per runner type, because a macOS minute costs about ten times a Linux one.
If the last line says TOO LOW, some days had more runs than the API lists. It samples runs, so treat small rows
as rough and raise `--sample` before acting on a close call. The billing page is the
source of truth for the total; it is per organisation, so measure other repos too.

Run counts mislead: a frequent title check can cost less than a rare 25-minute job.
Workflows listed under `dynamic/` have no file in the repo. They come from settings.

## 2. Cut, biggest row first

| Pattern | Change | What you give up |
| --- | --- | --- |
| Checks run on every push to a draft PR | Skip drafts, run on ready (see below) | Early CI feedback; run tests locally while in draft |
| `main` repeats what the PR just ran | Drop `push: main` for that check | Catching two PRs that pass alone and break together. Keep it, or use a merge queue, if that happens here |
| Slow suites (e2e, accessibility, screenshots) on every push | Run them once on the release candidate, as a gate | Problems surface later, and fixing them can delay a release |
| A security scan on every push | Scan the default branch daily | New alerts no longer show on the PR that caused them |
| Internal or nightly builds on every merge | Once a day, plus `workflow_dispatch` | Up to a day's wait for a build |
| Several tiny jobs | Steps in one job | Separate statuses. Check none is a required check first |
| Runs when nothing relevant changed | Path filter, or a job-level `if:` | Nothing, if the paths are right. Include shared packages, lockfiles and the workflow itself |
| A new push leaves the old run going | `concurrency` with `cancel-in-progress` | Nothing on PRs. Never cancel deploys or releases |
| Bot release PRs run the full suite | Skip them by branch name, unless that is the release gate | Nothing, if the same code was already checked |
| A frequent cron that usually finds no work | Run it less often, or on the event itself | Slower clean-up |
| A hung job runs up to the 6-hour default | `timeout-minutes` on every job | Nothing |

Also look for:

- **One deployment firing twice.** Vercel's `repository_dispatch` sends both
  `vercel.deployment.ready` and `vercel.deployment.success`. Listen to one. Filter by
  environment and project too, or every preview in a monorepo starts the job.
- **A job that starts only to decide there is nothing to do.** That bills a minute each
  time. Put the condition in the job's `if:`, where no machine starts.
- **A workflow that always fails.** It bills and protects nothing. Fix it or remove it.
- **Caches.** PRs can read caches saved on the default branch, but not each other's. If you
  stop a workflow on `main`, keep something there that refreshes the cache.

### Skipping drafts correctly

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]
jobs:
  test:
    if: ${{ !github.event.pull_request.draft }}
```

Without `ready_for_review`, marking a PR ready starts nothing. Tell the team, and any
agent instructions that say "wait for green CI, then mark ready", that the order is now
the other way round: a draft with no checks is untested, not green.

### Required checks

Read the branch rules before skipping anything. A job skipped by `if:` reports
**Success**. A whole workflow skipped by `paths:` or `branches:` leaves its required check
**Pending**, which
[blocks merging](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/collaborating-on-repositories-with-code-quality-features/troubleshooting-required-status-checks).
So use `if:` for required checks and filters for the rest.

A skipped job can also cover up a failure. If a title or label edit starts a new run whose
job is skipped, its Success can replace the red result on the same commit. Don't listen
to `edited` or `labeled` in a workflow whose result matters unless it does the check again.

## 3. CodeQL and the security licences

- Default setup scans pushes and PRs on the default and protected branches, plus weekly.
  On a busy private repo this can be one of the largest rows.
- To keep alerts at a fraction of the minutes, use your own workflow with `schedule:` and
  `workflow_dispatch:` that runs `github/codeql-action`. **Turn default setup off first**:
  while it is on, GitHub refuses results from your workflow.
- Turn off *CodeQL default setup* only. Turning off *Code Security* also removes the place
  the results go.
- Code Quality is a [separate product and licence](https://docs.github.com/en/billing/concepts/product-billing/github-code-quality)
  about maintainability, not security. Turning it off stops scans at once, but licence
  charges can continue for a while.

Give the user the choice of paying, reducing or stopping, with the price of each. Don't
switch off a security product because it is expensive.

## 4. Self-hosted runners

They cost no minutes, and suit long or macOS jobs. They also have to be patched, and a job
can leave files or credentials behind for the next. **Never let a public repository or
fork PRs use them**: anyone who can open a PR could run code on that machine.

## 5. Set a limit

Ask the owner to set an Actions
[budget](https://docs.github.com/en/billing/how-tos/set-up-budgets) with alerts. "Stop
usage when budget limit is reached" is a real cap, but it stops releases as well as
checks, so explain that before recommending it.

## Rules

- Never remove or weaken a release, deploy or store gate to save minutes. When a check
  leaves PRs, name the later gate that still runs it. If none does, say so plainly.
- Never disable or skip a failing test to save minutes.
- Ask before a cut that removes protection. Cuts that remove only duplicates can go
  straight into a PR.
- Billing, budgets, security products and branch rules usually need an owner or admin. If
  you get a 403, give the user the exact setting to change and carry on with the rest.
- Workflow changes reach open branches unevenly: `pull_request` uses the PR's merge
  commit, while `schedule` and `repository_dispatch` use the default branch. Expect old
  branches to keep the old cost until they update.

## 6. Report and check

Give the before figure, the expected saving, what each cut gives up, and what only the
owner can change. A week later, run the script again for the same number of days and
compare. Minutes follow activity, so compare minutes per run and per merged PR as well.
