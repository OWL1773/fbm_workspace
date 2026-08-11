#!/bin/sh
set -eu

if [ ! -f /var/lib/clamav/main.cvd ]; then
  freshclam --stdout
fi

freshclam \
  --checks="${FRESHCLAM_CHECKS:-12}" \
  --daemon \
  --foreground \
  --stdout \
  --user=clamav &

exec clamd --foreground
