#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Count every packet the app sends off the device while the instrumented scans run, and fail
# on any (legal-review §13: no upload, no telemetry). The emulator's kernel counts them by the
# app's user id, for IPv4 and IPv6, on every interface but loopback; the instrumented tests run
# in the app's own process. DNS lookups go through the system resolver under its own id, so a
# lookup is not counted, but any connection after it is.
#   android/no-app-traffic.sh start   # app installed, adb root on an emulator
#   android/no-app-traffic.sh check   # after the tests
set -euo pipefail

app=app.openworld
rule() { echo "-m owner --uid-owner $1 ! -o lo"; }

case "${1:?usage: no-app-traffic.sh start|check}" in
  start)
    adb root >/dev/null
    adb wait-for-device
    uid=$(adb shell pm list packages -U "$app" | sed -n "s/^package:$app uid:\([0-9]*\).*/\1/p")
    test -n "$uid" || { echo "$app is not installed" >&2; exit 1; }
    for table in iptables ip6tables; do
      adb shell "$table -I OUTPUT 1 $(rule "$uid")"
    done
    echo "$uid" > "${RUNNER_TEMP:-/tmp}/openworld-app-uid"
    echo "counting packets from uid $uid"
    ;;
  check)
    uid=$(cat "${RUNNER_TEMP:-/tmp}/openworld-app-uid")
    total=0
    for table in iptables ip6tables; do
      line=$(adb shell "$table -nvxL OUTPUT" | grep "owner UID match $uid" | head -1)
      test -n "$line" || { echo "the $table counting rule is gone" >&2; exit 1; }
      packets=$(echo "$line" | awk '{print $1}')
      echo "$table: $packets packets from $app"
      total=$((total + packets))
    done
    if [ "$total" -ne 0 ]; then
      echo "::error::$app sent $total packets off the device during the scans"
      exit 1
    fi
    echo "no packets left the device from $app"
    ;;
esac
