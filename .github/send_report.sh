#!/bin/bash
# Post the day's report as a comment on the "Daily bot reports" issue. GitHub emails it to the owner.
set -e
if [ -n "$DRILL" ]; then DAY=$(cat results/trades-*.csv | grep -oE "[A-Z]+:20[0-9-]{8}:" | cut -d: -f2 | sort | tail -1)
elif compgen -G "data/run-*.json" > /dev/null; then DAY=$(python3 -c 'import glob,json; print(json.load(open(sorted(glob.glob("data/run-*.json"))[-1]))["day"])')
else DAY=$(python3 window.py | cut -d" " -f1); fi
if [ -z "$DRILL" ] && [ -e "results/reports/$DAY.md" ]; then echo "Report for $DAY was already sent"; exit 0; fi
{ if [ -n "$DRILL" ]; then echo "**This is a test of the report. Ignore the numbers.**"; echo; fi
  python bot.py daily --data results --day "$DAY"
  echo; echo "@$GITHUB_REPOSITORY_OWNER [See the runs]($GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions)"; } > report.md
cat report.md >> "$GITHUB_STEP_SUMMARY"
N=$(gh issue list --state open --search "Daily bot reports in:title" --json number,title --jq '[.[] | select(.title == "Daily bot reports")][0].number // empty')
if [ -z "$N" ]; then
  gh issue create --title "Daily bot reports" --body-file report.md
else
  gh issue comment "$N" --body-file report.md
fi
if [ -z "$DRILL" ]; then mkdir -p results/reports; cp report.md "results/reports/$DAY.md"; bash .github/save.sh "Report for $DAY"; fi
