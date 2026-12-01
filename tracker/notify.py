"""Deal digest: a GitHub issue in this repo (GitHub emails the owner), plus optional ntfy push."""
from __future__ import annotations

import os
from datetime import date

import requests


def _fmt_date(d: str | None) -> str:
    if not d:
        return "flexible"
    return date.fromisoformat(d).strftime("%a %b %-d")


def digest_markdown(found: list[dict], cfg: dict, run_date: str) -> str:
    lines = [f"Flight deals from **{cfg['origin']}** found on {run_date}:", ""]
    lines += ["| Where | Price | Normal | Dates | |", "|---|---|---|---|---|"]
    for d in found:
        where = d["dest_name"] + (f", {d['country']}" if d.get("country") and d["country"] != "United States" else "")
        if d.get("group_name") and d["group_name"] != d["dest_name"]:
            where += f" ({d['group_name']})"
        normal = f"${d['normal']}" if d.get("normal") else "?"
        pct = f" (**{round(d['pct_below'] * 100)}% off**)" if d.get("pct_below") else ""
        dates = f"{_fmt_date(d.get('outbound'))} – {_fmt_date(d.get('ret'))}"
        lines.append(f"| {where} | **${d['price']}**{pct} | {normal} | {dates} | [Book]({d['link']}) |")
    lines += ["", "_Normal = median price over the last 60 days of checks, or Google's typical range "
              "while history builds. Prices are round-trip economy for 1 adult and can change quickly._"]
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER")
    if owner:
        lines += ["", f"cc @{owner}"]
    return "\n".join(lines)


def send(found: list[dict], body: str, cfg: dict, run_date: str) -> bool:
    sent = False
    title = f"✈️ {len(found)} flight deal{'s' if len(found) != 1 else ''} from {cfg['origin']}: " + \
            ", ".join(f"{d['dest_name']} ${d['price']}" for d in found[:3]) + \
            ("…" if len(found) > 3 else "")
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if token and repo:
        r = requests.post(f"https://api.github.com/repos/{repo}/issues",
                          headers={"Authorization": f"Bearer {token}",
                                   "Accept": "application/vnd.github+json"},
                          json={"title": title, "body": body, "labels": ["deal"]}, timeout=30)
        print(f"GitHub issue: HTTP {r.status_code}")
        sent = sent or r.ok
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        top = found[0]
        r = requests.post(f"https://ntfy.sh/{topic}", timeout=30,
                          data="\n".join(f"{d['dest_name']}: ${d['price']}" for d in found).encode(),
                          headers={"Title": title.encode("ascii", "ignore").decode().strip(),
                                   "Click": top["link"], "Tags": "airplane"})
        print(f"ntfy push: HTTP {r.status_code}")
        sent = sent or r.ok
    if not sent:
        print("No notification channel configured; digest saved to data/digest.md")
    return sent


def test_push() -> int:
    """Send a test notification to the ntfy topic (python -m tracker.notify --test)."""
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        print("NTFY_TOPIC secret is not set, so there is nowhere to send a push.")
        return 1
    r = requests.post(f"https://ntfy.sh/{topic}", timeout=30,
                      data="Phone alerts are working. You'll get a push like this when a deal shows up.".encode(),
                      headers={"Title": "Flight tracker test", "Tags": "airplane",
                               "Click": "https://www.google.com/travel/flights"})
    print(f"Test push: HTTP {r.status_code}")
    return 0 if r.ok else 1


if __name__ == "__main__":
    import sys
    if "--test" in sys.argv:
        sys.exit(test_push())
