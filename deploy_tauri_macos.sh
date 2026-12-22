#!/bin/sh
set -eu

cd "$(dirname "$0")"
source_app="$PWD/src-tauri/target/release/bundle/macos/Tara.app"
apps=/Applications
current="$apps/Tara.app"
rollback="$apps/Tara-rollback.app"
lock="$apps/.tara-deploy.lock"
bundle_id=com.tarasi.desktop
stage=
installed=0
complete=0

validate_app() {
  [ -d "$1" ] && [ ! -L "$1" ] && \
    [ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$1/Contents/Info.plist" 2>/dev/null)" = "$bundle_id" ] && \
    [ -x "$1/Contents/MacOS/tara-desktop" ]
}

running() {
  pgrep -f '^/Applications/Tara\.app/Contents/MacOS/tara-desktop( |$)' >/dev/null
}

quit_current() {
  if running; then
    osascript -e 'tell application id "com.tarasi.desktop" to quit' >/dev/null || return 1
    count=0
    while running && [ "$count" -lt 30 ]; do
      sleep 1
      count=$((count + 1))
    done
    if running; then
      echo 'Tara did not quit; deployment stopped.' >&2
      return 1
    fi
  fi
}

cleanup() {
  result=$?
  trap - EXIT HUP INT TERM
  if [ "$complete" -eq 0 ] && [ -n "$stage" ]; then
    if [ "$installed" -eq 1 ]; then
      if quit_current && mv "$current" "$stage/failed.app"; then
        installed=0
      else
        echo "Could not stop the new app. Recovery files: $stage" >&2
        stage=
      fi
    fi
    if [ -n "$stage" ] && [ -d "$stage/previous.app" ]; then
      if mv "$stage/previous.app" "$current"; then
        open "$current" || echo 'Could not relaunch the restored app.' >&2
      else
        echo "Could not restore current app. Recovery files: $stage" >&2
        stage=
      fi
    fi
    if [ -n "$stage" ] && [ -d "$stage/old-rollback.app" ]; then
      mv "$stage/old-rollback.app" "$rollback" || {
        echo "Could not restore rollback. Recovery files: $stage" >&2
        stage=
      }
    fi
  fi
  if [ -n "$stage" ]; then rm -rf "$stage" || echo "Could not remove $stage" >&2; fi
  rmdir "$lock" || echo "Could not remove $lock" >&2
  exit "$result"
}

validate_app "$source_app" || { echo 'Invalid Tara build bundle.' >&2; exit 1; }
if [ -e "$current" ]; then validate_app "$current" || { echo 'Invalid current Tara bundle.' >&2; exit 1; }; fi
if [ -e "$rollback" ]; then validate_app "$rollback" || { echo 'Invalid rollback bundle.' >&2; exit 1; }; fi
mkdir "$lock" || { echo 'Another deployment may be active.' >&2; exit 1; }
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
stage=$(mktemp -d "$apps/.tara-deploy.XXXXXX")
ditto "$source_app" "$stage/new.app"
validate_app "$stage/new.app" || { echo 'Staged bundle is invalid.' >&2; exit 1; }
quit_current
if [ -d "$current" ]; then mv "$current" "$stage/previous.app"; fi
mv "$stage/new.app" "$current"
installed=1
open "$current"
count=0
while ! running && [ "$count" -lt 30 ]; do
  sleep 1
  count=$((count + 1))
done
running || { echo 'Tara failed to launch; restoring the previous app.' >&2; exit 1; }
sleep 2
running || { echo 'Tara exited after launch; restoring the previous app.' >&2; exit 1; }

if [ -d "$stage/previous.app" ]; then
  if [ -d "$rollback" ]; then mv "$rollback" "$stage/old-rollback.app"; fi
  mv "$stage/previous.app" "$rollback"
fi
complete=1
echo "Tara is running. Current: $current; rollback: $rollback"
