#!/usr/bin/env python3
"""Build responsive, self-contained SVGs from GitHub's contribution data."""
import datetime as dt
import html
import io
import json
import os
import re
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
LEVELS = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2, "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}
THEMES = {
    "dark": {"bg": "#0d1117", "panel": "#161b22", "border": "#30363d", "text": "#f0f6fc", "muted": "#9da7b3", "accent": "#56d364", "soft": "#1b3025", "levels": ["#21262d", "#0e4429", "#006d32", "#26a641", "#39d353"]},
    "light": {"bg": "#f6f8fa", "panel": "#ffffff", "border": "#d0d7de", "text": "#182230", "muted": "#526170", "accent": "#137333", "soft": "#ddf4e1", "levels": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"]},
}

def esc(value):
    return html.escape(str(value), quote=True)

def download(url, data=None, token=None):
    headers = {"User-Agent": "congcoderht-profile-readme", "Accept": "application/json" if data else "*/*"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if data:
        headers["Content-Type"] = "application/json"
    with urlopen(Request(url, data=data, headers=headers), timeout=35) as response:
        return response.read()

class CalendarParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.days = []
        self.total = None
        self.heading = False
        self.heading_text = []
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id") == "js-contribution-activity-description":
            self.heading = True
        if tag == "td" and a.get("data-date") and a.get("data-level") is not None:
            self.days.append({"date": a["data-date"], "level": int(a["data-level"])})
    def handle_data(self, value):
        if self.heading:
            self.heading_text.append(value)
    def handle_endtag(self, tag):
        if self.heading and tag == "h2":
            self.heading = False
            m = re.search(r"([\d,]+)\s+contributions?", " ".join(self.heading_text))
            if m:
                self.total = int(m[1].replace(",", ""))

def fetch_calendar(config):
    login = config["username"]
    token = os.environ.get("GITHUB_TOKEN")
    query = """query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks { contributionDays { date contributionLevel } }
          }
        }
      }
    }"""
    if token:
        try:
            payload = json.dumps({"query": query, "variables": {"login": login}}).encode()
            result = json.loads(download("https://api.github.com/graphql", payload, token))
            if result.get("errors"):
                raise RuntimeError("GitHub GraphQL returned errors")
            calendar = result["data"]["user"]["contributionsCollection"]["contributionCalendar"]
            days = [{"date": d["date"], "level": LEVELS[d["contributionLevel"]]} for w in calendar["weeks"] for d in w["contributionDays"]]
            if not days:
                raise ValueError("Empty calendar")
            return {"total": calendar["totalContributions"], "days": days}
        except (KeyError, ValueError, OSError, RuntimeError) as error:
            print(f"GraphQL unavailable ({type(error).__name__}); using the public contribution calendar.")
    parser = CalendarParser()
    parser.feed(download("https://github.com/users/" + quote(login, safe="") + "/contributions").decode("utf-8"))
    if parser.total is None or not parser.days:
        raise RuntimeError("GitHub contribution calendar was not available; previous assets are preserved.")
    return {"total": parser.total, "days": parser.days}

def fetch_portrait(config):
    from PIL import Image
    url = config["avatar_url"]
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != "avatars.githubusercontent.com":
        raise ValueError("Avatar URL must be a public GitHub avatar")
    img = Image.open(io.BytesIO(download(url))).convert("RGB")
    img = img.resize((40, 40), Image.Resampling.LANCZOS).quantize(colors=40).convert("RGB")
    return list(img.getdata())

def fallback_portrait(theme):
    # Honest initial placeholder until the workflow downloads the public avatar.
    glyph_c = ["11111", "10000", "10000", "10000", "11111"]
    glyph_g = ["11111", "10000", "10111", "10001", "11111"]
    a = theme["accent"].lstrip("#")
    p = tuple(int(a[i:i+2], 16) for i in (0,2,4))
    bg = theme["soft"].lstrip("#")
    bg = tuple(int(bg[i:i+2], 16) for i in (0,2,4))
    pixels = []
    for y in range(40):
        for x in range(40):
            lit = False
            for ox, glyph in [(4, glyph_c), (22, glyph_g)]:
                if ox <= x < ox + 15 and 12 <= y < 27:
                    lit |= glyph[(y-12)//3][(x-ox)//3] == "1"
            pixels.append(p if lit else bg)
    return pixels

def pixel_art(portrait, theme):
    groups = defaultdict(list)
    for i, (r,g,b) in enumerate(portrait or fallback_portrait(theme)):
        x, y = i % 40, i // 40
        phase = (x*7+y*11) % 12
        groups[phase, f"#{r:02x}{g:02x}{b:02x}"].append(f"M{x*5} {y*5}h4.6v4.6h-4.6z")
    output = []
    for phase in range(12):
        delay = 0.025 + phase*0.026
        output.append(f'<g><animate attributeName="opacity" values="0.08;0.08;1;1;0.08" keyTimes="0;{delay:.3f};{delay+0.10:.3f};0.94;1" dur="12s" repeatCount="indefinite"/>')
        for (p,color), paths in groups.items():
            if p == phase:
                output.append(f'<path fill="{color}" d="{" ".join(paths)}"/>')
        output.append("</g>")
    return "".join(output)

def hero(config, theme, portrait):
    t = theme
    dots = "".join(f'<rect x="{770+x*15}" y="{28+y*15}" width="10" height="10" rx="2" fill="{t["levels"][(x+y*3)%5]}" opacity=".65"/>' for y in range(4) for x in range(6))
    chips = []
    x = 286
    for label in config["focus"]:
        w = len(label)*7.4+24
        chips.append(f'<rect x="{x}" y="222" width="{w}" height="30" rx="5" fill="{t["soft"]}" stroke="{t["border"]}"/><text x="{x+w/2}" y="241.5" font-size="11.5" font-weight="700" text-anchor="middle" fill="{t["accent"]}">{esc(label)}</text>')
        x += w+9
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 294" width="900" height="294" role="img" aria-labelledby="title desc">
<title id="title">{esc(config["name"])}, {esc(config["headline"])}</title>
<desc id="desc">Animated contribution-grid-inspired pixel profile banner.</desc>
<defs><linearGradient id="shine" x2="1" y2="1"><stop stop-color="{t["soft"]}"/><stop offset="1" stop-color="{t["bg"]}"/></linearGradient></defs>
<rect x="1" y="1" width="898" height="292" rx="15" fill="{t["panel"]}" stroke="{t["border"]}"/>
<rect x="14" y="14" width="872" height="266" rx="11" fill="url(#shine)" opacity=".75"/>
{dots}
<rect x="31" y="39" width="224" height="224" rx="12" fill="{t["bg"]}" stroke="{t["border"]}"/>
<g transform="translate(43 51)">{pixel_art(portrait,t)}</g>
<g font-family="Arial, Helvetica, sans-serif">
<circle cx="295" cy="52" r="4.5" fill="{t["accent"]}"/>
<text x="309" y="56" font-family="monospace" font-size="13" fill="{t["muted"]}">GITHUB / @{esc(config["username"])}</text>
<text x="284" y="111" font-size="42" font-weight="700" letter-spacing="-1" fill="{t["text"]}">{esc(config["name"])}</text>
<text x="286" y="151" font-size="23" font-weight="600" fill="{t["accent"]}">{esc(config["headline"])}</text>
<text x="286" y="184" font-size="16" fill="{t["muted"]}">{esc(config["subheading"])}</text>
<line x1="286" x2="860" y1="205" y2="205" stroke="{t["border"]}"/>
{"".join(chips)}
</g>
</svg>'''

def activity(data, theme):
    t = theme
    parsed = sorted(((dt.date.fromisoformat(d["date"]), int(d["level"])) for d in data["days"]), key=lambda d:d[0])
    start = parsed[0][0]
    end = parsed[-1][0]
    sunday = start - dt.timedelta(days=(start.weekday()+1)%7)
    blocks = []
    months = {}
    for date, level in parsed:
        col = (date-sunday).days//7
        row = (date.weekday()+1)%7
        if not 0 <= level <= 4:
            raise ValueError("Invalid contribution level")
        if date.day <= 7:
            months.setdefault(date.strftime("%b"), col)
        blocks.append(f'<rect x="{185+col*12.8:.1f}" y="{70+row*13:.1f}" width="10.6" height="10.8" rx="2.2" fill="{t["levels"][level]}"><title>{date.isoformat()}</title></rect>')
    month_text = []
    last = -100
    for name,col in sorted(months.items(),key=lambda v:v[1]):
        pos = 185+col*12.8
        if pos-last>36 and pos<858:
            month_text.append(f'<text x="{pos:.1f}" y="61" font-size="11" fill="{t["muted"]}">{name}</text>')
            last = pos
    legend = "".join(f'<rect x="{760+i*15}" y="179" width="11" height="11" rx="2" fill="{c}"/>' for i,c in enumerate(t["levels"]))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 210" width="900" height="210" role="img" aria-labelledby="title desc">
<title id="title">GitHub contribution activity</title>
<desc id="desc">{data["total"]} contributions, {start.isoformat()} to {end.isoformat()}.</desc>
<rect x="1" y="1" width="898" height="208" rx="14" fill="{t["panel"]}" stroke="{t["border"]}"/>
<g font-family="Arial, Helvetica, sans-serif">
<text x="25" y="32" font-size="15" font-weight="700" fill="{t["text"]}">CONTRIBUTION ACTIVITY</text>
<text x="875" y="32" font-size="12" text-anchor="end" fill="{t["muted"]}">{start.isoformat()} — {end.isoformat()}</text>
<text x="25" y="94" font-size="45" font-weight="700" fill="{t["accent"]}">{data["total"]:,}</text>
<text x="26" y="116" font-size="14" fill="{t["text"]}">contributions</text>
<text x="26" y="138" font-size="12" fill="{t["muted"]}">Last 12 months</text>
<line x1="167" x2="167" y1="49" y2="159" stroke="{t["border"]}"/>
{"".join(month_text)}{"".join(blocks)}
<text x="25" y="185" font-size="11" fill="{t["muted"]}">Data from GitHub</text>
<text x="745" y="188" font-size="10" fill="{t["muted"]}" text-anchor="end">Less</text>{legend}<text x="839" y="188" font-size="10" fill="{t["muted"]}">More</text>
</g></svg>'''

def build(config, data, portrait=None):
    outputs = {}
    for name,theme in THEMES.items():
        outputs[f"profile-{name}.svg"] = hero(config,theme,portrait)
        outputs[f"activity-{name}.svg"] = activity(data,theme)
    for svg in outputs.values():
        ET.fromstring(svg)
    return outputs

def main():
    config = json.loads((ROOT / "profile/config.json").read_text(encoding="utf-8"))
    data = fetch_calendar(config)
    portrait = fetch_portrait(config)
    for filename, svg in build(config, data, portrait).items():
        path = ROOT / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(svg + "\n", encoding="utf-8")
    print(f"Rendered {len(data['days'])} contribution days and a 40×40 portrait.")

if __name__ == "__main__":
    main()
