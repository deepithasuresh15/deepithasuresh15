"""Render a small pastel-blue SVG from actual public GitHub daily contributions.

Local use reads GitHub's public contribution calendar without a credential.
GitHub Actions may supply its short-lived repo token for the official GraphQL API;
if that request fails, the public calendar is used instead. Never print a token.
"""
import argparse
from datetime import date, datetime, time, timedelta, timezone
from html import escape
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
from urllib.parse import quote
from urllib.request import Request, urlopen

class CalendarParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.dates = {}
        self.labels = {}
        self.target = None
        self.parts = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "td" and a.get("data-date") and a.get("id"):
            self.dates[a["id"]] = a["data-date"]
        elif tag == "tool-tip" and a.get("for"):
            self.target = a["for"]
            self.parts = []

    def handle_data(self, data):
        if self.target is not None:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "tool-tip" and self.target is not None:
            self.labels[self.target] = "".join(self.parts).strip()
            self.target = None
            self.parts = []

    def counts(self):
        result = {}
        for key, day in self.dates.items():
            label = self.labels.get(key, "")
            match = re.match(r"^([\d,]+) contributions?\b", label, re.IGNORECASE)
            if match:
                result[day] = int(match.group(1).replace(",", ""))
            elif re.match(r"^No contributions?\b", label, re.IGNORECASE):
                result[day] = 0
        return result


def fetch_public_calendar(username):
    url = "https://github.com/users/" + quote(username, safe="") + "/contributions"
    req = Request(url, headers={"User-Agent": "Public-GitHub-Contribution-Graph"})
    with urlopen(req, timeout=25) as response:
        parser = CalendarParser()
        parser.feed(response.read().decode("utf-8"))
    counts = parser.counts()
    if not counts:
        raise ValueError("Public contribution calendar returned no count values")
    return counts


def fetch_graphql(username, start, end, token):
    query = """query($login:String!,$from:DateTime!,$to:DateTime!) {
      user(login:$login) {
        contributionsCollection(from:$from,to:$to) {
          contributionCalendar { weeks { contributionDays { date contributionCount } } }
        }
      }
    }"""
    variables = {
        "login": username,
        "from": datetime.combine(start, time.min, tzinfo=timezone.utc).isoformat(),
        "to": datetime.combine(end, time.max, tzinfo=timezone.utc).isoformat(),
    }
    req = Request(
        "https://api.github.com/graphql",
        json.dumps({"query": query, "variables": variables}).encode("utf-8"),
        {"Authorization": "Bearer " + token, "Content-Type": "application/json",
         "User-Agent": "Public-GitHub-Contribution-Graph"},
    )
    with urlopen(req, timeout=25) as response:
        data = json.load(response)
    if data.get("errors"):
        raise ValueError("GraphQL contribution query unavailable")
    weeks = data["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
    return {d["date"]: int(d["contributionCount"]) for w in weeks for d in w["contributionDays"]}


def get_counts(username, start, end):
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        try:
            counts = fetch_graphql(username, start, end, token)
            if any((start + timedelta(days=i)).isoformat() not in counts for i in range((end-start).days+1)):
                raise ValueError('Incomplete GraphQL contribution dates')
            return counts
        except Exception:
            print("GraphQL calendar unavailable; using the public contribution calendar.")
    return fetch_public_calendar(username)


def render(days, counts):
    # Missing data is a failure, not a fabricated zero.
    if any(day.isoformat() not in counts for day in days):
        raise ValueError("Missing contribution calendar dates; no graph generated")
    vals = [counts[day.isoformat()] for day in days]
    if any(v < 0 for v in vals):
        raise ValueError("Invalid contribution count")
    maximum = max(vals)
    total = sum(vals)
    active = sum(v > 0 for v in vals)
    top, bottom, left, right = 112, 244, 82, 931
    scale = max(1, maximum)
    points = [(left + i * (right-left) / max(1, len(days)-1), bottom - v * (bottom-top) / scale) for i, v in enumerate(vals)]
    line = "M " + " L ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    area = line + f" L {right},{bottom} L {left},{bottom} Z"
    grid = []
    levels = sorted(set([0, maximum // 2, maximum] if maximum else [0, 1]))
    for value in levels:
        y = bottom - value * (bottom-top) / scale
        grid.append(f'<path d="M{left},{y:.1f}H{right}" stroke="#D1E5F0" stroke-width="1" stroke-dasharray="4 6"/><text x="{left-12}" y="{y+4:.1f}" text-anchor="end" font-size="12" fill="#55717F">{value}</text>')
    labels = []
    for i in sorted(set([0, 14, 29, 44, len(days)-1])):
        if i >= len(days): continue
        x, _ = points[i]
        anchor = "start" if i == 0 else "end" if i == len(days)-1 else "middle"
        labels.append(f'<text x="{x:.1f}" y="267" font-size="11" text-anchor="{anchor}" fill="#55717F">{escape(days[i].strftime("%b %d"))}</text>')
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="#72A9C8" stroke="#F5FAFF" stroke-width="1.5"><title>{escape(day.isoformat())}: {value} contributions</title></circle>' for (x,y),day,value in zip(points,days,vals) if value>0)
    period = f"{days[0].isoformat()} to {days[-1].isoformat()}"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 302" role="img" aria-labelledby="title desc">
<title id="title">Public GitHub contribution activity, last {len(days)} days</title><desc id="desc">{total} contributions on {active} active days, peak {maximum}; {period}. Actual public GitHub calendar values.</desc>
<defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#A8D6F5" stop-opacity=".7"/><stop offset="1" stop-color="#C8E8FA" stop-opacity=".12"/></linearGradient></defs>
<rect x="1" y="1" width="958" height="300" rx="20" fill="#F5FAFF" stroke="#C8E8FA" stroke-width="2"/>
<g font-family="Segoe UI,Arial,sans-serif"><text x="31" y="37" font-family="Georgia,serif" font-size="24" font-weight="700" fill="#25343D">Public contribution activity</text><text x="31" y="59" font-size="12" fill="#55717F">Last {len(days)} calendar days  ·  GitHub-reported public contributions</text>
<g text-anchor="end"><text x="918" y="32" font-size="22" font-weight="700" fill="#517B93">{total}</text><text x="918" y="50" font-size="10" fill="#55717F">CONTRIBUTIONS</text><text x="795" y="32" font-size="22" font-weight="700" fill="#517B93">{active}</text><text x="795" y="50" font-size="10" fill="#55717F">ACTIVE DAYS</text></g>
<path d="M31 77H929" stroke="#D1E5F0"/>{''.join(grid)}<path d="{area}" fill="url(#area)"/><path d="{line}" fill="none" stroke="#79AFCB" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>{dots}{''.join(labels)}
<text x="32" y="286" font-size="10" fill="#55717F">Source: public GitHub contribution calendar · Updated {days[-1].isoformat()}</text></g></svg>'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--username", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--days", type=int, default=60)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", args.username) or not 2 <= args.days <= 90:
        raise ValueError("Invalid username/day range")
    end = datetime.now(timezone.utc).date()
    start = end - timedelta(days=args.days - 1)
    days = [start + timedelta(days=i) for i in range(args.days)]
    counts = get_counts(args.username, start, end)
    svg = render(days, counts)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(svg, encoding="utf-8")
    print(f"Generated {len(days)}-day public contribution graph; {sum(counts[d.isoformat()] for d in days)} contributions")
if __name__ == "__main__":
    main()
