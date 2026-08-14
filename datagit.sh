#!/bin/bash
# Git wrapper for the LEDGER DATA repo (.gitdata) — separate from the code repo.
# Tracks only books/*.beancount and joint/books/*.beancount.
# NOTE: the code repo's .gitignore excludes these files, and worktree .gitignore
# files apply to every repo sharing the tree — so snapshot force-adds them (-f).
# Once tracked, modifications and deletions are picked up normally.
#
#   ./datagit.sh log --oneline          any git command works
#   ./datagit.sh diff                   see uncommitted ledger changes
#   ./datagit.sh snapshot "message"     stage the ledger files + commit
cd "$(dirname "$0")"
G() { git --git-dir=.gitdata --work-tree=. "$@"; }
if [ "$1" = "snapshot" ]; then
  shift
  msg="${*:-snapshot $(date +%Y-%m-%d\ %H:%M)}"
  G add -f -- books/*.beancount joint/books/*.beancount 2>/dev/null
  G add -u
  G commit -m "$msg"
else
  G "$@"
fi
