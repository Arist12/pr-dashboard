#!/usr/bin/env python3
"""Dashboard of Arist12's upstream PRs, built from the GitHub API alone.

Writes $OUT/index.html (default site/). notes.json is optional: per PR it may override the type ("class") or mark
activity as handled ("seen", an ISO time). Everything else on the page is derived from GitHub state.
"""
import collections
import datetime
import json
import os
import re
import subprocess
from zoneinfo import ZoneInfo

ENV = dict(os.environ)
if "GITHUB_ACTIONS" not in ENV:  # local run: Arist12's gh config
    ENV["GH_CONFIG_DIR"] = os.path.expanduser("~/.config/gh-arist12")
    ENV.pop("GH_TOKEN", None)
HERE = os.path.dirname(os.path.abspath(__file__))
NOTES_PATH = os.environ.get("NOTES", os.path.join(HERE, "notes.json"))
NOTES = json.load(open(NOTES_PATH)) if os.path.exists(NOTES_PATH) else {}
OUT = os.environ.get("OUT", "site")
REPOS = ["ROCm/aiter", "ROCm/FlyDSL", "sgl-project/sglang", "sgl-project/sgl-amd-mono", "radixark/miles"]
ME = "Arist12"
PERF_CAP = 4
QUIET_DAYS = 21
MERGED_DAYS = 30
HISTORY_MONTHS = 12  # merged PRs fetched: this calendar month and the 11 before it (PT), for the history timeline
CHART_MONTHS = 3  # the per-month tile and the per-repo merged lists: this month and the 2 before it
BOT_WORDS = ("bot", "github-actions", "copilot", "mintlify", "coderabbit")
BOT_LOGINS = {"claude"}  # review apps whose login has no "bot"
GATES = ("pr-gate",)  # sglang: red until a maintainer adds run-ci; its *-finish jobs follow
PT = ZoneInfo("America/Los_Angeles")
now = datetime.datetime.now(datetime.timezone.utc)

OPEN_Q = """query($q:String!){search(query:$q,type:ISSUE,first:100){nodes{... on PullRequest{
 number title url isDraft createdAt updatedAt baseRefName additions deletions mergeable reviewDecision
 comments(last:50){nodes{author{login} createdAt}}
 reviews(last:50){nodes{author{login} submittedAt}}
 commits(last:1){nodes{commit{statusCheckRollup{state contexts(first:100){nodes{__typename
  ... on CheckRun{name conclusion status} ... on StatusContext{context state}}}}}}}}}}}"""
MERGED_Q = """query($q:String!){search(query:$q,type:ISSUE,first:100){issueCount nodes{... on PullRequest{
 number title url mergedAt baseRefName additions deletions}}}}"""


def graphql(query, q):
    r = subprocess.run(["gh", "api", "graphql", "-f", f"query={query}", "-f", f"q={q}"],
                       env=ENV, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"gh api graphql failed for {q!r}: {r.stderr.strip()}")
    return json.loads(r.stdout)["data"]["search"]


def ts(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def human(login):
    return bool(login) and login not in BOT_LOGINS and not any(b in login.lower() for b in BOT_WORDS)


def last_human(p):
    ev = [(c["createdAt"], c["author"]["login"]) for c in p["comments"]["nodes"]
          if c.get("author") and human(c["author"]["login"])]
    ev += [(r["submittedAt"], r["author"]["login"]) for r in p["reviews"]["nodes"]
           if r.get("submittedAt") and r.get("author") and human(r["author"]["login"])]
    return max(ev) if ev else None


def ci(p):
    nodes = p["commits"]["nodes"]
    roll = nodes[0]["commit"]["statusCheckRollup"] if nodes else None
    if not roll:
        return "none"
    bad, running = [], False
    for c in roll["contexts"]["nodes"]:
        if c["__typename"] == "CheckRun":
            if c["conclusion"] in ("FAILURE", "TIMED_OUT", "STARTUP_FAILURE"):
                bad.append(c["name"])
            elif c["status"] != "COMPLETED":
                running = True
        else:
            if c["state"] in ("FAILURE", "ERROR"):
                bad.append(c["context"])
            elif c["state"] in ("PENDING", "EXPECTED"):
                running = True
    if bad and all(b.endswith("finish") or any(g in b for g in GATES) for b in bad):
        return "gated"
    if bad:
        return "fail"
    return "running" if running else "pass"


TAG_RE = re.compile(r"^\s*(\[[^\]]*\]\s*)+")
NOT_COMP = {"perf", "bugfix", "fix", "feature", "amd", "mi355x", "mi300x", "rocm", "hw"}


def kind(title, note):
    if note.get("class"):
        return {"bugfix": "bug"}.get(note["class"], note["class"])
    t = title.lower()
    if re.search(r"\[(bugfix|fix)\]|^fix\b|^fix\(|\bfix\b", t):
        return "bug"
    if "[perf]" in t or t.startswith("perf"):
        return "perf"
    if "[feature]" in t or t.startswith(("feat", "enh")):
        return "feature"
    return "other"


def clean(title):
    """Drop leading [Tag] groups and conventional-commit prefixes; the card shows type and component itself."""
    m = TAG_RE.match(title)
    comp = [c for c in re.findall(r"\[([^\]]+)\]", m.group(0)) if c.lower() not in NOT_COMP] if m else []
    t = TAG_RE.sub("", title)
    m = re.match(r"^(\w+)\(([^)]*)\):\s*", t)
    if m:  # conventional commit: the rest is a sentence, so capitalize it unless it starts with an identifier
        comp = comp or [m.group(2)]
        t = t[m.end():]
        first = t.split(" ", 1)[0]
        if first.isalpha() and first.islower():
            t = t[:1].upper() + t[1:]
    return t.strip(), (comp[0] if comp else "")


def base(b):
    return "" if b in ("main", "master") else b


open_prs, merged = [], []
def month_start(back):
    """First day (PT) of the month `back` months before the current one."""
    d = now.astimezone(PT).date()
    y, m = d.year, d.month - back
    while m <= 0:
        y, m = y - 1, m + 12
    return datetime.date(y, m, 1)


start_hist = month_start(HISTORY_MONTHS - 1)
for repo in REPOS:
    for p in graphql(OPEN_Q, f"is:pr is:open author:{ME} repo:{repo}")["nodes"]:
        note = NOTES.get(f"{repo}#{p['number']}", {})
        lh = last_human(p)
        title, comp = clean(p["title"])
        rec = dict(repo=repo, num=p["number"], url=p["url"], title=title, comp=comp, kind=kind(p["title"], note),
                   base=base(p["baseRefName"]), draft=p["isDraft"], review=p["reviewDecision"] or "", ci=ci(p),
                   conflict=p["mergeable"] == "CONFLICTING", add=p["additions"], dele=p["deletions"],
                   opened=p["createdAt"], updated=p["updatedAt"], who=lh[1] if lh else "",
                   when=lh[0] if lh else "", quiet=(now - ts(p["updatedAt"])).days,
                   reply=bool(lh and lh[1] != ME and lh[0] > note.get("seen", "")))
        # drafts are parked on purpose: only a reviewer's reply makes one need action
        rec["attn"] = rec["reply"] or (not rec["draft"] and (rec["review"] == "CHANGES_REQUESTED" or rec["ci"] == "fail"
                                                             or rec["conflict"]))
        open_prs.append(rec)
    for p in graphql(MERGED_Q, f"is:pr is:merged author:{ME} repo:{repo} merged:>={start_hist.isoformat()}")["nodes"]:
        title, comp = clean(p["title"])
        merged.append(dict(repo=repo, num=p["number"], url=p["url"], title=title, comp=comp,
                           kind=kind(p["title"], NOTES.get(f"{repo}#{p['number']}", {})),
                           base=base(p["baseRefName"]), merged=p["mergedAt"], add=p["additions"],
                           dele=p["deletions"]))

open_prs.sort(key=lambda r: r["updated"], reverse=True)
open_prs.sort(key=lambda r: (not r["attn"], r["kind"] != "bug"))  # stable: needs-action first, then bugs
merged.sort(key=lambda r: r["merged"], reverse=True)

months = []
d = start_hist
while len(months) < HISTORY_MONTHS:
    months.append((d.year, d.month))
    d = datetime.date(d.year + (d.month == 12), d.month % 12 + 1, 1)
per_month = collections.Counter()
for r in merged:
    m = ts(r["merged"]).astimezone(PT)
    per_month[(m.year, m.month)] += 1
history = [dict(label=datetime.date(y, m, 1).strftime("%b"), full=datetime.date(y, m, 1).strftime("%B %Y"),
                year=y, month=m, n=per_month[(y, m)]) for y, m in months]
chart = history[-CHART_MONTHS:]
cutoff = now - datetime.timedelta(days=MERGED_DAYS)
data = dict(
    updated=now.isoformat(), updated_pt=now.astimezone(PT).strftime("%b %-d, %-I:%M %p PT"),
    me=ME, perf_cap=PERF_CAP, quiet_days=QUIET_DAYS, merged_days=MERGED_DAYS,
    repos=[dict(id=r.split("/")[1].lower(), org=r.split("/")[0], name=r.split("/")[1], full=r) for r in REPOS],
    open=open_prs, merged=merged, merged_recent=sum(ts(r["merged"]) >= cutoff for r in merged), chart=chart,
    history=history)

blob = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
page = (open(os.path.join(HERE, "template.html")).read().replace("/*__DATA__*/null", blob)
        .replace("__JS__", open(os.path.join(HERE, "app.js")).read()))
os.makedirs(OUT, exist_ok=True)
open(os.path.join(OUT, "index.html"), "w").write(page)
print(OUT, dict(open=len(open_prs), review=sum(not r["draft"] for r in open_prs),
                draft=sum(r["draft"] for r in open_prs), attn=sum(r["attn"] for r in open_prs),
                merged=len(merged), merged_30d=data["merged_recent"]))
