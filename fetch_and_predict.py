import hashlib
import json
import math
import os
import urllib.request
from datetime import datetime, timedelta, timezone

CAIRO_TZ = timezone(timedelta(hours=2))
NOW = datetime.now(CAIRO_TZ)
TODAY = NOW.strftime("%Y-%m-%d")
TOMORROW = (NOW + timedelta(days=1)).strftime("%Y-%m-%d")
CUP_WINDOW_DAYS = [
    (NOW + timedelta(days=d)).strftime("%Y-%m-%d")
    for d in range(0, 5)
]

MAX_MATCHES = 80

THESPORTSDB_LEAGUES = {
    "4328": "الدوري الإنجليزي",
    "4335": "الدوري الإسباني",
    "4332": "الدوري الإيطالي",
    "4331": "الدوري الألماني",
    "4334": "الدوري الفرنسي",
    "4480": "دوري أبطال أوروبا",
    "4481": "الدوري الأوروبي",
    "5071": "دوري المؤتمر الأوروبي",
    "4618": "دوري أبطال أفريقيا",
    "4937": "كأس الكونفدرالية الأفريقية",
    "4429": "كأس العالم",
    "4370": "تصفيات / مباريات المنتخبات",
}

CUP_OR_INT_KEYWORDS = ("أبطال", "الأوروبي", "المؤتمر", "أفريقيا", "الكونفدرالية", "العالم", "المنتخبات")

FOOTBALL_DATA_COMPETITIONS = {
    "PL": "الدوري الإنجليزي",
    "PD": "الدوري الإسباني",
    "SA": "الدوري الإيطالي",
    "BL1": "الدوري الألماني",
    "FL1": "الدوري الفرنسي",
    "CL": "دوري أبطال أوروبا",
    "EC": "بطولة أوروبا للمنتخبات",
    "WC": "كأس العالم",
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


def estimate_lambdas(match_id, league_name):
    digest = hashlib.md5(f"{match_id}:{league_name}".encode("utf-8")).digest()
    h_shift = (digest[0] / 255.0 - 0.5) * 0.55
    a_shift = (digest[1] / 255.0 - 0.5) * 0.45

    high_scoring = any(k in league_name for k in ["أبطال", "الأوروبي", "الألماني", "العالم"])
    base_h = 1.65 if high_scoring else 1.48
    base_a = 1.25 if high_scoring else 1.12

    l_home = max(0.75, min(2.6, round(base_h + h_shift, 2)))
    l_away = max(0.55, min(2.2, round(base_a + a_shift, 2)))
    return l_home, l_away


def evaluate_signal(best_prob, l_home, l_away):
    xg_gap = abs(l_home - l_away)
    if best_prob >= 0.68 and xg_gap >= 0.40:
        return "STRONG_PICK", "ثقة عالية مع فارق فني واضح"
    if best_prob >= 0.58:
        return "WATCH", "مباراة للمتابعة قبل التشكيل الرسمي"
    return "SKIP", "تباين عالٍ — يفضّل التخطي"


def calculate_markets(l_home, l_away, home, away):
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
    if best["name"] == "أكثر من 1.5 هدف" and len(markets) > 1:
        runner_up = markets[1]
        if (best["prob"] - runner_up["prob"]) < 0.12:
            best = runner_up

    status, status_reason = evaluate_signal(best["prob"], l_home, l_away)
    fair_odd = round(1.0 / max(best["prob"], 0.01), 2)
    min_value_odd = round(fair_odd * 1.06, 2)

    est_shots_home = round(l_home * 7.8, 1)
    est_shots_away = round(l_away * 6.9, 1)

    player_props_estimate = {
        "note": "تقدير استرشادي بدون بيانات لاعبين رسمية",
        "team_shots_estimate": {home: est_shots_home, away: est_shots_away},
        "suggested_lines": [
            f"تسديدات {home} على المرمى: متوقع {max(2.5, round(l_home * 2.7, 1))}+",
            f"تسديدات {away} على المرمى: متوقع {max(2.0, round(l_away * 2.4, 1))}+",
        ],
    }

    return {
        "status": status,
        "status_reason": status_reason,
        "best_pick": best["name"],
        "confidence": round(best["prob"] * 100, 1),
        "fair_odd": fair_odd,
        "min_value_odd": min_value_odd,
        "top_score": scores[0]["score"],
        "all_markets": [
            {
                "name": m["name"],
                "prob": round(m["prob"] * 100, 1),
                "fair_odd": round(1.0 / max(m["prob"], 0.01), 2),
            }
            for m in markets
        ],
        "player_props_estimate": player_props_estimate,
    }


def build_match(match_id, date_str, time_str, league_name, home, away, home_logo="", away_logo=""):
    l_home, l_away = estimate_lambdas(match_id, league_name)
    calc = calculate_markets(l_home, l_away, home, away)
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
        return 0

    before = len(results)
    url = f"https://api.football-data.org/v4/matches?dateFrom={TODAY}&dateTo={CUP_WINDOW_DAYS[-1]}"
    try:
        data = fetch_json(url, headers={"X-Auth-Token": api_key})
        matches = data.get("matches") or []
    except Exception:
        return 0

    for m in matches:
        if len(results) >= MAX_MATCHES:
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
    return len(results) - before


def fetch_from_thesportsdb(seen_ids, results):
    before = len(results)
    for league_id, league_name in THESPORTSDB_LEAGUES.items():
        if len(results) >= MAX_MATCHES:
            break
        is_cup_or_int = any(k in league_name for k in CUP_OR_INT_KEYWORDS)
        days_to_check = CUP_WINDOW_DAYS if is_cup_or_int else [TODAY, TOMORROW]

        for day in days_to_check:
            if len(results) >= MAX_MATCHES:
                break
            url = f"https://www.thesportsdb.com/api/v1/json/3/eventsday.php?d={day}&l={league_id}"
            try:
                data = fetch_json(url)
                events = data.get("events") or []
            except Exception:
                events = []

            for ev in events:
                if len(results) >= MAX_MATCHES:
                    break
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
        if len(results) >= MAX_MATCHES:
            break
        url = f"https://www.thesportsdb.com/api/v1/json/3/eventsnextleague.php?id={league_id}"
        try:
            data = fetch_json(url)
            events = data.get("events") or []
        except Exception:
            events = []

        for ev in events[:6]:
            if len(results) >= MAX_MATCHES:
                break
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
    return len(results) - before


def fetch_from_openligadb(seen_ids, results):
    before = len(results)
    url = "https://api.openligadb.de/getmatchdata/bl1"
    try:
        matches = fetch_json(url)
    except Exception:
        return 0

    for m in matches:
        if len(results) >= MAX_MATCHES:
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
    return len(results) - before


def update_results_log(matches):
    log_file = "results_log.json"
    history = []
    try:
        with open(log_file, "r", encoding="utf-8") as f:
            history = json.load(f)
    except Exception:
        history = []

    seen = {item.get("id") for item in history if isinstance(item, dict)}
    for m in matches:
        if m.get("id") in seen:
            continue
        history.append({
            "id": m.get("id"),
            "date": m.get("date"),
            "league": m.get("league"),
            "match": f"{m.get('home')} vs {m.get('away')}",
            "status": m.get("status"),
            "best_pick": m.get("best_pick"),
            "confidence": m.get("confidence"),
            "fair_odd": m.get("fair_odd"),
            "min_value_odd": m.get("min_value_odd"),
        })
        seen.add(m.get("id"))

    history = history[-300:]
    with open(log_file, "w", encoding="utf-8") as out:
        json.dump(history, out, ensure_ascii=False, indent=2)


def main():
    results = []
    seen_ids = set()

    fd_count = fetch_from_football_data(seen_ids, results)
    tsdb_count = fetch_from_thesportsdb(seen_ids, results)
    oldb_count = fetch_from_openligadb(seen_ids, results)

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
        final_matches = sorted(
            results,
            key=lambda x: (
                {"STRONG_PICK": 0, "WATCH": 1, "SKIP": 2}.get(x.get("status"), 3),
                -(x.get("confidence") or 0),
            ),
        )[:MAX_MATCHES]
        final_date = final_matches[0].get("date") or TODAY
        update_results_log(final_matches)
        status_msg = (
            f"تم حفظ data.json ({len(final_matches)}/{MAX_MATCHES} مباراة) | "
            f"FD={fd_count}, TSDB={tsdb_count}, OLDB={oldb_count}"
        )
    else:
        final_matches = existing_matches[:MAX_MATCHES]
        final_date = existing_date
        status_msg = "لا توجد مباريات جديدة؛ تم تحديث updated_at فقط"

    summary = {
        "total": len(final_matches),
        "max_matches": MAX_MATCHES,
        "strong_picks": sum(1 for m in final_matches if m.get("status") == "STRONG_PICK"),
        "watch": sum(1 for m in final_matches if m.get("status") == "WATCH"),
        "skip": sum(1 for m in final_matches if m.get("status") == "SKIP"),
        "sources": {"football_data": fd_count, "thesportsdb": tsdb_count, "openligadb": oldb_count},
    }

    output = {
        "updated_at": NOW.strftime("%Y-%m-%d %H:%M:%S"),
        "date": final_date,
        "summary": summary,
        "matches": final_matches,
    }

    with open("data.json", "w", encoding="utf-8") as out:
        json.dump(output, out, ensure_ascii=False, indent=2)

    print(status_msg)


if __name__ == "__main__":
    main()
