# Hardware Runner & EBAZ4205 Shell

## Verified Platform Shell
`hardware/wrapper/ebaz_shell.v` preserves the proven `EMIOENET0` (`eth0`) and
`EMIOUART0` (`H16`/`H17` → `ttyPS1`) routes from
`../ebaz4205-bringup/emio-uart/openxc7/top.v`, and attaches a minimal AXI3
single-beat slave (`axil_test_regs.v`) to `PS7` `M_AXI_GP0` (`0x4000_0000`).

First build (`artifacts/shell/ebaz_shell.bit`, 2.0 MB, 0 errors):
- **LUT:** `809 / 17,600` (4.6%)
- **FF:** `308 / 35,200` (0.9%)
- **DSP48E1:** `1 / 80` (includes `mac_int8_1` DUT)
- **CARRY4:** `27 / 4,400`
- **Fmax (`fclk0_buf`):** `188.08 MHz`

## Register Map (`0x4000_0000`)
| Offset | Name | Access | Description |
| --- | --- | --- | --- |
| `0x00` | `DESIGN_ID` | RO | Design identifier (`0xEBAZ_0001` for `mac_int8_1`) |
| `0x04` | `IF_VERSION` | RO | Interface version (`0x0001_0000`) |
| `0x08` | `CONTROL` | RW | `bit0`: start, `bit1`: soft reset (both self-clearing) |
| `0x0C` | `STATUS` | RO | `bit0`: busy, `bit1`: done, `bit2`: error |
| `0x10` | `CYC_LO` | RO | Cycle counter [31:0] |
| `0x14` | `CYC_HI` | RO | Cycle counter [63:32] |
| `0x18` | `SEED` | RW | Deterministic LFSR seed |
| `0x1C` | `ERR_CNT` | RO | Error count (reserved / 0 for checksum mode) |
| `0x20` | `CHECKSUM` | RO | DUT result checksum |
| `0x24` | `WORK_ITEMS` | RW | Number of cycles/items to run |

## Test Client
Run on the board as root (uses `/dev/mem`; `CONFIG_STRICT_DEVMEM` is off on stock `5.1.5`):
```bash
scp runner/hw_test.py ebaz:/tmp/hw_test.py
ssh ebaz 'python3 /tmp/hw_test.py --seed 0xACE1BEEF --items 1024'
```

## Live PL Reconfiguration — Verified Working!
Implemented with **Option A** (no kernel rebuild, no SD-card swap, NAND untouched):
- `hardware/fpga_load/fpga_load.ko` (109 KB, `vermagic: 5.1.5 SMP mod_unload ARMv7 p2v8`) wraps Linux's built-in `of_fpga_mgr_get()` + `fpga_mgr_load()` on `/amba/devcfg@f8007000`, exposing `/dev/fpga_load` (0600, root-only, 4 MiB max, sync-word check, ioctl commit).
- `hardware/fpga_load/bit2bin.py --swap32` converts `.bit` → raw word-swapped `.bin` (`0x665599aa`, matching `BOOT.BIN`).
- `hardware/fpga_load/ebaz_ctl` (static ARMv7 C binary) provides `load`, `slcr`, `slcr-enable`, `reset-pl`, and `test`.
- **Verified 20/20 unattended live PL reload loop (`/root/reload20.log`):**
  - Alternated `golden.bin` ↔ `shell_mac_1.bin` 20 times consecutively: **`fail=0`**, **`32.91–37.68 ms`** (median ~33.1 ms), `state=operating` on every iteration.
  - Use `hardware/fpga_load/reload_safe.sh` (instant static-IP restore `192.168.50.100/24` instead of `udhcpc`).
- **Verified Zynq hardware watchdog self-reboot (`cdns-wdt` at `0xF8005000`):**
  - `CONFIG_CADENCE_WATCHDOG=y` is built into stock `5.1.5`, though the DT omits `reset-on-timeout;`.
  - `ebaz_ctl` enables `CDNS_WDT_ZMR_ZKEY_VAL | RSTLEN_16 | RSTEN | WDEN` (`0x00ABC033`) directly at `0xF8005000`.
  - Verified with `ebaz_ctl wdt-reboot 2`: `/tmp/before_wdt2` disappeared, `uptime` reset to `0 min`, and `ebaz` came back on `192.168.50.100/24` (`state=operating`) automatically in <18 seconds.
  - `ebaz_ctl test` automatically arms an **8-second hardware watchdog** around `0x4000_0000` accesses so a stalled AXI3 bus resets the board automatically without manual power cycles.
- **Open issue (`M_AXI_GP0` at `0x4000_0000`):**
  - Found and fixed `FPGA0_THR_CNT` (`0xF8000178`) = `0x00000001` (Linux had gated `FCLK0` off!) → cleared to `0x00000000` (50 MHz).
  - Verified `LVL_SHFTR_EN=0x0f`, `FPGA_RST_CTRL=0x00`, `TZ_FPGA_M=0x00`, `IO_PLL=0x00030000`, `FPGA0_CLK_CTRL=0x00400800`.
  - Still stalled on first `0x4000_0000` read even with a pure combinational responder (`ARREADY=1, RVALID=1, RLAST=1, RDATA=0xEB42_BEEF`), cleanly auto-recovered by the 8s hardware watchdog every time.
  - **Recommended next step:** inspect a known-good `M_AXI_GP0` bitstream/PS7 config (e.g. `bit2fasm` diff) or use the already-proven `EMIOGPIO` (`e000a000.gpio`) / `EMIO` UART as a zero-risk `PS↔PL` debug channel before retrying `0x4000_0000`. Also wrap `reload_safe.sh` itself in the hardware watchdog so even a bad clock/ETH bitstream auto-reboots.
- **Bug fixed:** `0xEBAZ_0001` contained non-hex `Z` (treated as `4'bzzzz` in Verilog); updated to `0xEB42_0001` / `0xEB42_0002`.

### Safety & Recovery
- Every full bitstream loaded while Linux runs **must** keep `EMIOENET0` + `EMIOUART0` intact.
- If a bad bitstream drops Ethernet or hangs PL, **power cycle** the board to reload the known-good `BOOT.BIN` from microSD.
- **NAND stays untouched**; J7 UART remains available as an optional recovery console.
