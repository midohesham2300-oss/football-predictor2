import json
import math
import urllib.request
from datetime import datetime, timezone, timedelta

CAIRO_TZ = timezone(timedelta(hours=2))
NOW = datetime.now(CAIRO_TZ)
DATES_TO_TRY = [
    NOW.strftime("%Y-%m-%d"),
    (NOW + timedelta(days=1)).strftime("%Y-%m-%d"),
]

FREE_LEAGUES = {
    "4328": "الدوري الإنجليزي",
    "4335": "الدوري الإسباني",
    "4332": "الدوري الإيطالي",
    "4331": "الدوري الألماني",
    "4334": "الدوري الفرنسي",
    "4480": "دوري أبطال أوروبا",
    "4481": "الدوري الأوروبي",
}


def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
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


def main():
    results = []
    seen_ids = set()
    used_date = DATES_TO_TRY[0]

    for day in DATES_TO_TRY:
        for league_id, league_name in FREE_LEAGUES.items():
            url = f"https://www.thesportsdb.com/api/v1/json/3/eventsday.php?d={day}&l={league_id}"
            try:
                data = fetch_json(url)
                events = data.get("events") or []
            except Exception:
                events = []

            for ev in events:
                eid = ev.get("idEvent")
                if eid in seen_ids:
                    continue
                home = ev.get("strHomeTeam") or ""
                away = ev.get("strAwayTeam") or ""
                if not home or not away:
                    continue

                seen_ids.add(eid)
                raw_time = ev.get("strTime") or ""
                match_time = raw_time[:5]
                l_home, l_away = 1.55, 1.20
                calc = calculate_markets(l_home, l_away)

                results.append({
                    "id": eid,
                    "date": day,
                    "time": match_time,
                    "league": league_name,
                    "home": home,
                    "away": away,
                    "home_logo": ev.get("strHomeTeamBadge") or "",
                    "away_logo": ev.get("strAwayTeamBadge") or "",
                    "xg_home": l_home,
                    "xg_away": l_away,
                    **calc,
                })
                if len(results) >= 12:
                    break
            if len(results) >= 12:
                break
        if results:
            used_date = day
            break

    if not results:
        for league_id, league_name in FREE_LEAGUES.items():
            url = f"https://www.thesportsdb.com/api/v1/json/3/eventsnextleague.php?id={league_id}"
            try:
                data = fetch_json(url)
                events = data.get("events") or []
            except Exception:
                events = []

            for ev in events[:3]:
                eid = ev.get("idEvent")
                if eid in seen_ids:
                    continue
                home = ev.get("strHomeTeam") or ""
                away = ev.get("strAwayTeam") or ""
                if not home or not away:
                    continue
                seen_ids.add(eid)
                ev_date = ev.get("dateEvent") or DATES_TO_TRY[0]
                match_time = (ev.get("strTime") or "")[:5]
                l_home, l_away = 1.55, 1.20
                calc = calculate_markets(l_home, l_away)
                results.append({
                    "id": eid,
                    "date": ev_date,
                    "time": match_time,
                    "league": league_name,
                    "home": home,
                    "away": away,
                    "home_logo": ev.get("strHomeTeamBadge") or "",
                    "away_logo": ev.get("strAwayTeamBadge") or "",
                    "xg_home": l_home,
                    "xg_away": l_away,
                    **calc,
                })
                if len(results) >= 12:
                    break
            if len(results) >= 12:
                break

    if not results:
        print("لا توجد مباريات متاحة حالياً.")
        return

    output = {
        "updated_at": NOW.strftime("%Y-%m-%d %H:%M:%S"),
        "date": used_date,
        "matches": results,
    }

    with open("data.json", "w", encoding="utf-8") as out:
        json.dump(output, out, ensure_ascii=False, indent=2)

    print(f"تم حفظ data.json ({len(results)} مباراة)")


if __name__ == "__main__":
    main()
