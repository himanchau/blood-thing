#!/bin/sh
cd "$(dirname "$0")" || exit 1
./install "$@"
result=$?
if [ "$result" -ne 0 ]; then
  printf '\nPress Return to close. '
  read -r answer
fi
exit "$result"
