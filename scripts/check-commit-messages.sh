#!/usr/bin/env sh
# Check that every non-merge commit in a range follows Conventional Commits.
#
# Usage:  scripts/check-commit-messages.sh <rev-range>
#   e.g.  scripts/check-commit-messages.sh origin/main..HEAD
#
# Requires: pip install conventional-pre-commit  (included in requirements/dev.txt)
set -eu

range="${1:?usage: $0 <rev-range>}"
msg_file="$(mktemp)"
trap 'rm -f "$msg_file"' EXIT

failed=0
for sha in $(git rev-list --no-merges --reverse "$range"); do
    git log -1 --format=%B "$sha" > "$msg_file"
    subject="$(git log -1 --format='%h %s' "$sha")"
    if output="$(conventional-pre-commit --no-color "$msg_file" 2>&1)"; then
        echo "ok    $subject"
    else
        echo "FAIL  $subject"
        echo "$output" | sed 's/^/      /'
        failed=1
    fi
done

exit "$failed"
