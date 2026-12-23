import requests,re
G="https://gamma-api.polymarket.com"
def g(p,**k):
    r=requests.get(G+p,params=k,timeout=40); print("==",r.url,r.status_code,len(r.content)); return r.json()
for s in g("/sports"):
    if s["sport"] in("cbb","ncaab","cfb","cwbb"): print({k:s.get(k) for k in("sport","name","series","tags")})
for off in (0,):
    for e in g("/events",series_id=10470,closed="false",limit=8):
        print(e["slug"],e.get("startTime"),[(m["slug"],m.get("sportsMarketType"),m["outcomes"]) for m in e["markets"]][:3])
for t in (101178,101954,100149):
    ms=g("/markets",tag_id=t,closed="false",sports_market_types="moneyline",limit=100)
    print(t,len(ms),[(m["slug"],m["outcomes"]) for m in ms[:40]])
for sl in ("cbb-crei-xav-2026-12-22","cbb-okla-smu-2026-12-22","cbb-gtwn-uconn-2026-12-23"):
    print(sl,len(g("/markets",slug=sl)))
r=requests.get("https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/scoreboard",params=dict(groups=50,limit=400,dates="20261222"),timeout=30).json()
print("ESPN",len(r["events"]),[(c["team"]["location"],c["team"]["shortDisplayName"]) for e in r["events"] for c in e["competitions"][0]["competitors"]])
c=""
ks=[]
while True:
    d=requests.get("https://external-api.kalshi.com/trade-api/v2/events",params=dict(series_ticker="KXNCAAMBGAME",status="open",with_nested_markets="true",limit=200,cursor=c),timeout=20).json()
    ks+=d["events"]; c=d.get("cursor")
    if not c: break
print("KALSHI",len(ks),[(e["event_ticker"][13:],[m["yes_sub_title"] for m in e["markets"]]) for e in ks])
