#!/bin/bash
# Commit the results folder. Tries again if something else was pushed at the same moment.
set -e
git config user.name "sports-scalper"
git config user.email "actions@users.noreply.github.com"
git add -A results
git diff --cached --quiet && exit 0
git commit -qm "$1"
for i in 1 2 3; do git pull -q --rebase && git push -q && exit 0; sleep 5; done
exit 1
