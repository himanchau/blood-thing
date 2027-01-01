#!/bin/sh
set -eu
for arg do
  case "$arg" in *.ll) cp "$arg" "$CAPTURE/" ;; esac
done
exec clang "$@"
