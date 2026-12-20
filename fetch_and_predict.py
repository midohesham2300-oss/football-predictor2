import os
import json
import math
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta

# 1. مفتاح API-Football من GitHub Secrets أو قيمة افتراضية
API_KEY = os.environ.get("API_FOOTBALL_KEY", "PUT_YOUR_API_KEY_HERE").strip()
API_HOST = os.environ.get("API_FOOTBALL_HOST", "v3.football.api-sports.io").strip()

# توقيت القاهرة (UTC+2)
CAIRO_TZ = timezone(timedelta(hours=2))
TODAY = datetime.now(CAIRO_TZ).strftime("%Y-%m-%d")

# الدوريات والبطولات ذات الأولوية (المفتاح = رقم البطولة في API-Football)
PRIORITY_LEAGUES = {
    39: "الدوري الإنجليزي",
    140: "الدوري الإسباني",
    135: "الدوري الإيطالي",
    78: "الدوري الألماني",
    61: "الدوري الفرنسي",
    2: "دوري أبطال أوروبا",
    3: "الدوري الأوروبي",
    233: "الدوري المصري",
    307: "دوري روشن السعودي",
    203: "الدوري التركي",
}


def api_get(endpoint):
    url = f"https://{API_HOST}{endpoint}"
    headers = {"Accept": "application/json"}

    if "rapidapi.com" in API_HOST:
        headers["x-rapidapi-key"] = API_KEY
        headers["x-rapidapi-host"] = API_HOST
    else:
        headers["x-apisports-key"] = API_KEY

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="ignore")
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code} ({e.reason}) from {url}: {body[:300]}") from e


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
    if not API_KEY or API_KEY == "PUT_YOUR_API_KEY_HERE":
        print("تنبيه: لم يتم وضع مفتاح API_FOOTBALL_KEY.")
        return

    print(f"جاري سحب مباريات يوم {TODAY}...")
    fixtures_data = api_get(f"/fixtures?date={TODAY}")

    errors = fixtures_data.get("errors")
    if errors:
        raise RuntimeError(f"API errors: {errors}")

    fixtures = fixtures_data.get("response", [])
    priority_fixtures = [
        f for f in fixtures
        if f.get("league", {}).get("id") in PRIORITY_LEAGUES
    ][:12]

    results = []

    for f in priority_fixtures:
        fixture_info = f.get("fixture", {})
        league_info = f.get("league", {})
        teams_info = f.get("teams", {})

        fid = fixture_info.get("id")
        date_str = fixture_info.get("date", "")
        match_time = date_str[11:16] if len(date_str) >= 16 else ""
        league_id = league_info.get("id")
        league_name = PRIORITY_LEAGUES.get(league_id, league_info.get("name", ""))

        home_team = teams_info.get("home", {}).get("name", "")
        away_team = teams_info.get("away", {}).get("name", "")
        home_logo = teams_info.get("home", {}).get("logo", "")
        away_logo = teams_info.get("away", {}).get("logo", "")

        h_for, h_ag, a_for, a_ag = 1.5, 1.1, 1.2, 1.3
        try:
            pred = api_get(f"/predictions?fixture={fid}").get("response", [])
            if pred:
                comp = pred[0].get("teams", {})
                h_for = float(comp.get("home", {}).get("league", {}).get("goals", {}).get("for", {}).get("average", {}).get("total") or h_for)
                h_ag = float(comp.get("home", {}).get("league", {}).get("goals", {}).get("against", {}).get("average", {}).get("total") or h_ag)
                a_for = float(comp.get("away", {}).get("league", {}).get("goals", {}).get("for", {}).get("average", {}).get("total") or a_for)
                a_ag = float(comp.get("away", {}).get("league", {}).get("goals", {}).get("against", {}).get("average", {}).get("total") or a_ag)
        except Exception:
            pass

        l_home = max(0.2, ((h_for + a_ag) / 2.0) * 1.05)
        l_away = max(0.2, ((a_for + h_ag) / 2.0) * 0.95)

        calc = calculate_markets(l_home, l_away)
        results.append({
            "id": fid,
            "time": match_time,
            "league": league_name,
            "home": home_team,
            "away": away_team,
            "home_logo": home_logo,
            "away_logo": away_logo,
            "xg_home": round(l_home, 2),
            "xg_away": round(l_away, 2),
            **calc,
        })

    output = {
        "updated_at": datetime.now(CAIRO_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "date": TODAY,
        "matches": results,
    }

    with open("data.json", "w", encoding="utf-8") as out:
        json.dump(output, out, ensure_ascii=False, indent=2)

    print(f"تم حفظ data.json ({len(results)} مباراة)")


if __name__ == "__main__":
    main()
