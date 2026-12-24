"""Offline test of Hebrew player-name matching (key_players_he) and the
Google News query count. No network calls.

Usage:  py scripts/tests/test_players_he.py
Exit code 0 if every test headline is matched or ignored as expected, 1 otherwise.
"""
import csv, sys
from collections import Counter
from pathlib import Path

from fixture_project import make_project  # noqa: E402

ROOT = make_project()  # temporary project with made-up data
sys.path.insert(0, str(ROOT / "scripts"))
import collect_news as cn

sys.stdout.reconfigure(encoding="utf-8")
cfg = cn.load_config("israeli-credit")
players = cfg["key_players_he"]
# player-only matcher (no keywords) so results show the player match alone
pm = cn.KeywordMatcher({}, cfg.get("exclude_phrases"), players)
term_owner = {t: n for n, s in players.items() for t in s["match"]}

def who(text):
    return [term_owner[t] for t in pm.find(text)]

should_match = [
    ("Leumi", "בנק לאומי הרוויח 3 מיליארד שקל ברבעון"),
    ("Leumi", "ההנפקה של ולבנק לאומי"),
    ("Hapoalim", "רווחי בנק הפועלים ירדו ב-14%"),
    ("Mizrahi-Tefahot", "מזרחי טפחות: הרווח ירד ב-8%"),
    ("Mizrahi-Tefahot", "מזרחי-טפחות מאבד נתח במשכנתאות"),
    ("Mizrahi-Tefahot", "בטפחות מעריכים ירידה"),
    ("Discount", "דיסקונט: רווח של 910 מיליון"),
    ("FIBI", "הבנק הבינלאומי מדווח על ירידה ברווח"),
    ("FIBI", "בבנק הבינלאומי צופים"),
    ("FIBI", "לבנק הבינלאומי"),
    ("FIBI", "הבינלאומי הראשון: ROE של 13.8%"),
    ("Jerusalem Bank", "בנק ירושלים מגייס"),
    ("One Zero", "וואן זירו מקבלת רישיון"),
    ("Esh", "בנק אש יתחיל לפעול ב-2027"),
    ("Revolut Israel", "רבולוט תתחיל לפעול בישראל"),
    ("Isracard", "ישראכרט מקצצת 370 עובדים"),
    ("Max", "מקס איט רשמה רווח שיא"),
    ("Max", "לאומי קארד לשעבר"),
    ("Max", "בזמן שכאל וישראכרט רבו, MAX התבססה בצמרת"),
    ("Max", "הלקוחות עברו ל-MAX"),
    ("Cal", "כרטיסי אשראי לישראל (כאל) מדווחת"),
    ("Cal", "חברת כאל מגייסת"),
    ("Menora Mivtachim", "מנורה מבטחים מרחיבה את האשראי"),
    ("Harel", "הראל השקעות: הרווח צנח ב-43%"),
    ("Phoenix", "הפניקס מעמידה הלוואה"),
    ("Phoenix", "בהפניקס מעריכים"),
    ("Clal", "כלל ביטוח מממנת פרויקט"),
    ("Migdal", "מגדל ביטוח תעמיד אשראי"),
    ("Peninsula", "פנינסולה מגייסת"),
    ("Tarya", "טריא מגייסת 100 מיליון"),
    ("Blender", "בלנדר מדווחת על רבעון"),
    ("Mimun Yashir", "מימון ישיר מנפיקה אג\"ח"),
    ("Altshuler Shaham", "אלטשולר שחם נכנסת לאשראי"),
    ("Meitav", "מיטב בית השקעות מרחיב"),
    ("Bank of Israel", "בנק ישראל הותיר את הריבית"),
    ("Bank of Israel", "נגיד בנק ישראל: "),
    ("CMISA", "רשות שוק ההון מחמירה"),
]
should_not = [
    "המועצה לביטחון לאומי התכנסה",
    "המוסד לביטוח לאומי משלם קצבאות",
    "התוצר הלאומי עלה",
    "בית הדין הבינלאומי בהאג",
    "נמל התעופה הבינלאומי",
    "ועד הפועלים הכריז שביתה",
    "הפועל תל אביב ניצחה",
    "ישראל מזרחי נבחר ליו\"ר",
    "מקס סטוק פותחת סניף",
    "מקס ורסטפן זכה",
    "מתייחסים אליו כאל מנהיג",
    "באופן כללי, בכלל לא",
    "כלל לא ברור",
    "מגדל משרדים חדש בתל אביב",
    "הראל סקעת בהופעה",
    "טריאתלון אילת",
    "אש בגליל",
    "בלנדריה החדשה",
    "בנק ישראלי חדש",
    "מיטב השירים של השנה",
    "פניקס, אריזונה",
    "סרט חדש בהקרנת IMAX",
    "תשואה max של 5%",
    "MAXIMUM ריבית",
]

print("=== Should match ===")
ok = 0
for want, text in should_match:
    got = who(text)
    good = want in got
    ok += good
    if not good:
        print(f"  FAIL  {want}: {text}  -> {got}")
print(f"  {ok}/{len(should_match)} matched the right player")

print("=== Should not match (noise) ===")
bad = 0
for text in should_not:
    got = who(text)
    if got:
        bad += 1
        print(f"  FAIL  {text}  -> {got}")
print(f"  {len(should_not) - bad}/{len(should_not)} correctly ignored")

print("=== Made-up week file (2026-11-22_news.csv) ===")
with open(ROOT / "markets/israeli-credit/news/2026-11-22_news.csv", encoding="utf-8-sig", newline="") as f:
    rows = list(csv.DictReader(f))
full = cn.KeywordMatcher(cfg["keywords"], cfg.get("exclude_phrases"))  # old matcher, keywords only
he_rows = [r for r in rows if r["language"] == "he"]
by_player = Counter()
new_only = []
for r in he_rows:
    p = who(r["title"])
    for x in dict.fromkeys(p):
        by_player[x] += 1
    if p and not full.find(r["title"]):
        new_only.append((p, r["source"], r["title"]))
print(f"  Hebrew rows: {len(he_rows)}; titles naming a player: {sum(1 for r in he_rows if who(r['title']))}")
for name, n in by_player.most_common():
    print(f"    {name}: {n}")
print(f"  Titles a player name catches that no keyword caught: {len(new_only)}")
for p, s, t in new_only:
    print(f"    [{', '.join(p)}] {s}: {t}")
print("  All Hebrew titles naming a player:")
for r in he_rows:
    p = who(r["title"])
    if p:
        print(f"    [{', '.join(dict.fromkeys(p))}] {r['title']}")

print("=== English name BoI and calcalistech.com ===")
tf = cn.TitleFilter(cfg["keywords"], cfg.get("key_players"), cfg.get("exclude_phrases"))
en_cases = [("BoI governor: We're seeing inflationary pressures", True),
            ("BOI keeps rate at 3.25%", True),
            ("boi of the year", False)]
en_ok = 0
for title, want in en_cases:
    got = any("Bank of Israel" in h for h in tf.matches(title))
    en_ok += got == want
    if got != want:
        print(f"  FAIL  {title!r}: matched={got}, expected {want}")
host_ok = cn.domain_to_source("www.calcalistech.com", cfg["source_domains"]) == "Calcalist"
if not host_ok:
    print("  FAIL  www.calcalistech.com is not counted as Calcalist")
print(f"  {en_ok + host_ok}/{len(en_cases) + 1} as expected")
ok_en = en_ok == len(en_cases) and host_ok

print("=== Query count (dry run, no network) ===")
calls = []
class FakeFetcher:
    def get_feed(self, url, label):
        calls.append(label)
        return None
cn.time.sleep = lambda s: None
from datetime import datetime
cn.collect_google_news(cfg, FakeFetcher(), datetime.now(), 7, {}, {}, [])
he = [c for c in calls if c.startswith("GN [he]")]
en = [c for c in calls if c.startswith("GN [en]")]
pl = cn.player_search_terms(players)
print(f"  Google News queries: {len(calls)} (Hebrew {len(he)}, English {len(en)})")
print(f"  of which player searches: {len(pl)}: {', '.join(pl)}")
print(f"  RSS feeds: {len(cfg['rss_feeds'])}; total requests per run: {len(calls) + len(cfg['rss_feeds'])}")
print(f"  pause between Google News queries: {cfg['gn_pause_seconds']}s")

sys.exit(0 if ok == len(should_match) and bad == 0 and ok_en else 1)
