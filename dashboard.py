#!/usr/bin/env python3
"""Dashboard of Arist12's upstream PRs: Ready / Pending / Merged per repo, with CI, review and last human activity.
Writes $OUT/index.html (default site/). Status lines come from notes.json."""
import json, os, subprocess, datetime, html, collections

from zoneinfo import ZoneInfo

ENV = dict(os.environ)
if "GITHUB_ACTIONS" not in ENV:  # local run: Arist12's gh config
    ENV["GH_CONFIG_DIR"] = os.path.expanduser("~/.config/gh-arist12"); ENV.pop("GH_TOKEN", None)
NOTES = json.load(open(os.environ.get("NOTES", os.path.join(os.path.dirname(os.path.abspath(__file__)), "notes.json"))))
OUT = os.environ.get("OUT", "site")
REPOS = ["ROCm/aiter", "ROCm/FlyDSL", "sgl-project/sglang", "sgl-project/sgl-amd-mono", "ROCm/mori"]
ME = "Arist12"
BOTS = ("bot", "github-actions", "copilot", "mintlify", "coderabbit")
BOT_LOGINS = {"claude"}  # review apps whose login has no "bot"


def gh(*a):
    r = subprocess.run(["gh", *a], env=ENV, capture_output=True, text=True)
    return json.loads(r.stdout or "null")


def human(login):
    return login and login not in BOT_LOGINS and not any(b in login.lower() for b in BOTS)


def activity(d):
    ev = [(c["createdAt"], c["author"]["login"]) for c in d.get("comments", []) if human(c["author"]["login"])]
    ev += [(r["submittedAt"], r["author"]["login"]) for r in d.get("reviews", []) if r.get("submittedAt") and human(r["author"]["login"])]
    return max(ev) if ev else None


GATES = ("pr-gate", "pr-test-finish")  # sglang: red until a maintainer adds run-ci; not a test failure


def ci(d):
    checks = d.get("statusCheckRollup") or []
    states = [(c.get("conclusion") or c.get("state") or "").upper() for c in checks]
    bad = [c.get("name") or c.get("context") or "" for c, s in zip(checks, states) if s in ("FAILURE", "ERROR", "TIMED_OUT")]
    if bad and all(b.endswith("finish") or any(g in b for g in GATES) for b in bad): return "needs run-ci"
    if bad: return "red"
    if any(s in ("PENDING", "IN_PROGRESS", "QUEUED", "") for s in states) and states: return "running"
    return "green" if states else "-"


rows = collections.defaultdict(lambda: {"ready": [], "pending": [], "merged": []})
def search(repo, *state):  # per repo, so PRs elsewhere never crowd out the limit
    return gh("search", "prs", "--author", ME, "--repo", repo, *state, "--limit", "200",
              "--json", "repository,number,title,url,closedAt") or []


for p in [p for repo in REPOS for p in search(repo, "--state", "open")]:
    repo, num = p["repository"]["nameWithOwner"], p["number"]
    d = gh("pr", "view", str(num), "-R", repo, "--json",
           "title,url,isDraft,updatedAt,reviewDecision,statusCheckRollup,comments,reviews,additions,deletions")
    act = activity(d); note = NOTES.get(f"{repo}#{num}", {})
    rows[repo]["pending" if d["isDraft"] else "ready"].append(dict(
        num=num, url=d["url"], title=d["title"], kind=note.get("class", "perf"), status=note.get("next", ""),
        review=(d.get("reviewDecision") or "").replace("_", " ").lower(), ci=ci(d),
        size=f"+{d['additions']}/-{d['deletions']}", last=act, ours=(act is None or act[1] == ME or act[0] <= note.get("seen", ""))))
for p in [p for repo in REPOS for p in search(repo, "--merged")]:
    rows[p["repository"]["nameWithOwner"]]["merged"].append(
        dict(num=p["number"], url=p["url"], title=p["title"], date=(p.get("closedAt") or "")[:10]))

now = datetime.datetime.now(datetime.timezone.utc)
pt = now.astimezone(ZoneInfo("America/Los_Angeles"))
def ago(ts):
    if not ts: return ""
    h = (now - datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))).total_seconds() / 3600
    return f"{int(h)}h ago" if h < 48 else f"{int(h / 24)}d ago"

E = html.escape
def card(r, section):
    if section == "merged":
        return f'<li class="pr"><a href="{r["url"]}">#{r["num"]}</a> {E(r["title"])}<span class="meta">{r["date"]}</span></li>'
    last = r["last"]; who = (f'{E(last[1])} · {ago(last[0])}' if last else "no human activity yet")
    flag = '' if r["ours"] else '<span class="tag attn">reply due</span>'
    return (f'<li class="pr"><div class="top"><a href="{r["url"]}">#{r["num"]}</a> <span class="t">{E(r["title"])}</span></div>'
            f'<div class="meta"><span class="tag {r["kind"]}">{r["kind"]}</span><span class="tag ci-{r["ci"].replace(" ", "-")}">CI {r["ci"]}</span>'
            f'{"<span class=tag>" + E(r["review"]) + "</span>" if r["review"] else ""}<span class="sz">{r["size"]}</span>{flag}'
            f'<span class="who">last: {who}</span></div>'
            f'{"<div class=st>" + E(r["status"]) + "</div>" if r["status"] else ""}</li>')

tot = {k: sum(len(rows[r][k]) for r in REPOS) for k in ("ready", "pending", "merged")}
due = sum(1 for r in REPOS for x in rows[r]["ready"] + rows[r]["pending"] if not x["ours"])
parts = [f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Upstream PRs</title>
<style>
:root{{--bg:#f7f8fa;--card:#fff;--ink:#1f2328;--mut:#656d76;--line:#e5e7eb;--blue:#2563eb;--green:#16a34a;--amber:#d97706;--red:#dc2626}}
body{{margin:0;background:var(--bg);font:14px/1.45 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:var(--ink)}}
header{{padding:22px 32px 8px}} h1{{margin:0;font-size:22px}} .sub{{color:var(--mut);margin-top:4px}}
.kpis{{display:flex;gap:12px;padding:10px 32px 4px}} .kpi{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 16px;min-width:110px}}
.kpi b{{display:block;font-size:22px}} .kpi span{{color:var(--mut);font-size:12px}}
.repo{{background:var(--card);border:1px solid var(--line);border-radius:12px;margin:14px 32px;padding:14px 18px}}
.repo h2{{margin:0 0 10px;font-size:16px}} .cols{{display:grid;grid-template-columns:1.2fr 1fr .9fr;gap:16px}}
.col h3{{margin:0 0 6px;font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--mut)}}
ul{{list-style:none;margin:0;padding:0}} .pr{{padding:7px 0;border-top:1px solid var(--line)}} .pr:first-child{{border-top:0}}
a{{color:var(--blue);text-decoration:none;font-weight:600}} .t{{font-weight:500}}
.meta{{color:var(--mut);font-size:12px;margin-top:3px;display:flex;flex-wrap:wrap;gap:6px;align-items:center}}
.tag{{border:1px solid var(--line);border-radius:999px;padding:0 7px;font-size:11px}} .bugfix{{color:var(--green);border-color:#bbf7d0}}
.perf{{color:var(--blue);border-color:#bfdbfe}} .ci-green{{color:var(--green)}} .ci-red{{color:var(--red)}} .ci-running{{color:var(--amber)}} .ci-needs-run-ci{{color:var(--mut)}}
@media (max-width:900px){{.cols{{grid-template-columns:1fr}} .repo,header,.kpis{{margin-left:12px;margin-right:12px;padding-left:12px;padding-right:12px}} .kpis{{flex-wrap:wrap}}}}
.attn{{background:#fef3c7;border-color:#fde68a;color:#92400e}} .st{{font-size:12px;margin-top:3px}} .empty{{color:var(--mut);font-size:12px}}
</style><header><h1>Upstream PRs</h1><div class="sub">author Arist12 · updated {pt:%Y-%m-%d %H:%M} PT · refreshed hourly · at most 4 perf PRs in review per repo</div></header>
<div class="kpis"><div class="kpi"><b>{tot["ready"]}</b><span>ready for review</span></div><div class="kpi"><b>{tot["pending"]}</b><span>pending (draft)</span></div>
<div class="kpi"><b>{tot["merged"]}</b><span>merged</span></div><div class="kpi"><b>{due}</b><span>reply due</span></div></div>"""]
for repo in REPOS:
    g = rows[repo]
    cols = []
    for sec, label in (("ready", "Ready"), ("pending", "Pending"), ("merged", "Merged")):
        items = sorted(g[sec], key=lambda x: x.get("date") or "", reverse=True) if sec == "merged" else g[sec]
        body = "".join(card(x, sec) for x in items[:12]) or '<li class="empty">none</li>'
        cols.append(f'<div class="col"><h3>{label} ({len(g[sec])})</h3><ul>{body}</ul></div>')
    perf_ready = sum(1 for x in g["ready"] if x["kind"] == "perf")
    parts.append(f'<section class="repo"><h2>{repo} <span class="tag">{perf_ready}/4 perf in review</span></h2><div class="cols">{"".join(cols)}</div></section>')
os.makedirs(OUT, exist_ok=True)
open(f"{OUT}/index.html", "w").write("\n".join(parts))
print(OUT, tot, "reply due", due)
