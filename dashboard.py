#!/usr/bin/env python3
"""Dashboard of Arist12's upstream PRs, built from the GitHub API alone.

Writes $OUT/index.html (default site/). notes.json is optional: per PR it may override the type ("class") or mark
activity as handled ("seen", an ISO time), nothing else. Everything on the page is derived from GitHub state.
"""
import collections
import datetime
import html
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
REPOS = ["ROCm/aiter", "ROCm/FlyDSL", "sgl-project/sglang", "sgl-project/sgl-amd-mono", "ROCm/mori"]
ME = "Arist12"
PERF_CAP = 4
QUIET_DAYS = 21
BOT_WORDS = ("bot", "github-actions", "copilot", "mintlify", "coderabbit")
BOT_LOGINS = {"claude"}  # review apps whose login has no "bot"
GATES = ("pr-gate",)  # sglang: red until a maintainer adds run-ci; its *-finish jobs follow

now = datetime.datetime.now(datetime.timezone.utc)
pt = now.astimezone(ZoneInfo("America/Los_Angeles"))
E = html.escape


def gh(*a):
    r = subprocess.run(["gh", *a], env=ENV, capture_output=True, text=True)
    return json.loads(r.stdout or "null")


def ts(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def ago(t):
    if not t:
        return ""
    h = (now - t).total_seconds() / 3600
    return "now" if h < 1 else f"{int(h)}h" if h < 48 else f"{int(h / 24)}d"


def human(login):
    return bool(login) and login not in BOT_LOGINS and not any(b in login.lower() for b in BOT_WORDS)


def last_human(d):
    ev = [(c["createdAt"], c["author"]["login"]) for c in d.get("comments", []) if human(c["author"]["login"])]
    ev += [(r["submittedAt"], r["author"]["login"]) for r in d.get("reviews", [])
           if r.get("submittedAt") and human(r["author"]["login"])]
    return max(ev) if ev else None


def ci(d):
    checks = d.get("statusCheckRollup") or []
    states = [(c.get("conclusion") or c.get("state") or "").upper() for c in checks]
    bad = [c.get("name") or c.get("context") or "" for c, s in zip(checks, states)
           if s in ("FAILURE", "ERROR", "TIMED_OUT")]
    if bad and all(b.endswith("finish") or any(g in b for g in GATES) for b in bad):
        return "gated"
    if bad:
        return "fail"
    if any(s in ("PENDING", "IN_PROGRESS", "QUEUED", "") for s in states):
        return "running"
    return "pass" if states else "none"


TAG_RE = re.compile(r"^\s*(\[[^\]]*\]\s*)+")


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
    comp = [c for c in re.findall(r"\[([^\]]+)\]", TAG_RE.match(title).group(0))] if TAG_RE.match(title) else []
    comp = [c for c in comp if c.lower() not in ("perf", "bugfix", "fix", "feature", "amd", "mi355x", "rocm")]
    t = TAG_RE.sub("", title)
    m = re.match(r"^(\w+)\(([^)]*)\):\s*", t)
    if m:
        comp = comp or [m.group(2)]
        t = t[m.end():]
    return t, (comp[0] if comp else "")


def search(repo, *state):  # per repo, so PRs elsewhere never crowd out the limit
    return gh("search", "prs", "--author", ME, "--repo", repo, *state, "--limit", "200",
              "--json", "repository,number,title,url,closedAt") or []


rows = collections.defaultdict(lambda: {"review": [], "draft": [], "merged": []})
for repo in REPOS:
    for p in search(repo, "--state", "open"):
        num = p["number"]
        d = gh("pr", "view", str(num), "-R", repo, "--json",
               "title,url,isDraft,createdAt,updatedAt,reviewDecision,statusCheckRollup,comments,reviews,"
               "additions,deletions,mergeable")
        note = NOTES.get(f"{repo}#{num}", {})
        lh = last_human(d)
        seen = note.get("seen", "")
        title, comp = clean(d["title"])
        quiet = (now - ts(d["updatedAt"])).days
        rows[repo]["draft" if d["isDraft"] else "review"].append(dict(
            num=num, url=d["url"], title=title, comp=comp, kind=kind(d["title"], note),
            review=d.get("reviewDecision") or "", ci=ci(d), conflict=d.get("mergeable") == "CONFLICTING",
            add=d["additions"], dele=d["deletions"], created=ts(d["createdAt"]), updated=ts(d["updatedAt"]),
            who=lh[1] if lh else "", when=ts(lh[0]) if lh else None, quiet=quiet,
            reply=bool(lh and lh[1] != ME and lh[0] > seen)))
    for p in search(repo, "--merged"):
        title, comp = clean(p["title"])
        rows[repo]["merged"].append(dict(num=p["number"], url=p["url"], title=title,
                                         kind=kind(p["title"], {}), date=ts(p.get("closedAt"))))
    rows[repo]["merged"].sort(key=lambda x: x["date"] or now, reverse=True)
    rows[repo]["review"].sort(key=lambda x: (x["kind"] != "bug", -(x["updated"].timestamp())))
    rows[repo]["draft"].sort(key=lambda x: -(x["updated"].timestamp()))


def needs_action(r):
    return r["reply"] or r["review"] == "CHANGES_REQUESTED" or r["ci"] == "fail" or r["conflict"]


ICON = {"ok": "✓", "warn": "!", "crit": "✕", "info": "↩", "mute": "·"}


def chip(cls, text):
    return f'<span class="chip s-{cls}"><i>{ICON[cls]}</i>{E(text)}</span>'


CI_TEXT = {"pass": "CI passing", "fail": "CI failing", "running": "CI running", "gated": "CI waits for run-ci",
           "none": "no CI"}


def card(r, draft=False):
    chips = []
    if r["reply"]:
        chips.append(chip("info", "reply due"))
    if r["review"] == "APPROVED":
        chips.append(chip("ok", "approved"))
    elif r["review"] == "CHANGES_REQUESTED":
        chips.append(chip("warn", "changes requested"))
    if r["ci"] == "fail":
        chips.append(chip("crit", "CI failing"))
    if r["conflict"]:
        chips.append(chip("warn", "conflicts"))
    if not draft and r["quiet"] >= QUIET_DAYS and not chips:
        chips.append(chip("mute", f"quiet {r['quiet']}d"))
    last = f"{E(r['who'])} · {ago(r['when'])} ago" if r["who"] else "no review activity yet"
    size = f'<span class="add">+{r["add"]}</span> <span class="del">−{r["dele"]}</span>'
    comp = f'<span class="comp">{E(r["comp"])}</span>' if r["comp"] else ""
    return (
        f'<a class="pr k-{r["kind"]}" href="{r["url"]}" target="_blank" rel="noopener" data-kind="{r["kind"]}" '
        f'data-attn="{int(needs_action(r))}">'
        f'<div class="pr-top"><span class="num">#{r["num"]}</span>{comp}<span class="tag k-{r["kind"]}"><b></b>'
        f'{r["kind"]}</span></div>'
        f'<div class="pr-title">{E(r["title"])}</div>'
        f'<div class="pr-foot"><span class="chips">{"".join(chips)}</span>'
        f'<span class="upd" title="last updated">{ago(r["updated"])}</span>'
        f'<span class="ci c-{r["ci"]}" title="{CI_TEXT[r["ci"]]}"></span></div>'
        f'<div class="pr-more"><span>{size}</span><span>{CI_TEXT[r["ci"]]}</span><span>last human: {last}</span>'
        f'<span>opened {r["created"]:%b %-d}</span></div></a>')


def merged_row(r):
    return (f'<a class="mrow" href="{r["url"]}" target="_blank" rel="noopener" data-kind="{r["kind"]}" data-attn="0">'
            f'<span class="mdate">{r["date"]:%b %-d}</span><span class="tag k-{r["kind"]}"><b></b>{r["kind"]}</span>'
            f'<span class="mtitle">{E(r["title"])}</span><span class="num">#{r["num"]}</span></a>')


def group(label, items, body, open_):
    if not items:
        return ""
    inner = body
    return (f'<details class="grp"{" open" if open_ else ""}><summary><span class="chev"></span>{label}'
            f'<span class="cnt" data-count>{len(items)}</span></summary>{inner}</details>')


# merges per month, last 6 months (all repos)
months = []
y, m = pt.year, pt.month
for _ in range(6):
    months.append((y, m))
    y, m = (y, m - 1) if m > 1 else (y - 1, 12)
months.reverse()
per_month = collections.Counter()
all_merged = [r for repo in REPOS for r in rows[repo]["merged"] if r["date"]]
for r in all_merged:
    d = r["date"].astimezone(ZoneInfo("America/Los_Angeles"))
    per_month[(d.year, d.month)] += 1
mx = max([per_month[k] for k in months] + [1])
bars = []
W, H, BW = 300, 92, 30
step = W / len(months)
for i, k in enumerate(months):
    v = per_month[k]
    h = max(2, round((H - 38) * v / mx)) if v else 2
    x = round(i * step + (step - BW) / 2)
    y0 = H - 18
    name = datetime.date(k[0], k[1], 1).strftime("%b")
    cur = i == len(months) - 1
    bars.append(f'<g class="bar{" cur" if cur else ""}"><title>{name} {k[0]}: {v} merged</title>'
                f'<rect class="hit" x="{x - 6}" y="0" width="{BW + 12}" height="{H}"/>'
                f'<path d="M{x},{y0} v-{h - 4} q0,-4 4,-4 h{BW - 8} q4,0 4,4 v{h - 4} z"/>'
                f'<text class="ml" x="{x + BW / 2}" y="{H - 4}">{name}</text>'
                + (f'<text class="mv" x="{x + BW / 2}" y="{y0 - h - 5}">{v}</text>' if cur or v == mx else "")
                + '</g>')
chart = f'<svg class="spark" viewBox="0 0 {W} {H}" role="img" aria-label="PRs merged per month">{"".join(bars)}</svg>'

tot_review = sum(len(rows[r]["review"]) for r in REPOS)
tot_draft = sum(len(rows[r]["draft"]) for r in REPOS)
merged_30 = sum(1 for r in all_merged if (now - r["date"]).days <= 30)
attn = sum(1 for repo in REPOS for r in rows[repo]["review"] + rows[repo]["draft"] if needs_action(r))

sections = []
nav = []
for repo in REPOS:
    g = rows[repo]
    org, name = repo.split("/")
    perf = sum(1 for r in g["review"] if r["kind"] == "perf")
    slots = "".join(f'<i class="{"on" if i < perf else ""}"></i>' for i in range(PERF_CAP))
    open_any = bool(g["review"] or g["draft"])
    rec = g["merged"][:8]
    body = (group("In review", g["review"], f'<div class="grid">{"".join(card(r) for r in g["review"])}</div>', True)
            + group("Draft", g["draft"], f'<div class="grid">{"".join(card(r, True) for r in g["draft"])}</div>',
                    False)
            + group("Recently merged", rec,
                    f'<div class="mlist">{"".join(merged_row(r) for r in rec)}</div>'
                    + (f'<a class="more" href="https://github.com/{repo}/pulls?q=is%3Apr+author%3A{ME}+is%3Amerged" '
                       f'target="_blank" rel="noopener">All {len(g["merged"])} merged on GitHub →</a>'
                       if len(g["merged"]) > len(rec) else ""), False))
    nav.append(f'<a href="#{name}">{name}<span>{len(g["review"]) + len(g["draft"])}</span></a>')
    if not body:
        body = '<div class="empty">Nothing open or merged yet.</div>'
    sections.append(
        f'<section class="repo" id="{name}"><details class="repo-d"{" open" if open_any else ""}>'
        f'<summary class="repo-h"><span class="chev"></span><h2><span class="org">{org} /</span> {name}</h2>'
        f'<span class="stats"><span>{len(g["review"])} in review</span><span>{len(g["draft"])} draft</span>'
        f'<span>{len(g["merged"])} merged</span>'
        f'<span class="slots" title="perf PRs in review: {perf} of {PERF_CAP}">{slots}<em>perf {perf}/{PERF_CAP}</em>'
        f'</span></span></summary><div class="repo-b">{body}</div></details></section>')

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Upstream PRs</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Newsreader:opsz,wght@6..72,400;6..72,500&display=swap" rel="stylesheet">
<style>
:root{color-scheme:light;
 --bg:#faf9f5;--surface:#ffffff;--sunk:#f3f1ea;--line:#e8e5da;--line-2:#d8d4c6;
 --ink:#1f1e1d;--ink-2:#5e5d59;--ink-3:#8f8c84;--accent:#d97757;
 --bug:#c4614a;--perf:#009485;--feature:#8e5fc4;--other:#a3a097;
 --ok:#2f7d4f;--ok-bg:#e9f3ec;--warn:#8a5a12;--warn-bg:#fbf1dd;--crit:#a3352a;--crit-bg:#fbe7e3;
 --info:#7a4a9e;--info-bg:#f1eaf7;--mute-bg:#efede6;
 --shadow:0 1px 2px rgba(31,30,29,.04),0 8px 24px -12px rgba(31,30,29,.18)}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;
 --bg:#1c1b19;--surface:#252421;--sunk:#201f1c;--line:#34322e;--line-2:#44423c;
 --ink:#f0eee6;--ink-2:#c3c0b5;--ink-3:#8f8c84;--accent:#e08a6c;
 --bug:#d9775f;--perf:#2bb3a2;--feature:#a988d6;--other:#7d7a72;
 --ok:#8fcfa4;--ok-bg:#24352a;--warn:#e7c07a;--warn-bg:#3a3020;--crit:#ef9a8c;--crit-bg:#3d2622;
 --info:#c9a6e6;--info-bg:#30273a;--mute-bg:#2d2c28;--shadow:0 1px 2px rgba(0,0,0,.3),0 8px 24px -12px rgba(0,0,0,.6)}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 Inter,system-ui,-apple-system,Segoe UI,sans-serif;
 -webkit-font-smoothing:antialiased}
.wrap{max-width:1180px;margin:0 auto;padding:44px 28px 80px}
header{display:flex;justify-content:space-between;align-items:flex-end;gap:24px;flex-wrap:wrap}
.mark{width:10px;height:10px;border-radius:50%;background:var(--accent);display:inline-block;margin-right:10px;
 transform:translateY(-4px)}
h1{font:500 38px/1.1 Newsreader,Georgia,serif;letter-spacing:-.01em;margin:0}
.sub{color:var(--ink-2);margin-top:10px}
.sub b{font-weight:500;color:var(--ink)}
.top{display:grid;grid-template-columns:repeat(4,minmax(0,1fr)) minmax(0,1.6fr);gap:14px;margin:30px 0 26px}
.tile{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:16px 18px;display:flex;
 flex-direction:column;justify-content:space-between;min-height:104px}
.tile .lbl{color:var(--ink-2);font-size:13px}
.tile .val{font-size:34px;font-weight:600;letter-spacing:-.02em;line-height:1}
.tile .val small{font-size:13px;font-weight:400;color:var(--ink-3);margin-left:6px;letter-spacing:0}
.tile.attn .val{color:var(--ink)}
.tile.attn.hot{background:var(--warn-bg);border-color:transparent}
.tile.chart{padding:12px 16px 8px}
.spark{width:100%;height:84px;display:block}
.spark path{fill:#e4ddd0}.spark .cur path{fill:var(--accent)}.spark .hit{fill:transparent}
.spark .bar:hover path{fill:#cdbfa9}.spark .cur:hover path{fill:#c4613f}
.spark text{font:11px Inter,sans-serif;fill:var(--ink-3);text-anchor:middle}
.spark .mv{fill:var(--ink-2);font-weight:600}
@media (prefers-color-scheme:dark){.spark path{fill:#3d3a34}.spark .bar:hover path{fill:#55514a}}
.bar-row{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;margin-bottom:18px}
.filters{display:flex;gap:6px;background:var(--sunk);border:1px solid var(--line);border-radius:999px;padding:4px}
.filters button{all:unset;cursor:pointer;padding:6px 14px;border-radius:999px;color:var(--ink-2);font-weight:500;
 font-size:13px;transition:background .15s,color .15s}
.filters button:hover{color:var(--ink)}
.filters button.on{background:var(--ink);color:var(--bg)}
.filters button .d{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:7px;vertical-align:1px}
.jump{display:flex;gap:4px;flex-wrap:wrap}
.jump a{color:var(--ink-2);text-decoration:none;font-size:13px;padding:6px 10px;border-radius:8px}
.jump a:hover{background:var(--sunk);color:var(--ink)}
.jump a span{color:var(--ink-3);margin-left:6px;font-variant-numeric:tabular-nums}
.tools{display:flex;gap:10px}.tools button{all:unset;cursor:pointer;font-size:13px;color:var(--ink-3)}
.tools button:hover{color:var(--ink)}
.repo{background:var(--surface);border:1px solid var(--line);border-radius:18px;margin-bottom:16px;
 scroll-margin-top:16px}
summary{list-style:none;cursor:pointer}summary::-webkit-details-marker{display:none}
.repo-h{display:flex;align-items:center;gap:14px;padding:18px 22px;flex-wrap:wrap}
.repo-h h2{font:500 24px/1.2 Newsreader,Georgia,serif;margin:0;flex:1;min-width:200px}
.repo-h .org{color:var(--ink-3);font-weight:400}
.stats{display:flex;gap:16px;align-items:center;color:var(--ink-2);font-size:13px;flex-wrap:wrap}
.slots{display:inline-flex;gap:3px;align-items:center}
.slots i{width:14px;height:6px;border-radius:3px;background:var(--mute-bg);border:1px solid var(--line-2)}
.slots i.on{background:var(--perf);border-color:var(--perf)}
.slots em{font-style:normal;color:var(--ink-3);margin-left:6px;font-size:12px}
.chev{width:8px;height:8px;border-right:1.5px solid var(--ink-3);border-bottom:1.5px solid var(--ink-3);
 transform:rotate(-45deg);transition:transform .2s;flex:none;margin-right:2px}
details[open]>summary>.chev{transform:rotate(45deg) translate(-2px,-2px)}
.repo-b{padding:0 22px 18px}
.grp{border-top:1px solid var(--line);padding-top:4px}
.grp>summary{display:flex;align-items:center;gap:10px;padding:10px 0;font-weight:500;font-size:13px;color:var(--ink-2);
 letter-spacing:.01em}
.grp>summary:hover{color:var(--ink)}
.cnt{background:var(--sunk);border:1px solid var(--line);color:var(--ink-2);border-radius:999px;padding:0 8px;
 font-size:12px;font-variant-numeric:tabular-nums}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:12px;padding:4px 0 12px}
.pr{position:relative;display:flex;flex-direction:column;gap:8px;text-decoration:none;color:inherit;
 background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:14px 16px 12px;
 transition:transform .18s ease,box-shadow .18s ease,border-color .18s ease;overflow:hidden}
.pr::before{content:"";position:absolute;left:0;top:14px;bottom:14px;width:3px;border-radius:0 3px 3px 0;
 background:var(--other);opacity:.85}
.pr.k-bug::before{background:var(--bug)}.pr.k-perf::before{background:var(--perf)}
.pr.k-feature::before{background:var(--feature)}
.pr:hover{transform:translateY(-2px);box-shadow:var(--shadow);border-color:var(--line-2)}
.pr:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.pr-top{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--ink-3)}
.num{font-variant-numeric:tabular-nums;color:var(--ink-3);font-weight:500}
.comp{border:1px solid var(--line);border-radius:6px;padding:0 6px;font-size:11px;color:var(--ink-2);
 max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tag{margin-left:auto;display:inline-flex;align-items:center;gap:6px;font-size:11.5px;font-weight:500;
 color:var(--ink-2);background:var(--sunk);border-radius:999px;padding:1px 9px 1px 7px}
.tag b{width:7px;height:7px;border-radius:50%;background:var(--other)}
.tag.k-bug b{background:var(--bug)}.tag.k-perf b{background:var(--perf)}.tag.k-feature b{background:var(--feature)}
.pr-title{font-size:14.5px;font-weight:500;line-height:1.4;display:-webkit-box;-webkit-line-clamp:2;
 -webkit-box-orient:vertical;overflow:hidden}
.pr-foot{display:flex;align-items:center;gap:8px;min-height:22px}
.chips{display:flex;gap:6px;flex-wrap:wrap;flex:1}
.chip{display:inline-flex;align-items:center;gap:5px;font-size:11.5px;font-weight:500;border-radius:999px;
 padding:1px 9px 1px 7px}
.chip i{font-style:normal;font-size:10px;font-weight:700}
.s-ok{background:var(--ok-bg);color:var(--ok)}.s-warn{background:var(--warn-bg);color:var(--warn)}
.s-crit{background:var(--crit-bg);color:var(--crit)}.s-info{background:var(--info-bg);color:var(--info)}
.s-mute{background:var(--mute-bg);color:var(--ink-3)}
.upd{font-size:12px;color:var(--ink-3);font-variant-numeric:tabular-nums}
.ci{width:8px;height:8px;border-radius:50%;flex:none;background:var(--other)}
.c-pass{background:#5fa777}.c-fail{background:#d0614f}.c-running{background:#d9a441;animation:pulse 1.6s infinite}
.c-gated,.c-none{background:transparent;border:1.5px solid var(--ink-3)}
@keyframes pulse{50%{opacity:.35}}
.pr-more{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:12px;color:var(--ink-3);max-height:0;opacity:0;
 margin-top:-8px;transition:max-height .25s ease,opacity .2s ease,margin .25s ease}
.pr:hover .pr-more,.pr:focus-visible .pr-more{max-height:60px;opacity:1;margin-top:0}
.add{color:var(--ok)}.del{color:var(--crit)}
.mlist{display:flex;flex-direction:column;padding:2px 0 10px}
.mrow{display:grid;grid-template-columns:64px 78px 1fr auto;align-items:center;gap:12px;padding:8px 10px;
 border-radius:10px;text-decoration:none;color:inherit;transition:background .15s}
.mrow:hover{background:var(--sunk)}
.mrow .tag{margin-left:0;justify-self:start}
.mdate{color:var(--ink-3);font-size:12.5px;font-variant-numeric:tabular-nums}
.mtitle{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.more{display:inline-block;margin:4px 10px 8px;font-size:12.5px;color:var(--ink-2);text-decoration:none}
.more:hover{color:var(--ink)}
.empty{color:var(--ink-3);font-size:13px;padding:2px 0 12px}
.hide{display:none!important}
footer{color:var(--ink-3);font-size:12px;margin-top:28px;text-align:center}
footer a{color:inherit}
@media (max-width:900px){.top{grid-template-columns:repeat(2,1fr)}.tile.chart{grid-column:1/-1}
 .wrap{padding:28px 14px 60px}.mrow{grid-template-columns:52px 1fr auto}.mrow .tag{display:none}}
</style></head>
<body><div class="wrap">
<header><div><h1><span class="mark"></span>Upstream PRs</h1>
<div class="sub">by <b>Arist12</b> · aiter, FlyDSL, SGLang, sgl-amd-mono, MoRI · updated __UPDATED__</div></div></header>
<div class="top">
 <div class="tile"><span class="lbl">In review</span><span class="val">__REVIEW__</span></div>
 <div class="tile"><span class="lbl">Draft</span><span class="val">__DRAFT__</span></div>
 <div class="tile"><span class="lbl">Merged, last 30 days</span><span class="val">__M30__<small>of __MALL__</small></span></div>
 <div class="tile attn__HOT__"><span class="lbl">Needs action</span><span class="val">__ATTN__</span></div>
 <div class="tile chart"><span class="lbl">Merged per month</span>__CHART__</div>
</div>
<div class="bar-row">
 <div class="filters" role="tablist">
  <button class="on" data-f="all">All</button>
  <button data-f="bug"><span class="d" style="background:var(--bug)"></span>Bug</button>
  <button data-f="perf"><span class="d" style="background:var(--perf)"></span>Perf</button>
  <button data-f="attn">Needs action</button>
 </div>
 <nav class="jump">__NAV__</nav>
 <div class="tools"><button data-x="open">Expand all</button><button data-x="close">Collapse all</button></div>
</div>
__SECTIONS__
<footer>Refreshed hourly from the GitHub API · <a href="https://github.com/Arist12/pr-dashboard">source</a></footer>
</div>
<script>
const items=[...document.querySelectorAll('.pr,.mrow')];
function apply(f){items.forEach(el=>{const k=el.dataset.kind,a=el.dataset.attn==='1';
 el.classList.toggle('hide',!(f==='all'||k===f||(f==='attn'&&a)));});
 document.querySelectorAll('.grp').forEach(g=>{const n=g.querySelectorAll('.pr:not(.hide),.mrow:not(.hide)').length;
 g.querySelector('[data-count]').textContent=n;});}
document.querySelectorAll('.filters button').forEach(b=>b.onclick=()=>{
 document.querySelectorAll('.filters button').forEach(x=>x.classList.toggle('on',x===b));apply(b.dataset.f);
 if(b.dataset.f!=='all')document.querySelectorAll('.grp').forEach(g=>{if(g.querySelector('.pr:not(.hide),.mrow:not(.hide)'))g.open=true});});
document.querySelectorAll('.tools button').forEach(b=>b.onclick=()=>document.querySelectorAll('details')
 .forEach(d=>d.open=b.dataset.x==='open'));
</script></body></html>"""

page = (PAGE.replace("__UPDATED__", f"{pt:%b %-d, %-I:%M %p} PT")
        .replace("__REVIEW__", str(tot_review)).replace("__DRAFT__", str(tot_draft))
        .replace("__M30__", str(merged_30)).replace("__MALL__", str(len(all_merged)))
        .replace("__ATTN__", str(attn)).replace("__HOT__", " hot" if attn else "")
        .replace("__CHART__", chart).replace("__NAV__", "".join(nav)).replace("__SECTIONS__", "".join(sections)))
os.makedirs(OUT, exist_ok=True)
open(os.path.join(OUT, "index.html"), "w").write(page)
print(OUT, dict(review=tot_review, draft=tot_draft, merged=len(all_merged), merged_30=merged_30, attn=attn))
