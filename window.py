"""The sports day: 5 AM to 5 AM New York time, so a game that ends at 1 AM still belongs to the day before."""
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")


def sports_day(now):
    return (now.astimezone(ET) - timedelta(hours=5)).date().isoformat()


def day_ends(now):
    """5 AM, when a day is closed no matter what."""
    d = datetime.fromisoformat(sports_day(now)).replace(tzinfo=ET, hour=5)
    return d + timedelta(days=1)


def closed(day):
    """True when a day should not be watched: its report is done, or it is outside the test (start.txt to end.txt, both included)."""
    date = lambda f, other: open(f).read().strip() if os.path.exists(f) else other
    return day < date("start.txt", "") or day > date("end.txt", "9999") or os.path.exists(f"results/reports/{day}.md")


if __name__ == "__main__":
    # Used by GitHub: which day is it, and is there anything left to do?
    day = sports_day(datetime.now(ET))
    print(day, "sent" if closed(day) else "open")
