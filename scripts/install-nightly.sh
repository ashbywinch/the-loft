#!/bin/bash
# Install the user-level nightly timer for this checkout.
#
# The timer runs at 02:00 local and `Persistent=true` makes a missed run happen
# on the next boot/login. A user timer needs lingering to run while nobody is
# logged in: `loginctl enable-linger "$USER"`.
set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$unit_dir"

sed "s|@REPO@|$repo|g" "$repo/deploy/systemd/the-loft-nightly.service" > "$unit_dir/the-loft-nightly.service"
cp "$repo/deploy/systemd/the-loft-nightly.timer" "$unit_dir/the-loft-nightly.timer"

systemctl --user daemon-reload
systemctl --user enable --now the-loft-nightly.timer

echo "installed the-loft-nightly.timer for $repo"
echo "next: loginctl enable-linger \"$USER\"  (so it runs while you are logged out)"
echo "check: systemctl --user list-timers the-loft-nightly.timer"
