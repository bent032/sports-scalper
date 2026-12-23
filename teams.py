"""One name per team (the nickname), so Kalshi, Polymarket, ESPN and sportsbooks can be matched."""
_RAW = {
"NBA": """Hawks ATL|Celtics BOS|Nets BKN BRK|Hornets CHA CHO|Bulls CHI|Cavaliers CLE|Mavericks DAL|Nuggets DEN
Pistons DET|Warriors GSW GS|Rockets HOU|Pacers IND|Clippers LAC|Lakers LAL|Grizzlies MEM|Heat MIA|Bucks MIL
Timberwolves MIN|Pelicans NOP NO|Knicks NYK NY|Thunder OKC|Magic ORL|76ers PHI|Suns PHX PHO|Trail_Blazers POR
Kings SAC|Spurs SAS SA|Raptors TOR|Jazz UTA UTAH|Wizards WAS WSH""",
"NFL": """Cardinals ARI|Falcons ATL|Ravens BAL|Bills BUF|Panthers CAR|Bears CHI|Bengals CIN|Browns CLE|Cowboys DAL
Broncos DEN|Lions DET|Packers GB|Texans HOU|Colts IND|Jaguars JAC JAX|Chiefs KC|Raiders LV|Chargers LAC|Rams LA LAR
Dolphins MIA|Vikings MIN|Patriots NE|Saints NO|Giants NYG|Jets NYJ|Eagles PHI|Steelers PIT|49ers SF|Seahawks SEA
Buccaneers TB|Titans TEN|Commanders WAS WSH""",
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


def team(league, text):
    """'BOS', 'Celtics' or 'Boston Celtics' -> 'Celtics'. None if unknown."""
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
