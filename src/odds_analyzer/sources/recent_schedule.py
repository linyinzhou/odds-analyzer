"""Pre-match schedules. TipsterArea dates and kickoff times use UTC."""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from html import unescape
from http.client import HTTPException
from urllib.request import Request, urlopen

BASE = "https://tipsterarea.com"
ALIASES = {
    "sslazio": "lazio", "asroma": "roma", "acmilan": "milan",
    "brightonandhovealbion": "brighton", "coventrycity": "coventry",
    "rcdeportivolacoruna": "deportivolacoruna", "caosasuna": "osasuna",
    "valencia": "巴伦西亚", "nottingham": "诺丁汉",
}


def _text(raw):
    return " ".join(unescape(re.sub("<[^>]+>", " ", raw)).split())


def _load(path):
    with urlopen(Request(BASE + path, headers={"User-Agent": "Mozilla/5.0"}), timeout=8) as response:
        return response.read(2_000_000).decode("utf-8")


def _recent(table, team, target):
    games = {}
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table, re.S):
        cells = [_text(cell) for cell in re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < 5:
            continue
        day, competition, home, score, away = cells[:5]
        title = re.search(r'class="tourn" title="([^,"]+)', row)
        if title:
            competition = _text(title[1])
        if team not in (home, away) or "friendly" in competition.lower():
            continue
        if not re.fullmatch(r"\d+ - \d+", score):
            continue
        played = datetime.strptime(day, "%d.%m.%Y").date()
        if played < target:
            games[played] = dict(date=played.isoformat(), competition=competition,
                                 home=home, away=away, score=score.replace(" ", ""))
    result = []
    following = target
    for day in sorted(games, reverse=True):
        result.append({**games[day], "gap_days": (following - day).days})
        following = day
    return result


def _parse_page(page, kickoff, teams, key):
    if f'itemprop="startDate" content="{kickoff}"' not in page:
        return None
    sections = re.findall(r'<h2>([^<]+) - Last Matches</h2>\s*</div>\s*<table class="games-stat">(.*?)</table>', page, re.S)
    if tuple(key(_text(name)) for name, _ in sections) != teams:
        return None
    target = date.fromisoformat(kickoff[:10])
    schedule = {}
    for side, (name, table) in zip(("home", "away"), sections):
        games = _recent(table, _text(name), target)
        schedule[side] = games[:5]
        schedule[side + "_week_count"] = sum(
            date.fromisoformat(g["date"]) >= target - timedelta(days=7) for g in games
        )
        if games:
            schedule[side + "_pressure"] = _pressure(games, target)
    return schedule


LEVELS = ("low", "normal", "elevated", "high")
LEVELS_ZH = dict(zip(LEVELS, ("低", "正常", "较高", "高")))


def _pressure(games, target):
    """Count prior fixtures only, but include the gap to kickoff in recent runs."""
    rest = max(0, games[0]["gap_days"] - 1)
    result = {"rest_days": rest, "recovery": LEVELS[sum(rest < n for n in (3, 4, 6))]}
    start = target - timedelta(days=14)
    dates = [date.fromisoformat(g["date"]) for g in games]
    if dates[-1] > start:
        return result  # Insufficient history to verify the entire window.
    count = sum(day >= start for day in dates)
    recent = [target, *dates[:5]]
    gaps = [(later - earlier).days for later, earlier in zip(recent, recent[1:])]

    result.update(_cumulative(gaps, count))
    return result


def _cumulative(gaps, count):
    def has_run(length, limit):
        return any(max(gaps[i:i + length]) <= limit for i in range(len(gaps) - length + 1))

    run_level = 3 if has_run(3, 4) else 2 if has_run(4, 5) else 0
    count_level = sum(count >= n for n in (2, 4, 5))
    return dict(matches_14d=count, consecutive_short=bool(run_level),
                cumulative=LEVELS[max(count_level, run_level)])


def refresh_pressure(schedule):
    """Re-evaluate saved pre-match evidence without fetching later results."""
    for side in ("home", "away"):
        games = schedule.get(side, [])
        pressure = schedule.get(side + "_pressure") or {}
        count = pressure.get("matches_14d")
        if games and isinstance(count, int):
            pressure.update(_cumulative([g["gap_days"] for g in games[:5]], count))


def attach_schedules(matches, normalize, load=_load):
    def key(name):
        token = normalize(name)
        return ALIASES.get(token, token)

    days = {}
    for match in matches:
        utc = (match.get("football_data_snapshot") or {}).get("utc_date")
        try:
            if utc:
                kickoff = datetime.fromisoformat(utc.replace("Z", "+00:00")).astimezone(timezone.utc)
            else:
                local = datetime.strptime(str(match.get("kickoff_time")), "%Y-%m-%d %H:%M")
                kickoff = local.replace(tzinfo=timezone(timedelta(hours=8))).astimezone(timezone.utc)
        except ValueError:
            continue
        teams = (key(match["home_team"]), key(match["away_team"]))
        days.setdefault(kickoff.date().isoformat(), {})[(kickoff.strftime("%Y-%m-%dT%H:%M"), teams)] = match

    def fetch(task):
        match, path, kickoff, teams = task
        try:
            data = _parse_page(load(path), kickoff, teams, key)
            if data and (data["home"] or data["away"]):
                match["recent_schedule"] = {**data, "source": BASE + path}
        except (OSError, ValueError, HTTPException) as exc:
            print(f"Schedule unavailable for {path}: {type(exc).__name__}")

    for day, index in days.items():
        try:
            page = load("/matches/date-" + day)
        except (OSError, ValueError, HTTPException) as exc:
            print(f"Schedule unavailable for {day}: {type(exc).__name__}")
            continue
        tasks = []
        for path, body in re.findall(r'<a class="game" href="(/match/[\w-]+)"[^>]*>(.*?)</a>', page, re.S):
            fields = re.findall(r'<span class="(?:time|home|away)">(?:<span>)?([^<]+)', body)
            if len(fields) != 3:
                continue
            kickoff = day + "T" + fields[0]
            teams = tuple(key(_text(name)) for name in fields[1:])
            match = index.get((kickoff, teams))
            if match:
                tasks.append((match, path, kickoff, teams))
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(fetch, tasks))
        complete = sum(all(m.get("recent_schedule", {}).get(side) for side in ("home", "away"))
                       for m in index.values())
        print(f"Recent schedules {day}: {complete}/{len(index)} fixtures with both teams")


def schedule_text(schedule, english=False):
    lines = []
    for side, label in (("home", "Home" if english else "主队"), ("away", "Away" if english else "客队")):
        games = schedule.get(side, [])
        if not games:
            continue
        gap = games[0]["gap_days"]
        rest = max(0, gap - 1)
        summary = (
            f"{label} · {gap} days since last match, {rest} full rest days"
            if english else f"{label} · 距本场 {gap} 天，完整休息日 {rest} 天"
        )
        count = schedule[side + "_week_count"]
        summary += f", {count} in prior 7 days" if english else f"，赛前7天内 {count} 场"
        if pressure := schedule.get(side + "_pressure"):
            recovery = pressure["recovery"]
            total = pressure.get("matches_14d")
            load = pressure.get("cumulative")
            if english:
                summary += f", recovery pressure {recovery}"
                summary += f", {total} in prior 14 days, cumulative pressure {load}" if load else ", 14-day history incomplete"
            else:
                summary += f"，即时恢复压力{LEVELS_ZH[recovery]}"
                summary += f"，近14天比赛 {total} 场，累积赛程压力{LEVELS_ZH[load]}" if load else "，近14天记录不足"
        details = "; ".join(f"{g['date']} {g['competition']} {g['home']} {g['score']} {g['away']}" for g in games)
        lines.append(f"{summary} | {details}")
    heading = "Recent competitive matches (UTC dates, home first)" if english else "近5场正式比赛（UTC日期，主队在前，按日期差计）"
    return "\n" + "\n".join([heading, *lines]) if lines else ""
