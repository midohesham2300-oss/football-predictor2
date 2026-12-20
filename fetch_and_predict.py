from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import math
import os
import re
import urllib.request
import numpy as np
import pandas as pd
from scipy.stats import poisson as sp_poisson

CAIRO_TZ = timezone(timedelta(hours=2))
NOW = datetime.now(CAIRO_TZ)
TODAY = NOW.strftime("%Y-%m-%d")
TOMORROW = (NOW + timedelta(days=1)).strftime("%Y-%m-%d")
CUP_WINDOW_DAYS = [(NOW + timedelta(days=d)).strftime("%Y-%m-%d") for d in range(0, 7)]

MAX_MATCHES = 80

CSV_LEAGUES = {
    "الإنجليزي": "E0",
    "الإسباني": "SP1",
    "الإيطالي": "I1",
    "الألماني": "D1",
    "الفرنسي": "F1",
    "البرتغالي": "P1",
    "التركي": "T1",
}
CSV_SEASONS = ["2425", "2526", "2627"]
CSV_URL = "https://www.football-data.co.uk/mmz4281/{s}/{c}.csv"

THESPORTSDB_LEAGUES = {
    "4480": "دوري أبطال أوروبا",
    "4481": "الدوري الأوروبي",
    "5071": "دوري المؤتمر الأوروبي",
    "4618": "دوري أبطال أفريقيا",
    "4937": "كأس الكونفدرالية الأفريقية",
    "4429": "كأس العالم",
    "4370": "تصفيات / مباريات المنتخبات",
    "4328": "الدوري الإنجليزي",
    "4335": "الدوري الإسباني",
    "4332": "الدوري الإيطالي",
    "4331": "الدوري الألماني",
    "4334": "الدوري الفرنسي",
}

CUP_OR_INT_KEYWORDS = (
    "أبطال",
    "الأوروبي",
    "المؤتمر",
    "أفريقيا",
    "الكونفدرالية",
    "العالم",
    "المنتخبات",
)

FOOTBALL_DATA_COMPETITIONS = {
    "CL": "دوري أبطال أوروبا",
    "EC": "بطولة أوروبا للمنتخبات",
    "WC": "كأس العالم",
    "PL": "الدوري الإنجليزي",
    "PD": "الدوري الإسباني",
    "SA": "الدوري الإيطالي",
    "BL1": "الدوري الألماني",
    "FL1": "الدوري الفرنسي",
}


def norm_team(name):
    s = re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()
    for token in ("fc", "cf", "afc", "sc", "ac", "as", "calcio", "united", "city"):
        s = re.sub(rf"\b{token}\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def fetch_json(url, headers=None):
    base_headers = {"User-Agent": "Mozilla/5.0"}
    if headers:
        base_headers.update(headers)
    req = urllib.request.Request(url, headers=base_headers)
    with urllib.request.urlopen(req, timeout=15) as res:
        return json.loads(res.read().decode("utf-8"))


def fetch_csv_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as res:
        return res.read().decode("latin1")


def poisson_pmf(k, lam):
    return (math.pow(lam, k) * math.exp(-lam)) / math.factorial(k)


def estimate_fallback_lambdas(match_id, league_name):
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


def calculate_markets(l_home, l_away, home, away, csv_stats=None):
    p_h = p_d = p_a = o15 = o25 = o35 = btts = 0.0
    scores = []

    for i in range(7):
        for j in range(7):
            p = poisson_pmf(i, l_home) * poisson_pmf(j, l_away)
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

    if csv_stats and csv_stats.get("corners") is not None:
        total_corners = round(float(csv_stats["corners"]), 1)
        ch = round(float(csv_stats.get("ch") or total_corners * 0.55), 1)
        ca = round(float(csv_stats.get("ca") or total_corners * 0.45), 1)
        over95_prob = round((1.0 - float(sp_poisson.cdf(9, total_corners))) * 100, 1)
        corners_estimate = {
            "note": "مبني على سجل تاريخي (football-data.co.uk)",
            "team_corners": {home: ch, away: ca},
            "total_estimate": total_corners,
            "over_9_5_prob": over95_prob,
            "suggested_line": f"ركنيات: {total_corners} (Over 9.5: {over95_prob}%)",
        }
    else:
        est_corners_home = round(max(3.5, l_home * 3.4), 1)
        est_corners_away = round(max(2.5, l_away * 3.0), 1)
        total_corners = round(est_corners_home + est_corners_away, 1)
        corners_estimate = {
            "note": "تقدير استرشادي بدون بيانات ركنيات رسمية",
            "team_corners": {home: est_corners_home, away: est_corners_away},
            "total_estimate": total_corners,
            "suggested_line": f"الركنيات المتوقعة: {total_corners} ({'أكثر من 8.5' if total_corners >= 9.0 else 'أقل من 9.5'})",
        }

    if csv_stats and csv_stats.get("sh") is not None and csv_stats.get("sa") is not None:
        sh = round(float(csv_stats["sh"]), 1)
        sa = round(float(csv_stats["sa"]), 1)
        th = round(float(csv_stats.get("th") or sh * 0.35), 1)
        ta = round(float(csv_stats.get("ta") or sa * 0.35), 1)
        player_props_estimate = {
            "note": "إحصاءات فريق تاريخية (CSV) — ليس تسديدات لاعب بعينه",
            "team_shots_estimate": {home: sh, away: sa},
            "team_shots_on_target": {home: th, away: ta},
            "suggested_lines": [
                f"تسديدات {home}: {sh} (على المرمى: {th})",
                f"تسديدات {away}: {sa} (على المرمى: {ta})",
            ],
        }
    else:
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
        "corners_estimate": corners_estimate,
        "player_props_estimate": player_props_estimate,
    }


def load_csv_ratings():
    frames = []
    for lname, code in CSV_LEAGUES.items():
        for s in CSV_SEASONS:
            try:
                raw = fetch_csv_text(CSV_URL.format(s=s, c=code))
                df = pd.read_csv(io.StringIO(raw))
                df["League"] = lname
                frames.append(df)
            except Exception:
                continue
    if not frames:
        return {}
    d = pd.concat(frames, ignore_index=True)
    d["Date"] = pd.to_datetime(d["Date"], dayfirst=True, errors="coerce")
    d = d.dropna(subset=["Date", "HomeTeam", "AwayTeam"])
    played = d[d["FTHG"].notna()].copy()
    if played.empty:
        return {}

    played["H_norm"] = played["HomeTeam"].astype(str).map(norm_team)
    played["A_norm"] = played["AwayTeam"].astype(str).map(norm_team)

    def build_stat(hc, ac):
        out = {}
        if hc not in played.columns or ac not in played.columns:
            return out
        g = played.dropna(subset=[hc, ac])
        if g.empty:
            return out
        ha, aa = float(g[hc].mean()), float(g[ac].mean())
        avg = (ha + aa) / 2.0
        if not avg or np.isnan(avg):
            return out
        att, dfn = {}, {}
        teams = set(g["H_norm"]) | set(g["A_norm"])
        for t in teams:
            h = g[g["H_norm"] == t]
            a = g[g["A_norm"] == t]
            n = len(h) + len(a)
            if n == 0:
                continue
            att[t] = (float(h[hc].sum()) + float(a[ac].sum())) / n / avg
            dfn[t] = (float(h[ac].sum()) + float(a[hc].sum())) / n / avg
        return {"h": ha, "a": aa, "avg": avg, "att": att, "def": dfn}

    return {
        "goals": build_stat("FTHG", "FTAG"),
        "corners": build_stat("HC", "AC"),
        "shots": build_stat("HS", "AS"),
        "sot": build_stat("HST", "AST"),
    }


def lookup_csv_stats(ratings, home, away):
    if not ratings:
        return None, None
    hn, an = norm_team(home), norm_team(away)

    def pair(key):
        r = ratings.get(key)
        if not r or hn not in r["att"] or an not in r["att"]:
            return None, None
        return r["att"][hn] * r["def"][an] * r["h"], r["att"][an] * r["def"][hn] * r["a"]

    lh, la = pair("goals")
    ch, ca = pair("corners")
    sh, sa = pair("shots")
    th, ta = pair("sot")

    lambdas = (round(float(lh), 2), round(float(la), 2)) if (lh is not None and la is not None) else None
    corners = (ch + ca) if (ch is not None and ca is not None) else None
    stats = {"corners": corners, "ch": ch, "ca": ca, "sh": sh, "sa": sa, "th": th, "ta": ta}
    return lambdas, stats


def build_match(match_id, date_str, time_str, league_name, home, away, home_logo="", away_logo="", ratings=None):
    lambdas, csv_stats = lookup_csv_stats(ratings, home, away)
    if lambdas is not None:
        l_home, l_away = lambdas
    else:
        l_home, l_away = estimate_fallback_lambdas(match_id, league_name)
    calc = calculate_markets(l_home, l_away, home, away, csv_stats=csv_stats)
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


def fetch_from_football_data(seen_keys, results, ratings):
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
        home = (m.get("homeTeam") or {}).get("name") or ""
        away = (m.get("awayTeam") or {}).get("name") or ""
        if not home or not away:
            continue
        utc_date = m.get("utcDate") or ""
        date_part = utc_date[:10] or TODAY
        key = f"{date_part}_{norm_team(home)}_{norm_team(away)}"
        if key in seen_keys:
            continue
        seen_keys.add(key)
        results.append(
            build_match(
                match_id=f"fd_{m.get('id')}",
                date_str=date_part,
                time_str=utc_date[11:16] if len(utc_date) >= 16 else "",
                league_name=FOOTBALL_DATA_COMPETITIONS[code],
                home=home,
                away=away,
                home_logo=(m.get("homeTeam") or {}).get("crest") or "",
                away_logo=(m.get("awayTeam") or {}).get("crest") or "",
                ratings=ratings,
            )
        )
    return len(results) - before


def fetch_from_thesportsdb(seen_keys, results, ratings):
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
                home = ev.get("strHomeTeam") or ""
                away = ev.get("strAwayTeam") or ""
                if not home or not away:
                    continue
                key = f"{day}_{norm_team(home)}_{norm_team(away)}"
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                results.append(
                    build_match(
                        match_id=f"tsdb_{ev.get('idEvent')}",
                        date_str=day,
                        time_str=ev.get("strTime") or "",
                        league_name=league_name,
                        home=home,
                        away=away,
                        home_logo=ev.get("strHomeTeamBadge") or "",
                        away_logo=ev.get("strAwayTeamBadge") or "",
                        ratings=ratings,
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
            home = ev.get("strHomeTeam") or ""
            away = ev.get("strAwayTeam") or ""
            if not home or not away:
                continue
            day = ev.get("dateEvent") or TODAY
            key = f"{day}_{norm_team(home)}_{norm_team(away)}"
            if key in seen_keys:
                continue
            seen_keys.add(key)
            results.append(
                build_match(
                    match_id=f"tsdb_{ev.get('idEvent')}",
                    date_str=day,
                    time_str=ev.get("strTime") or "",
                    league_name=league_name,
                    home=home,
                    away=away,
                    home_logo=ev.get("strHomeTeamBadge") or "",
                    away_logo=ev.get("strAwayTeamBadge") or "",
                    ratings=ratings,
                )
            )
    return len(results) - before


def fetch_from_openligadb(seen_keys, results, ratings):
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
        home = (m.get("team1") or {}).get("teamName") or ""
        away = (m.get("team2") or {}).get("teamName") or ""
        if not home or not away:
            continue
        key = f"{date_part}_{norm_team(home)}_{norm_team(away)}"
        if key in seen_keys:
            continue
        seen_keys.add(key)
        results.append(
            build_match(
                match_id=f"oldb_{m.get('matchID')}",
                date_str=date_part,
                time_str=dt_str[11:16] if len(dt_str) >= 16 else "",
                league_name="الدوري الألماني",
                home=home,
                away=away,
                home_logo=(m.get("team1") or {}).get("teamIconUrl") or "",
                away_logo=(m.get("team2") or {}).get("teamIconUrl") or "",
                ratings=ratings,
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
    seen_keys = set()

    ratings = load_csv_ratings()
    fd_count = fetch_from_football_data(seen_keys, results, ratings)
    tsdb_count = fetch_from_thesportsdb(seen_keys, results, ratings)
    oldb_count = fetch_from_openligadb(seen_keys, results, ratings)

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
            f"تم حفظ data.json ({len(final_matches)}/{MAX_MATCHES}) | "
            f"FD={fd_count}, TSDB={tsdb_count}, OLDB={oldb_count}, CSV_RATINGS={bool(ratings)}"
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
        "sources": {
            "csv_ratings": bool(ratings),
            "football_data": fd_count,
            "thesportsdb": tsdb_count,
            "openligadb": oldb_count,
        },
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
