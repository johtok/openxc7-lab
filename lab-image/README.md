# Reproducible SSH EBAZ4205 FPGA Lab Bundle

Turn a stock `blkf2016` Buildroot `Linux 5.1.5` EBAZ4205 (`XC7Z010CLG400-1`) into a
live-reflashable, watchdog-guarded SSH FPGA appliance with **no kernel rebuild,
no repeated SD-card removal, and NAND untouched**.

## Contents (`SHA256SUMS` verified)
- `fpga_load.ko` — out-of-tree kernel module (`vermagic: 5.1.5 SMP mod_unload ARMv7 p2v8`) wrapping Linux's built-in `of_fpga_mgr_get()` + `fpga_mgr_load()` on `/amba/devcfg@f8007000`, exposing `/dev/fpga_load` (0600, root-only, 4 MiB max, sync-word check).
- `ebaz_ctl` — static ARMv7 helper (`load`, `slcr`, `slcr-enable`, `reset-pl`, `wdt-info`, `wdt-stop`, `wdt-reboot`, `test`).
- `reload_safe.sh` — watchdog-guarded live reload script (`eth0 down` → `load` → `eth0 up` + static IP restore → gateway ping → disarm watchdog; auto-reboots back to `BOOT.BIN` on failure).
- `bit2bin.py` — converts Xilinx `.bit` to word-swapped raw `.bin` (`--swap32`, `0x665599aa`).
- `Containerfile` — Debian Trixie ARMv7 cross-build image (`localhost/ebaz-kbuild:arm`) to rebuild `fpga_load.ko` and `ebaz_ctl` from source.

## Quick Setup
```sh
scp fpga_load.ko ebaz_ctl reload_safe.sh <your-shell.bin> ebaz:/tmp/
ssh ebaz 'chmod +x /tmp/ebaz_ctl /tmp/reload_safe.sh && insmod /tmp/fpga_load.ko'
ssh ebaz 'nohup /tmp/reload_safe.sh /tmp/<your-shell.bin> </dev/null >/dev/null 2>&1 &'
```

> **Critical requirement:** Because both `eth0` (`EMIOENET0`) and jumper UART (`EMIOUART0` on `H16`/`H17`) route through PL on the EBAZ4205, every full bitstream loaded live **must** preserve the PS7 EMIO pass-through wrapper (`hardware/wrapper/ebaz_shell.v`).

## Verified Status
- **Live full-PL reload:** `20/20` consecutive reloads passed (`fail=0`, `32.9–37.7 ms`, `state=operating`).
- **Hardware watchdog self-reboot:** verified (`cdns-wdt` `RSTEN=1`, `0x00ABC033` at `0xF8005000`; auto-resets back to `BOOT.BIN` in <18 s).
- **Open item:** `M_AXI_GP0` (`0x4000_0000`) read handshake still stalls on stock `blkf2016` FSBL (auto-recovered by the 8 s watchdog).
