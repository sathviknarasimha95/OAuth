"""Creates a couple of dummy repos in the target org via the GitHub API for manual testing.
Run with: python infra/scripts/seed.py
"""
from __future__ import annotations

import os
import sys

import httpx

org = os.environ.get("TARGET_ORG", "acme")
token = os.environ.get("GITHUB_TOKEN")
if not token:
    print("Set GITHUB_TOKEN to a PAT with 'repo' scope on the test org.", file=sys.stderr)
    sys.exit(1)

headers = {
    "Authorization": f"Bearer {token}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}

for name in ("console-seed-a", "console-seed-b"):
    r = httpx.post(f"https://api.github.com/orgs/{org}/repos",
                   json={"name": name, "private": True, "auto_init": True},
                   headers=headers, timeout=15.0)
    print(name, r.status_code)
