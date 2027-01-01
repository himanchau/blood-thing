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
node scripts/build.mjs
if [[ -s .local/paired-device ]]; then
  exec node scripts/device.mjs deck "$(<.local/paired-device)"
fi
exec node scripts/device.mjs ready
