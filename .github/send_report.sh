#!/bin/bash
# Save the day's report to results/reports/DAY.md. Nothing is emailed or posted: Claude reads the file.
set -e
if [ -n "$DRILL" ]; then DAY=$(cat results/trades-*.csv | grep -oE "[A-Z]+:20[0-9-]{8}:" | cut -d: -f2 | sort | tail -1)
elif compgen -G "data/run-*.json" > /dev/null; then DAY=$(python3 -c 'import glob,json; print(json.load(open(sorted(glob.glob("data/run-*.json"))[-1]))["day"])')
else DAY=$(python3 window.py | cut -d" " -f1); fi
if [ -z "$DRILL" ] && [ -e "results/reports/$DAY.md" ]; then echo "Report for $DAY already exists"; exit 0; fi
python bot.py daily --data results --day "$DAY" > report.md
cat report.md >> "$GITHUB_STEP_SUMMARY"
if [ -n "$DRILL" ]; then echo "Drill: report for $DAY made, not saved"; exit 0; fi
mkdir -p results/reports; cp report.md "results/reports/$DAY.md"; bash .github/save.sh "Report for $DAY"
echo "Report for $DAY saved"
