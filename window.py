"""How many minutes should an automatic run last if it starts right now? 0 = no games worth watching.

GitHub can start scheduled runs hours late, so the schedule fires every hour and this decides what to do."""
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

END = 50                    # stop at 12:50 AM New York time
MIDDAY = 11 * 60 + 45       # start at 11:45 AM: bowl games, weekday soccer
MORNING = 7 * 60 + 15       # Saturday and Sunday start at 7:15 AM: English soccer


def minutes(now):
    now = now.astimezone(ZoneInfo("America/New_York"))
    m = now.hour * 60 + now.minute
    if m < END:
        left = END - m
    elif m >= (MORNING if now.weekday() >= 5 else MIDDAY):
        left = 24 * 60 + END - m
    else:
        return 0
    return min(left, 330) if left >= 15 else 0


if __name__ == "__main__":
    print(sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else minutes(datetime.now(ZoneInfo("UTC"))))
