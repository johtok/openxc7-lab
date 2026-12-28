#!/bin/sh
# Safe detached PL reload with static IP restore AND hardware watchdog guard.
# If reload fails or gateway ping fails, Zynq hardware watchdog auto-reboots
# back to the known-good BOOT.BIN on the microSD card (~15s).
set -u
IMG=$1
LOG=/root/reload.log
echo "=== safe reload (wdt-guarded) $IMG ===" > "$LOG"
sync

/tmp/ebaz_ctl wdt-reboot 15 >> "$LOG" 2>&1 &
WDT_PID=$!

ip link set eth0 down
/tmp/ebaz_ctl load "$IMG" >> "$LOG" 2>&1
rc=$?
echo "load rc=$rc state=$(cat /sys/class/fpga_manager/fpga0/state)" >> "$LOG"
if [ "$rc" -eq 0 ]; then
    /tmp/ebaz_ctl slcr-enable >> "$LOG" 2>&1 || true
    /tmp/ebaz_ctl reset-pl >> "$LOG" 2>&1 || true
fi
sync

ip link set eth0 up
ip addr flush dev eth0
ip addr add 192.168.50.100/24 dev eth0
ip route replace default via 192.168.50.1 dev eth0

OK=0
if [ "$rc" -eq 0 ]; then
    for i in 1 2 3 4; do
        if ping -c 1 -W 2 192.168.50.1 >/dev/null 2>&1; then
            OK=1
            break
        fi
        sleep 1
    done
fi

if [ "$OK" -eq 1 ]; then
    /tmp/ebaz_ctl wdt-stop >> "$LOG" 2>&1
    kill "$WDT_PID" 2>/dev/null || true
    echo "SUCCESS: gateway reachable, watchdog disarmed" >> "$LOG"
else
    echo "FAIL: leaving watchdog armed for auto-reboot" >> "$LOG"
fi
ip -br addr show eth0 >> "$LOG"
sync
exit "$rc"
