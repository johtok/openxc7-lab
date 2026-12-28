# `PS7` `M_AXI_GP0` (`0x4000_0000`) Audit & Diagnosis Checklist

Status: **Open** (awaiting one power cycle of `ebaz` at `192.168.50.100`).

## What Is Already Eliminated
- **RTL FSM bugs:** A combinational slave (`ebaz_shell_comb.v` with `ARREADY=RVALID=RLAST=1`) still hung on the first `devmem 0x40000000` read.
- **Watchdog safety:** `ebaz_ctl` enables real `cdns-wdt` hardware reset (`0x00ABC033` at `0xF8005000`), automatically recovering stalled AXI3 reads in `<18 s`.
- **Known SLCR gates cleared:** `FPGA0_THR_CNT` (`0xF8000178 = 0`), `LVL_SHFTR_EN` (`0xF8000900 = 0xF`), `FPGA_RST_CTRL` (`0xF8000240 = 0`), `TZ_FPGA_M` (`0xF8900020 = 0`).

## Remaining Root-Cause Hypotheses (in test order once `ebaz` is online)
1. ~~**Verify `fclk0_buf` actually toggles in PL**~~ — **PROVEN LIVE ON SILICON (`2026-12-26`)!**
   - Loaded `artifacts/shells/ebaz_gpio_pacc/top.bin` (`32` packed `DSP48E1`s = 64 `UINT4` MACs/cyc, `0 CARRY4`) in **`33.31 ms`** (`state=operating`, SSH alive).
   - Clearing `FPGA0_THR_CNT` (`0xF8000178: 1 -> 0`) enabled live `50 MHz` `FCLK0`.
   - `EMIOGPIO` bank 2 (`rst=bit2`, `en=bit3`, `obs=bit4` at `0xE000A068`): reset held `obs=0` (`0x00000003`), enabling toggled `obs` live (`0x13`/`0x03` across 10 samples), pausing froze `obs`, re-reset returned `0x00000003`.
   - **Conclusion:** `FCLK0 → BUFG` is 100% healthy in silicon; the `M_AXI_GP0` (`0x4000_0000`) stall is strictly in `MAXIGP0` routing/tie-offs (`prjxray`/`bit2fasm`) or `gp0_aresetn` / `GP0` SLCR bits.
2. **Check `nextpnr-xilinx` / PrjXRay `MAXIGP0` tie-offs & FASM features** — Run `bit2fasm` on `ebaz_shell.bit` and verify:
   - `PSS_ALTO_CORE_PAD` / `PS7` `MAXIGP0ACLK` routing PIPs are emitted.
   - `MAXIGP0ARESETN`, `MAXIGP0ARVALID`, `MAXIGP0RREADY`, `MAXIGP0ARREADY`, `MAXIGP0RVALID`, `MAXIGP0RLAST` are not inverted or left unconnected in `prjxray`.
3. **Check `SLCR` `APER_CLK_CTRL` & `FPGA_RST_CTRL` / `GP0` enable bits** — Confirm `SLCR.UNLOCK` (`0xF8000008 = 0xDF0D`), readback `0xF8000170`, `0xF8000178`, `0xF8000240`, `0xF8000900`, and `0xF800092C` (`AFI`/GP0) before issuing the read.
4. ~~**Check `ebaz_shell.v` `aresetn` polarity**~~ — **PROVEN LIVE ON SILICON (`2026-12-26`) via [ebaz_gpio_gp0_probe.v](../hardware/wrapper/ebaz_gpio_gp0_probe.v)!**
   - `PROBE_0 = 0xE6B87C33`, `PROBE_1 = 0xE8425E33`, `PROBE_2 = 0xEBB8F233`:
     - **`fclk_resetn[0]` (bit 4) = `1`** (released, healthy)
     - **`gp0_aresetn` (bit 5) = `1`** (released, healthy)
     - **`hb[20:0]` (bits `[27:8]` + bit 6)** incrementing live at `50 MHz`
     - **`ar_seen` (bit 7) = `0`** (no read issued during probe)
   - **Conclusion:** Clocks and both resets are 100% healthy in silicon! The `0x4000_0000` hang is definitively isolated to `PS7` `MAXIGP0` `prjxray`/FASM routing or `SLCR` `GP0` enablement.

## Next Immediate Command (after power cycle)
```sh
ping -c 1 -W 2 192.168.50.100 && ssh ebaz 'uname -a; uptime'
```
Then upload and run `artifacts/shells/ebaz_gpio_pacc/top.bin` via watchdog-guarded `reload_safe.sh`.
