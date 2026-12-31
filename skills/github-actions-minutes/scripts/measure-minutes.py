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


def api(path):
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if out.returncode:
        sys.exit(f"gh api {path} failed, so no estimate: {out.stderr.strip()}")
    return json.loads(out.stdout)


def runs_on(repo, day):
    """All runs created on one UTC day. The API returns at most 1,000 per query."""
    runs, page = [], 1
    while True:
        data = api(f"repos/{repo}/actions/runs?created={day}&per_page=100&page={page}")
        if data["total_count"] > 1000 and page == 1:
            print(f"warning: {day} has {data['total_count']} runs, only 1,000 are "
                  "listed, so this day is counted low", file=sys.stderr)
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
    """Whole minutes per runner type, counting every attempt of the run once."""
    seen, total, page = set(), Counter(), 1
    while True:
        jobs = api(f"repos/{repo}/actions/runs/{run_id}/jobs"
                   f"?filter=all&per_page=100&page={page}")["jobs"]
        for job in jobs:
            start, end = job["started_at"], job["completed_at"]
            key = (job["name"], start, end)  # a re-run lists its kept jobs again
            if job["conclusion"] == "skipped" or not start or not end or key in seen:
                continue
            seen.add(key)
            seconds = (datetime.fromisoformat(end.replace("Z", "+00:00"))
                       - datetime.fromisoformat(start.replace("Z", "+00:00"))).total_seconds()
            total[runner(job)] += max(1, math.ceil(seconds / 60))
        if len(jobs) < 100:
            return total
        page += 1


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
        groups, skipped = defaultdict(list), 0
        for run in (r for day in pool.map(lambda d: runs_on(args.repo, d), days) for r in day):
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
    rows.sort(key=lambda row: (free(row), -row[0]))
    print(f"{args.repo}, {days[-1]} to {days[0]} UTC, estimated from samples of {args.sample}")
    print(f"{'minutes':>9}  {'runs':>5}  {'min/run':>7}  {'runner':<11}  workflow (event)")
    for spent, count, kind, path, event in rows:
        note = "  [free]" if free((spent, count, kind, path, event)) else ""
        print(f"{spent:9.0f}  {count:5d}  {spent / count:7.1f}  {kind:<11}  {path} ({event}){note}")
    print(f"{sum(r[0] for r in rows if not free(r)):9.0f}  total, without the [free] rows")
    print(f"{skipped} skipped runs left out")


if __name__ == "__main__":
    main()
