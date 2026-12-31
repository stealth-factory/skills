#!/usr/bin/env python3
"""Estimate where a repository's GitHub Actions minutes go.

Usage: measure-minutes.py OWNER/REPO [--days 7] [--sample 8]

Read-only. Needs Python 3.9+ and a signed-in `gh`. It lists every run in the
period, reads the jobs of a random sample per workflow and event, rounds each
job up to a whole minute as GitHub does, and scales up. Any failed API call
stops the script: a partial table would look like a cheap repository.
"""
import argparse
import json
import math
import random
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

# US dollars a minute for the standard 2-core runner (macOS: 3-core), December 2026.
# Used only to rank rows, so a macOS minute counts for more than a Linux one.
RATES = {"ubuntu": 0.006, "windows": 0.010, "macos": 0.062}


def api(path):
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if out.returncode:
        sys.exit(f"gh api {path} failed, so no estimate: {out.stderr.strip()}")
    return json.loads(out.stdout)


def runs_on(repo, day, cut_short):
    """All runs created on one UTC day. The API returns at most 1,000 per query."""
    runs, page = [], 1
    while True:
        data = api(f"repos/{repo}/actions/runs?created={day}&per_page=100&page={page}")
        if data["total_count"] > 1000 and page == 1:
            cut_short.append(f"{day} ({data['total_count']} runs)")
        runs += data["workflow_runs"]
        if len(data["workflow_runs"]) < 100 or page == 10:
            return runs
        page += 1


def runner(job):
    labels = [label.lower() for label in job["labels"]]
    if "self-hosted" in labels:
        return "self-hosted"
    for name in ("ubuntu", "windows", "macos"):
        if any(label.startswith(name) for label in labels):
            return name
    return "other"  # larger or custom runners: check their price by hand


def minutes(repo, run_id):
    """Whole minutes per runner type, over every attempt of the run."""
    attempts, page = defaultdict(Counter), 1
    while True:
        jobs = api(f"repos/{repo}/actions/runs/{run_id}/jobs"
                   f"?filter=all&per_page=100&page={page}")["jobs"]
        for job in jobs:
            start, end = job["started_at"], job["completed_at"]
            if job["conclusion"] != "skipped" and start and end:
                attempts[job["run_attempt"]][job["name"], start, end, runner(job)] += 1
        if len(jobs) < 100:
            break
        page += 1

    # "Re-run failed jobs" lists the kept jobs again with new IDs but the old times.
    # Taking the highest count in any one attempt drops those copies, and still counts
    # two real jobs that share a name and times within an attempt.
    billed = Counter()
    for jobs in attempts.values():
        billed |= jobs
    total = Counter()
    for (_, start, end, kind), count in billed.items():
        seconds = (datetime.fromisoformat(end.replace("Z", "+00:00"))
                   - datetime.fromisoformat(start.replace("Z", "+00:00"))).total_seconds()
        total[kind] += count * max(1, math.ceil(seconds / 60))
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("repo", help="OWNER/REPO")
    parser.add_argument("--days", type=int, default=7, help="full UTC days before today")
    parser.add_argument("--sample", type=int, default=8, help="runs read per workflow and event")
    args = parser.parse_args()
    if args.days < 1 or args.sample < 1:
        parser.error("--days and --sample must be 1 or more")

    if not api(f"repos/{args.repo}")["private"]:
        print("note: public repository, so standard runners are free here")
    today: date = datetime.now(timezone.utc).date()
    days = [today - timedelta(days=n) for n in range(1, args.days + 1)]

    with ThreadPoolExecutor(6) as pool:
        groups, skipped, cut_short = defaultdict(list), 0, []
        for run in (r for day in pool.map(lambda d: runs_on(args.repo, d, cut_short), days) for r in day):
            if run["conclusion"] == "skipped":
                skipped += 1  # no job ran, so nothing is billed
            elif run["status"] == "completed":
                groups[run["path"].split("@")[0], run["event"]].append(run["id"])

        rows = []
        for (path, event), ids in groups.items():
            chosen = random.sample(ids, min(args.sample, len(ids)))
            total = sum(pool.map(lambda i: minutes(args.repo, i), chosen), Counter())
            for kind, spent in total.items():
                rows.append((spent / len(chosen) * len(ids), len(ids), kind, path, event))

    free = lambda row: row[2] == "self-hosted" or row[3].startswith("dynamic/dependabot/")
    # Dearest first. A runner with no known rate goes on top, to be checked by hand.
    rows.sort(key=lambda row: (free(row), -row[0] * RATES.get(row[2], math.inf)))
    print(f"{args.repo}, {days[-1]} to {days[0]} UTC, estimated from samples of {args.sample}")
    print(f"{'minutes':>9}  {'runs':>5}  {'min/run':>7}  {'runner':<11}  workflow (event)")
    for spent, count, kind, path, event in rows:
        note = "  [free]" if free((spent, count, kind, path, event)) else ""
        print(f"{spent:9.0f}  {count:5d}  {spent / count:7.1f}  {kind:<11}  {path} ({event}){note}")
    totals = Counter()
    for row in rows:
        if not free(row):
            totals[row[2]] += row[0]
    for kind, spent in totals.most_common():
        print(f"{spent:9.0f}  total {kind}, without the [free] rows")
    print(f"{skipped} skipped runs left out")
    if cut_short:
        print("TOO LOW: only 1,000 runs a day can be listed, and these days had more: "
              + ", ".join(sorted(cut_short)))


if __name__ == "__main__":
    main()
