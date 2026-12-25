import requests,json,collections
G="https://gamma-api.polymarket.com"; K="https://external-api.kalshi.com/trade-api/v2"
def g(u,**k):
    r=requests.get(u,params=k,timeout=40)
    return r.json() if r.status_code==200 else print("HTTP",r.status_code,r.url)
sp=g(G+"/sports") or []
print("POLY CODES",[(s["sport"],s.get("series"),s.get("tags")) for s in sp if s["sport"] in("cfb","ncaaf","mlb","epl","lal","laliga","sea","bun","fl1","ucl","mls","cbb")])
for s in ("KXNCAAFGAME","KXMLBGAME","KXEPLGAME","KXLALIGAGAME","KXSERIEAGAME","KXBUNDESLIGAGAME","KXLIGUE1GAME","KXUCLGAME","KXMLSGAME"):
    d=g(K+"/events",series_ticker=s,status="open",with_nested_markets="true",limit=200)
    ev=(d or {}).get("events",[]); print("==",s,len(ev))
    for e in ev[:3]+ev[-2:]: print("  ",e["event_ticker"],e["title"],[(m["ticker"].split("-")[-1],m["yes_sub_title"]) for m in e["markets"]])
    x=g(K+"/series/"+s); print("   fee",x and (x["series"].get("fee_type"),x["series"].get("fee_multiplier")))
for code in ("cfb","mlb","epl","lal","sea","bun","fl1","ucl"):
    s=next((x for x in sp if x["sport"]==code),None)
    if not s: print("no code",code); continue
    tags=[t for t in s["tags"].split(",") if t not in("1","100639")]
    print("==POLY",code,s["series"],tags)
    for t in tags[:2]:
        ms=g(G+"/markets",tag_id=t,closed="false",sports_market_types="moneyline",limit=100) or []
        print("  tag",t,len(ms),[(m["slug"],m["outcomes"],m.get("groupItemTitle")) for m in ms[:9]])
    ev=g(G+"/events",series_id=s["series"],closed="false",limit=6) or []
    for e in ev[:4]: print("  ev",e["slug"],e.get("startTime"),[(m["slug"],m.get("sportsMarketType"),m["outcomes"],m.get("groupItemTitle")) for m in e["markets"] if m.get("sportsMarketType")=="moneyline"][:3])
for p,x in (("football/college-football",dict(groups=80,limit=300,dates="20261226-20261231")),("soccer/eng.1",dict(dates="20261226-20261231")),("soccer/esp.1",dict(dates="20261226-20270106")),("soccer/ita.1",dict(dates="20261226-20270106")),("soccer/ger.1",dict(dates="20261226-20270110")),("baseball/mlb",dict(dates="20261001-20261031",limit=5))):
    d=g("https://site.api.espn.com/apis/site/v2/sports/"+p+"/scoreboard",**x) or {}
    ev=d.get("events",[]); print("==ESPN",p,len(ev))
    for e in ev[:14]: print("  ",e["date"],e["status"]["type"]["state"],[(c["team"].get("location"),c["team"].get("name"),c["team"].get("displayName"),c["team"].get("shortDisplayName"),c["team"].get("abbreviation")) for c in e["competitions"][0]["competitors"]])
