from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import math
import os
import urllib.request
import numpy as np
import pandas as pd
from scipy.stats import poisson as sp_poisson

CAIRO_TZ = timezone(timedelta(hours=2))
NOW = datetime.now(CAIRO_TZ)
TODAY = NOW.strftime("%Y-%m-%d")
TOMORROW = (NOW + timedelta(days=1)).strftime("%Y-%m-%d")
CUP_WINDOW_DAYS = [(NOW + timedelta(days=d)).strftime("%Y-%m-%d") for d in range(0, 6)]

MAX_MATCHES = 80
PER_COMP_FD_LIMIT = 4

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


def build_match(
    match_id,
    date_str,
    time_str,
    league_name,
    home,
    away,
    home_logo="",
    away_logo="",
    lambdas=None,
    csv_stats=None,
):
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


def load_csv_history():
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
        return pd.DataFrame()
    d = pd.concat(frames, ignore_index=True)
    d["Date"] = pd.to_datetime(d["Date"], dayfirst=True, errors="coerce")
    d = d.dropna(subset=["Date", "HomeTeam", "AwayTeam"])
    return d


def goal_ratings(played):
    out = {}
    for lg, g in played.groupby("League"):
        ha, aa = g["FTHG"].mean(), g["FTAG"].mean()
        avg = (ha + aa) / 2
        if not avg or np.isnan(avg):
            continue
        att, dfn = {}, {}
        for t in set(g["HomeTeam"]) | set(g["AwayTeam"]):
            h = g[g["HomeTeam"] == t]
            a = g[g["AwayTeam"] == t]
            n = len(h) + len(a)
            if n == 0:
                continue
            att[t] = (h["FTHG"].sum() + a["FTAG"].sum()) / n / avg
            dfn[t] = (h["FTAG"].sum() + a["FTHG"].sum()) / n / avg
        out[lg] = {"h": ha, "a": aa, "avg": avg, "att": att, "def": dfn}
    return out


def stat_ratings(played, hc, ac):
    out = {}
    for lg, g in played.groupby("League"):
        if hc not in g.columns or ac not in g.columns:
            continue
        g = g.dropna(subset=[hc, ac])
        if g.empty:
            continue
        ha, aa = g[hc].mean(), g[ac].mean()
        avg = (ha + aa) / 2
        if not avg or np.isnan(avg):
            continue
        att, dfn = {}, {}
        for t in set(g["HomeTeam"]) | set(g["AwayTeam"]):
            h = g[g["HomeTeam"] == t]
            a = g[g["AwayTeam"] == t]
            n = len(h) + len(a)
            if n == 0:
                continue
            att[t] = (h[hc].sum() + a[ac].sum()) / n / avg
            dfn[t] = (h[ac].sum() + a[hc].sum()) / n / avg
        out[lg] = {"h": ha, "a": aa, "avg": avg, "att": att, "def": dfn}
    return out


def exp_pair(R, lg, H, A):
    if lg not in R:
        return None, None
    r = R[lg]
    if H not in r["att"] or A not in r["att"] or H not in r["def"] or A not in r["def"]:
        return None, None
    return r["att"][H] * r["def"][A] * r["h"], r["att"][A] * r["def"][H] * r["a"]


def fetch_from_csv(seen_ids, results):
    before = len(results)
    d = load_csv_history()
    if d.empty:
        return 0
    played = d[d["FTHG"].notna()]
    today = pd.Timestamp(NOW.date())
    fixtures = d[d["FTHG"].isna()]
    fixtures = fixtures[
        (fixtures["Date"] >= today) & (fixtures["Date"] <= today + pd.Timedelta(days=7))
    ]
    G = goal_ratings(played)
    C = stat_ratings(played, "HC", "AC")
    S = stat_ratings(played, "HS", "AS")
    T = stat_ratings(played, "HST", "AST")

    for _, m in fixtures.iterrows():
        if len(results) >= MAX_MATCHES:
            break
        lg, H, A = m["League"], str(m["HomeTeam"]), str(m["AwayTeam"])
        lh, la = exp_pair(G, lg, H, A)
        if lh is None or la is None:
            continue
        date_str = m["Date"].strftime("%Y-%m-%d")
        mid = f"csv_{lg}_{date_str}_{H}_{A}"
        if mid in seen_ids:
            continue

        ch, ca = exp_pair(C, lg, H, A)
        sh, sa = exp_pair(S, lg, H, A)
        th, ta = exp_pair(T, lg, H, A)
        corners = (ch + ca) if ch is not None and ca is not None else None

        seen_ids.add(mid)
        results.append(
            build_match(
                match_id=mid,
                date_str=date_str,
                time_str="",
                league_name=f"الدوري {lg}",
                home=H,
                away=A,
                lambdas=(round(float(lh), 2), round(float(la), 2)),
                csv_stats={"corners": corners, "ch": ch, "ca": ca, "sh": sh, "sa": sa, "th": th, "ta": ta},
            )
        )
    return len(results) - before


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

    comp_counts = {}
    for m in matches:
        if len(results) >= MAX_MATCHES:
            break
        code = (m.get("competition") or {}).get("code")
        if code not in FOOTBALL_DATA_COMPETITIONS:
            continue
        comp_counts[code] = comp_counts.get(code, 0) + 1
        if code not in ("CL", "EC", "WC") and comp_counts[code] > PER_COMP_FD_LIMIT:
            continue
        mid = f"fd_{m.get('id')}"
        if mid in seen_ids:
            continue
        home = (m.get("homeTeam") or {}).get("name") or ""
        away = (m.get("awayTeam") or {}).get("name") or ""
        if not home or not away:
            continue
        utc_date = m.get("utcDate") or ""
        seen_ids.add(mid)
        results.append(
            build_match(
                match_id=mid,
                date_str=utc_date[:10] or TODAY,
                time_str=utc_date[11:16] if len(utc_date) >= 16 else "",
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
        for ev in events[:5]:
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

    csv_count = fetch_from_csv(seen_ids, results)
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
            f"تم حفظ data.json ({len(final_matches)}/{MAX_MATCHES}) | "
            f"CSV={csv_count}, FD={fd_count}, TSDB={tsdb_count}, OLDB={oldb_count}"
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
            "csv": csv_count,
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
