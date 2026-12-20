import json
import math
import os
import urllib.request
from datetime import datetime, timedelta, timezone

CAIRO_TZ = timezone(timedelta(hours=2))
NOW = datetime.now(CAIRO_TZ)
TODAY = NOW.strftime("%Y-%m-%d")
TOMORROW = (NOW + timedelta(days=1)).strftime("%Y-%m-%d")

THESPORTSDB_LEAGUES = {
    "4328": "الدوري الإنجليزي",
    "4335": "الدوري الإسباني",
    "4332": "الدوري الإيطالي",
    "4331": "الدوري الألماني",
    "4334": "الدوري الفرنسي",
    "4480": "دوري أبطال أوروبا",
    "4481": "الدوري الأوروبي",
}

FOOTBALL_DATA_COMPETITIONS = {
    "PL": "الدوري الإنجليزي",
    "PD": "الدوري الإسباني",
    "SA": "الدوري الإيطالي",
    "BL1": "الدوري الألماني",
    "FL1": "الدوري الفرنسي",
    "CL": "دوري أبطال أوروبا",
}


def fetch_json(url, headers=None):
    base_headers = {"User-Agent": "Mozilla/5.0"}
    if headers:
        base_headers.update(headers)
    req = urllib.request.Request(url, headers=base_headers)
    with urllib.request.urlopen(req, timeout=15) as res:
        return json.loads(res.read().decode("utf-8"))


def poisson(k, lam):
    return (math.pow(lam, k) * math.exp(-lam)) / math.factorial(k)


def calculate_markets(l_home, l_away):
    p_h = p_d = p_a = o15 = o25 = o35 = btts = 0.0
    scores = []

    for i in range(7):
        for j in range(7):
            p = poisson(i, l_home) * poisson(j, l_away)
            if i > j:
                p_h += p
            elif i == j:
                p_d += p
            else:
                p_a += p

            if i + j > 1.5:
                o15 += p
            if i + j > 2.5:
                o25 += p
            if i + j > 3.5:
                o35 += p
            if i > 0 and j > 0:
                btts += p

            scores.append({"score": f"{i}-{j}", "prob": p})

    scores.sort(key=lambda x: x["prob"], reverse=True)

    markets = [
        {"name": "فوز الأرض (1)", "prob": p_h},
        {"name": "تعادل (X)", "prob": p_d},
        {"name": "فوز الضيف (2)", "prob": p_a},
        {"name": "(1X) فرصة مزدوجة", "prob": p_h + p_d},
        {"name": "(X2) فرصة مزدوجة", "prob": p_a + p_d},
        {"name": "أكثر من 1.5 هدف", "prob": o15},
        {"name": "أقل من 3.5 هدف", "prob": 1.0 - o35},
        {"name": "أكثر من 2.5 هدف", "prob": o25},
        {"name": "أقل من 2.5 هدف", "prob": 1.0 - o25},
        {"name": "كلا الفريقين يسجل (نعم)", "prob": btts},
        {"name": "كلا الفريقين يسجل (لا)", "prob": 1.0 - btts},
    ]

    markets.sort(key=lambda x: x["prob"], reverse=True)
    best = markets[0]

    return {
        "best_pick": best["name"],
        "confidence": round(best["prob"] * 100, 1),
        "fair_odd": round(1.0 / max(best["prob"], 0.01), 2),
        "top_score": scores[0]["score"],
        "all_markets": [
            {"name": m["name"], "prob": round(m["prob"] * 100, 1)}
            for m in markets
        ],
    }


def build_match(match_id, date_str, time_str, league_name, home, away, home_logo="", away_logo=""):
    l_home, l_away = 1.55, 1.20
    calc = calculate_markets(l_home, l_away)
    return {
        "id": match_id,
        "date": date_str,
        "time": (time_str or "")[:5],
        "league": league_name,
        "home": home,
        "away": away,
        "home_logo": home_logo or "",
        "away_logo": away_logo or "",
        "xg_home": l_home,
        "xg_away": l_away,
        **calc,
    }


def fetch_from_football_data(seen_ids, results):
    api_key = os.environ.get("FOOTBALL_DATA_KEY", "").strip()
    if not api_key:
        return

    url = f"https://api.football-data.org/v4/matches?dateFrom={TODAY}&dateTo={TOMORROW}"
    try:
        data = fetch_json(url, headers={"X-Auth-Token": api_key})
        matches = data.get("matches") or []
    except Exception:
        return

    for m in matches:
        if len(results) >= 12:
            break
        code = (m.get("competition") or {}).get("code")
        if code not in FOOTBALL_DATA_COMPETITIONS:
            continue

        mid = f"fd_{m.get('id')}"
        if mid in seen_ids:
            continue

        home = (m.get("homeTeam") or {}).get("name") or ""
        away = (m.get("awayTeam") or {}).get("name") or ""
        if not home or not away:
            continue

        utc_date = m.get("utcDate") or ""
        date_part = utc_date[:10] or TODAY
        time_part = utc_date[11:16] if len(utc_date) >= 16 else ""

        seen_ids.add(mid)
        results.append(
            build_match(
                match_id=mid,
                date_str=date_part,
                time_str=time_part,
                league_name=FOOTBALL_DATA_COMPETITIONS[code],
                home=home,
                away=away,
                home_logo=(m.get("homeTeam") or {}).get("crest") or "",
                away_logo=(m.get("awayTeam") or {}).get("crest") or "",
            )
        )


def fetch_from_thesportsdb(seen_ids, results):
    for day in [TODAY, TOMORROW]:
        for league_id, league_name in THESPORTSDB_LEAGUES.items():
            if len(results) >= 12:
                return
            url = f"https://www.thesportsdb.com/api/v1/json/3/eventsday.php?d={day}&l={league_id}"
            try:
                data = fetch_json(url)
                events = data.get("events") or []
            except Exception:
                events = []

            for ev in events:
                if len(results) >= 12:
                    return
                eid = f"tsdb_{ev.get('idEvent')}"
                if eid in seen_ids:
                    continue
                home = ev.get("strHomeTeam") or ""
                away = ev.get("strAwayTeam") or ""
                if not home or not away:
                    continue
                seen_ids.add(eid)
                results.append(
                    build_match(
                        match_id=eid,
                        date_str=day,
                        time_str=ev.get("strTime") or "",
                        league_name=league_name,
                        home=home,
                        away=away,
                        home_logo=ev.get("strHomeTeamBadge") or "",
                        away_logo=ev.get("strAwayTeamBadge") or "",
                    )
                )

    for league_id, league_name in THESPORTSDB_LEAGUES.items():
        if len(results) >= 12:
            return
        url = f"https://www.thesportsdb.com/api/v1/json/3/eventsnextleague.php?id={league_id}"
        try:
            data = fetch_json(url)
            events = data.get("events") or []
        except Exception:
            events = []

        for ev in events[:2]:
            if len(results) >= 12:
                return
            eid = f"tsdb_{ev.get('idEvent')}"
            if eid in seen_ids:
                continue
            home = ev.get("strHomeTeam") or ""
            away = ev.get("strAwayTeam") or ""
            if not home or not away:
                continue
            seen_ids.add(eid)
            results.append(
                build_match(
                    match_id=eid,
                    date_str=ev.get("dateEvent") or TODAY,
                    time_str=ev.get("strTime") or "",
                    league_name=league_name,
                    home=home,
                    away=away,
                    home_logo=ev.get("strHomeTeamBadge") or "",
                    away_logo=ev.get("strAwayTeamBadge") or "",
                )
            )


def fetch_from_openligadb(seen_ids, results):
    url = "https://api.openligadb.de/getmatchdata/bl1"
    try:
        matches = fetch_json(url)
    except Exception:
        return

    for m in matches:
        if len(results) >= 12:
            break
        dt_str = m.get("matchDateTime") or ""
        date_part = dt_str[:10]
        if date_part not in (TODAY, TOMORROW):
            continue
        mid = f"oldb_{m.get('matchID')}"
        if mid in seen_ids:
            continue
        home = (m.get("team1") or {}).get("teamName") or ""
        away = (m.get("team2") or {}).get("teamName") or ""
        if not home or not away:
            continue
        seen_ids.add(mid)
        results.append(
            build_match(
                match_id=mid,
                date_str=date_part,
                time_str=dt_str[11:16] if len(dt_str) >= 16 else "",
                league_name="الدوري الألماني",
                home=home,
                away=away,
                home_logo=(m.get("team1") or {}).get("teamIconUrl") or "",
                away_logo=(m.get("team2") or {}).get("teamIconUrl") or "",
            )
        )


def main():
    results = []
    seen_ids = set()

    fetch_from_football_data(seen_ids, results)
    fetch_from_thesportsdb(seen_ids, results)
    fetch_from_openligadb(seen_ids, results)

    existing_matches = []
    existing_date = TODAY
    try:
        with open("data.json", "r", encoding="utf-8") as f:
            existing = json.load(f)
            existing_matches = existing.get("matches") or []
            existing_date = existing.get("date") or TODAY
    except Exception:
        pass

    if results:
        final_matches = results
        final_date = results[0].get("date") or TODAY
        status_msg = f"تم حفظ data.json ({len(final_matches)} مباراة)"
    else:
        final_matches = existing_matches
        final_date = existing_date
        status_msg = "لا توجد مباريات جديدة من المصادر؛ تم تحديث updated_at فقط"

    output = {
        "updated_at": NOW.strftime("%Y-%m-%d %H:%M:%S"),
        "date": final_date,
        "matches": final_matches,
    }

    with open("data.json", "w", encoding="utf-8") as out:
        json.dump(output, out, ensure_ascii=False, indent=2)

    print(status_msg)


if __name__ == "__main__":
    main()
