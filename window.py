"""How many minutes should an automatic run last if it starts right now? 0 = no games worth watching.

GitHub can start scheduled runs hours late, so the schedule fires every hour and this decides what to do."""
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

END = 50                    # stop at 12:50 AM New York time
EVENING = 18 * 60 + 30      # weekdays start at 6:30 PM
MIDDAY = 11 * 60 + 45       # Friday to Sunday start at 11:45 AM


def minutes(now):
    now = now.astimezone(ZoneInfo("America/New_York"))
    m = now.hour * 60 + now.minute
    if m < END:
        left = END - m
    elif m >= (MIDDAY if now.weekday() >= 4 else EVENING):
        left = 24 * 60 + END - m
    else:
        return 0
    return min(left, 330) if left >= 15 else 0


if __name__ == "__main__":
    print(sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else minutes(datetime.now(ZoneInfo("UTC"))))
