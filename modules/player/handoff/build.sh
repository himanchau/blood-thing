#!/bin/sh
set -eu
cd "$(dirname "$0")"
clang -fobjc-arc -Wall -Wextra -Werror -O2 -framework Foundation -framework ImageIO -framework CoreGraphics arm.m -o arm
