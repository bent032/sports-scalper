import sys; sys.path.insert(0,'.')
import feeds, collections
for lg in ("NBA","NFL","NHL"):
    r=feeds.S.get(f"{feeds.PUS}/v2/leagues/{lg.lower()}/events",params=dict(limit=50,offset=0),timeout=20)
    print("==",lg,r.status_code,len(r.content))
    if r.status_code!=200: print(r.text[:200]); continue
    evs=r.json().get("events") or []
    print("events",len(evs),collections.Counter((m.get("slug") or "").split("-")[0] for e in evs for m in e.get("markets") or []))
    for e in evs[:4]+evs[-2:]:
        print(e.get("slug"),e.get("startDate"),e.get("closed"),e.get("live"),[(m.get("slug"),m.get("sportsMarketType"),[(x.get("description"),x.get("long")) for x in m.get("marketSides") or []]) for m in (e.get("markets") or []) if "winner" in str(m.get("sportsMarketType")).lower() or "moneyline" in str(m.get("sportsMarketType")).lower()][:3], "n",len(e.get("markets") or []))
    print("parsed",sum(bool(feeds.parse_pus_event(lg,e)) for e in evs))
