import os
import json
import math
import urllib.request
from datetime import datetime, timezone, timedelta

# 1. حط مفتاح API-Football هنا (أو خليه في GitHub Secrets باسم API_FOOTBALL_KEY)
API_KEY = os.environ.get("API_FOOTBALL_KEY", "PUT_YOUR_API_KEY_HERE")
API_HOST = "v3.football.api-sports.io"

# توقيت القاهرة (UTC+2)
CAIRO_TZ = timezone(timedelta(hours=2))
TODAY = datetime.now(CAIRO_TZ).strftime("%Y-%m-%d")

# الدوريات المهمة عشان ما نستهلكش الـ 100 طلب المجاني في دوريات ضعيفة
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
    203: "الدوري التركي"
}

def api_get(endpoint):
    url = f"https://{API_HOST}{endpoint}"
    req = urllib.request.Request(url, headers={
        "x-apisports-key": API_KEY,
        "x-rapidapi-host": API_HOST
    })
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
            if i > j: p_h += p
            elif i == j: p_d += p
            else: p_a += p
            if i + j > 1.5: o15 += p
            if i + j > 2.5: o25 += p
            if i + j > 3.5: o35 += p
            if i > 0 and j > 0: btts += p
            scores.append({"score": f"{i}-{j}", "prob": round(p * 100, 1)})
    scores.sort(key=lambda x: x["prob"], reverse=True)

    markets = [
        {"name": "فوز الأرض (1)", "prob": p_h},
        {"name": "تعادل (X)", "prob": p_d},
        {"name": "فوز الضيف (2)", "prob": p_a},
        {"name": "فرصة مزدوجة (1X)", "prob": p_h + p_d},
        {"name": "فرصة مزدوجة (X2)", "prob": p_a + p_d},
        {"name": "أكثر من 1.5 هدف", "prob": o15},
        {"name": "أقل من 3.5 هدف", "prob": 1 - o35},
        {"name": "أكثر من 2.5 هدف", "prob": o25},
        {"name": "أقل من 2.5 هدف", "prob": 1 - o25},
        {"name": "كلا الفريقين يسجل (نعم)", "prob": btts},
        {"name": "كلا الفريقين يسجل (لا)", "prob": 1 - btts},
    ]
    # نرتب الاختيارات حسب أعلى احتمالية
    markets.sort(key=lambda x: x["prob"], reverse=True)
    best = markets[0]
    return {
        "best_pick": best["name"],
        "confidence": round(best["prob"] * 100, 1),
        "fair_odd": round(1 / max(best["prob"], 0.01), 2),
        "top_score": scores[0]["score"],
        "all_markets": [
            {"name": m["name"], "prob": round(m["prob"] * 100, 1), "odd": round(1 / max(m["prob"], 0.01), 2)}
            for m in markets
        ]
    }

def main():
    if API_KEY == "PUT_YOUR_API_KEY_HERE":
        print("تنبيه: لم يتم وضع مفتاح API_KEY، سيتم توليد بيانات تجريبية.")
        return

    print(f"جاري سحب مباريات يوم {TODAY}...")
    fixtures_data = api_get(f"/fixtures?date={TODAY}&timezone=Africa/Cairo")
    fixtures = fixtures_data.get("response", [])

    results = []
    # ناخد أول 12 مباراة من الدوريات المهمة لتوفير الـ API Calls
    priority_fixtures = [f for f in fixtures if f["league"]["id"] in PRIORITY_LEAGUES][:12]

    for f in priority_fixtures:
        fid = f["fixture"]["id"]
        match_time = f["fixture"]["date"][11:16]
        league_id = f["league"]["id"]
        league_name = PRIORITY_LEAGUES.get(league_id, f["league"]["name"])
        home_team = f["teams"]["home"]["name"]
        away_team = f["teams"]["away"]["name"]
        home_logo = f["teams"]["home"]["logo"]
        away_logo = f["teams"]["away"]["logo"]

        # جلب توقعات الـ API أو حساب بواسون من الأهداف المتوقعة
        try:
            pred = api_get(f"/predictions?fixture={fid}").get("response", [])
            if pred:
                p_data = pred[0]["predictions"]
                comp = pred[0]["teams"]
                h_for = float(comp["home"]["league"]["goals"]["for"]["average"]["total"] or 1.4)
                h_ag = float(comp["home"]["league"]["goals"]["against"]["average"]["total"] or 1.1)
                a_for = float(comp["away"]["league"]["goals"]["for"]["average"]["total"] or 1.2)
                a_ag = float(comp["away"]["league"]["goals"]["against"]["average"]["total"] or 1.3)
            else:
                h_for, h_ag, a_for, a_ag = 1.5, 1.1, 1.2, 1.3
        except Exception:
            h_for, h_ag, a_for, a_ag = 1.5, 1.1, 1.2, 1.3

        l_home = max(0.2, ((h_for + a_ag) / 2) * 1.10)  # +10% أفضلية الأرض
        l_away = max(0.2, (a_for + h_ag) / 2)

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
            **calc
        })

    output = {
        "updated_at": datetime.now(CAIRO_TZ).strftime("%Y-%m-%d %H:%M"),
        "date": TODAY,
        "matches": results
    }

    with open("data.json", "w", encoding="utf-8") as out:
        json.dump(output, out, ensure_ascii=False, indent=2)
    print(f"تم حفظ {len(results)} مباراة في data.json بنجاح.")

if __name__ == "__main__":
    main()
