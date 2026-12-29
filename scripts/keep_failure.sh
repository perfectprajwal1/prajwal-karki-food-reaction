#!/usr/bin/env bash
# Leave a failed run's reason in the repo, where it can be read without a GitHub sign-in.
#
# out/run.log is written by scripts/step.sh. This commits the tail of it to the diagnostics
# branch with the run's own token; it never touches the branch the reel is built on.
set +e
git config user.name "food-reaction-bot"
git config user.email "food-reaction-bot@users.noreply.github.com"
mkdir -p docs
{
  echo "# $GITHUB_WORKFLOW run $GITHUB_RUN_NUMBER failed"
  echo
  echo "- commit: $GITHUB_SHA"
  echo "- run: https://github.com/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"
  echo "- at: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '```'
  if [ -s out/run.log ]; then tail -n 120 out/run.log
  else echo "out/run.log is empty: the step that failed did not run through scripts/step.sh"; fi
  echo '```'
} > docs/last-failure.md
git add docs/last-failure.md
git commit -q -m "diag: $GITHUB_WORKFLOW run $GITHUB_RUN_NUMBER failed, here is what it said"
git push -f origin HEAD:refs/heads/diagnostics
