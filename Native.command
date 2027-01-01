#!/bin/zsh
set -eu
cd "${0:A:h}"
if ! command -v node >/dev/null; then
  export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
  if [[ -s "$HOME/.nvm/nvm.sh" ]]; then
    source "$HOME/.nvm/nvm.sh"
  fi
fi
if ! command -v node >/dev/null; then
  echo 'Install Node 22 or newer to run the USB check.'
  exit 1
fi
export PATH="$HOME/.blood/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
exec node scripts/native.mjs
