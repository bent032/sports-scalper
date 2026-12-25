"""One name per team, so Kalshi, Polymarket, ESPN and sportsbooks can be matched.

Pro teams use the fixed list below. College and soccer teams are learned from ESPN's scoreboard, which
gives every team's place name, full name and short name."""
import re
import unicodedata
_RAW = {
"NBA": """Hawks ATL|Celtics BOS|Nets BKN BRK|Hornets CHA CHO|Bulls CHI|Cavaliers CLE|Mavericks DAL|Nuggets DEN
Pistons DET|Warriors GSW GS|Rockets HOU|Pacers IND|Clippers LAC|Lakers LAL|Grizzlies MEM|Heat MIA|Bucks MIL
Timberwolves MIN|Pelicans NOP NO|Knicks NYK NY|Thunder OKC|Magic ORL|76ers PHI|Suns PHX PHO|Trail_Blazers POR
Kings SAC|Spurs SAS SA|Raptors TOR|Jazz UTA UTAH|Wizards WAS WSH""",
"NFL": """Cardinals ARI|Falcons ATL|Ravens BAL|Bills BUF|Panthers CAR|Bears CHI|Bengals CIN|Browns CLE|Cowboys DAL
Broncos DEN|Lions DET|Packers GB|Texans HOU|Colts IND|Jaguars JAC JAX|Chiefs KC|Raiders LV|Chargers LAC|Rams LA LAR
Dolphins MIA|Vikings MIN|Patriots NE|Saints NO|Giants NYG|Jets NYJ|Eagles PHI|Steelers PIT|49ers SF|Seahawks SEA
Buccaneers TB|Titans TEN|Commanders WAS WSH""",
"MLB": """Diamondbacks ARI AZ|Braves ATL|Orioles BAL|Red_Sox BOS|Cubs CHC|White_Sox CWS CHW|Reds CIN|Guardians CLE
Rockies COL|Tigers DET|Astros HOU|Royals KC KCR|Angels LAA|Dodgers LAD|Marlins MIA|Brewers MIL|Twins MIN|Mets NYM
Yankees NYY|Athletics ATH OAK|Phillies PHI|Pirates PIT|Padres SD SDP|Giants SF SFG|Mariners SEA|Cardinals STL
Rays TB TBR|Rangers TEX|Blue_Jays TOR|Nationals WSH WAS""",
"NHL": """Ducks ANA|Bruins BOS|Sabres BUF|Flames CGY CAL|Hurricanes CAR|Blackhawks CHI|Avalanche COL|Blue_Jackets CBJ
Stars DAL|Red_Wings DET|Oilers EDM|Panthers FLA|Kings LA LAK|Wild MIN|Canadiens MTL MON|Predators NSH NAS|Devils NJ NJD
Islanders NYI|Rangers NYR|Senators OTT|Flyers PHI|Penguins PIT|Sharks SJ SJS|Kraken SEA|Blues STL|Lightning TB TBL
Maple_Leafs TOR|Mammoth UTA UTAH|Canucks VAN|Golden_Knights VGK VEG LV|Capitals WSH WAS|Jets WPG WIN""",
}
ABBR, NAMES = {}, {}
for lg, raw in _RAW.items():
    ABBR[lg], NAMES[lg] = {}, []
    for item in raw.replace("\n", "|").split("|"):
        name, *abbrs = item.split()
        name = name.replace("_", " ")
        NAMES[lg].append(name)
        for a in abbrs:
            ABBR[lg][a] = name


LEARNED = {"college": {}, "EPL": {}}
GROUP = {"NCAAMB": "college", "NCAAF": "college", "EPL": "EPL"}
DRAW = "Draw"


def _norm(x):
    x = unicodedata.normalize("NFKD", x or "").encode("ascii", "ignore").decode().lower().replace("&", " and ")
    x = re.sub(r"[^a-z0-9 ]", " ", re.sub(r"['.]", "", x))
    x = re.sub(r"\b(a?fc)\b", " ", x)                              # "Leeds United FC", "AFC Bournemouth"
    return re.sub(r" st$", " state", " ".join(x.split()))         # "Kent St." = "Kent State"


def learn(league, t):
    """Remember one team from ESPN. A name shared by two schools is thrown out, not guessed."""
    known, loc = LEARNED[GROUP[league]], t.get("location") or ""
    plain = re.sub(r" (U|University)$", "", loc)                   # "Seattle U" = "Seattle"
    names = {loc, plain, t.get("displayName"), f"{plain} {t.get('name') or ''}", t.get("shortDisplayName")}
    if loc == "Miami":
        names |= {"Miami (FL)", "Miami FL", "Miami Florida"}
    names |= {{"Tottenham Hotspur": "Tottenham", "Wolverhampton Wanderers": "Wolverhampton", "Newcastle United": "Newcastle",
               "Brighton & Hove Albion": "Brighton", "West Ham United": "West Ham", "Nottingham Forest": "Nottingham"}.get(loc)}
    for n in filter(None, map(_norm, names)):
        if known.setdefault(n, loc) != loc:
            known[n] = None


def team(league, text):
    """'BOS', 'Celtics' or 'Boston Celtics' -> 'Celtics'. None if unknown."""
    if league in GROUP:
        return LEARNED[GROUP[league]].get(_norm(text))
    text = (text or "").strip()
    if text.upper() in ABBR[league]:
        return ABBR[league][text.upper()]
    low = text.lower()
    if low == "blazers":
        return "Trail Blazers"
    for n in NAMES[league]:
        if low == n.lower() or low.endswith(" " + n.lower()):
            return n
    return None
