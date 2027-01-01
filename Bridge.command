#!/bin/zsh
set -e
cd "${0:A:h}"
if ! command -v node >/dev/null && [[ -s "$HOME/.nvm/nvm.sh" ]]; then
  source "$HOME/.nvm/nvm.sh"
fi
exec /bin/sh scripts/menu.sh
