#!/usr/bin/env bash
# Run one pipeline command and keep what it said.
#
# A failed run's log sits behind a GitHub sign-in, so the only way the next agent can read why a
# step stopped is a file in the repo. Every step runs through here: its output is appended to
# out/run.log, and scripts/keep_failure.sh commits that file to the diagnostics branch when a run
# fails. The exit status is the command's own, so a step still stops where it always did.
set -o pipefail
mkdir -p out
{
  printf '\n== %s\n' "$*"
  "$@" 2>&1
} | tee -a out/run.log
