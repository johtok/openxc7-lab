# Initial State — EBAZ4205 + OpenXC7 Lab

Recorded: `2026-12-25`

## 1. Host Environment

- **OS / Kernel:** Linux `7.3.10-5-omarchy` (x86-64, 16 threads)
- **Memory:** 30 GiB total (~23 GiB available)
- **Disk (`/home`):** `/dev/mapper/root` 475 GiB total, **38 GiB free (93% used)** — keep container images, build artifacts, and external benchmark repos lean.
- **Installed host tools:** `podman`, `docker`, `pixi`, `uv`, `python3`, `rustc`, `cargo`, `git`.
- **Not installed on host:** `yosys`, `abc`, `nextpnr-xilinx`, `fasm2frames`, `xc7frames2bit`, `verilator`, `iverilog`, `sby`, `eqy`, `vivado`, `arm-linux-gnueabihf-gcc`, `arm-none-eabi-gcc`.

## 2. OpenXC7 Container & Chip Database

- **Container image:** `localhost/ebaz-openxc7:2026-11-28` (3.51 GB, rootless Podman)
  - Defined in [Containerfile](../openxc7/Containerfile) from `debian@sha256:110eb7328fd5fe79e6ffe98b9049db1d444f645f6978f5b3575aefdf998d4dea` (Debian Trixie).
  - Packaged release: `FPGAwars/tools-openxc7` `2026-11-28` (`apio-openxc7-linux-x86-64-20261128.tgz`, SHA256 `3350dfad8abae2c1beff1da9d4e3f35672d54a1e5290db1d095a416eb773461f`).
  - **Yosys:** `0.52 (git sha1 fee39a3284c90249e1d9684cf6944ffbbcbb8f90)`
  - **`nextpnr-xilinx`:** `Version 7077312a` (himbaechel)
  - **Binaries in `/opt/openxc7/bin/`:** `bbasm`, `bit2fasm`, `bitread`, `fasm`, `fasm2frames`, `nextpnr-xilinx`, `xc7frames2bit`, `xc7patch`, `xc7pll`.
  - **Prjxray DB:** `/opt/openxc7/share/nextpnr/external/prjxray-db` (`zynq7` present).
  - **Chip DB:** `/opt/openxc7/share/nextpnr/himbaechel/xilinx/chipdb-xc7z010.bin` (also `xc7z015`, `xc7z020`, `xc7z030`, `xc7z035`, `xc7z045`, `xc7z100`).
  - **Not yet in container:** `verilator`, `iverilog`, `sby`, `eqy`, `amaranth`.
- **Auxiliary image:** `localhost/ebaz-yosys:trixie` (166 MB).

## 3. Target Board — EBAZ4205 (`XC7Z010CLG400-1`)

- **SSH alias:** `Host ebaz` in `~/.ssh/config` → `root@192.168.50.100`, key `~/.ssh/id_ed25519_ebaz4205_lab`, `StrictHostKeyChecking yes`.
- **SSH host key:** `256 SHA256:2VQDHQs/1GPNwA/L0OvqcEmwYhOj0h1I89XykFvq9E8` (ED25519).
- **SSHD policy:** `permitrootlogin without-password`, `pubkeyauthentication yes`, `passwordauthentication no`.
- **Network (`eth0`):** `100/Full`, `carrier=1`, DHCP client (`192.168.50.100/24`), gateway `192.168.50.1`, MAC `a6:ea:f0:75:b4:5d`. `dnsmasq` disabled (`disabled.S80dnsmasq`, no UDP :67 socket).
  - Minor kernel log note: `macb e000b000.ethernet eth0: unable to generate target frequency: 25000000 Hz` before `link up (100/Full)`; 0% loss, 0 errors, ~0.825 ms RTT.
- **Linux / Boot:**
  - Kernel: `Linux buildroot 5.1.5 #1 SMP Tue Jul 2 08:44:44 CST 2019 armv7l GNU/Linux`
  - Cmdline: `root=/dev/mmcblk0p2 rootwait`
  - Partitions on `mmcblk0`: `mmcblk0p1` (8 MiB, FAT — **cannot be mounted**; `vfat` not built into kernel), `mmcblk0p2` (256 MiB ext4 root, 72 MiB fs / 26 MiB free).
  - RAM: 245 MiB total (~229 MiB available), `/tmp` is 123 MiB tmpfs.
  - NAND (`/proc/mtd`): untouched / not exposed in current kernel.
  - Supported filesystems: `ext2`, `ext3`, `ext4` (no `vfat`).

## 4. FPGA Programming & Kernel Config (Stock 5.1.5)

- **FPGA Manager:** `/sys/class/fpga_manager/fpga0` (`Xilinx Zynq FPGA Manager`, bound to `f8007000.devcfg`, state `operating`).
- **No userspace bitstream loader exposed:**
  - `/dev/xdevcfg`: absent
  - `/sys/kernel/config/device-tree/`: absent
  - `/lib/firmware`: absent
  - `/sys/class/fpga_manager/fpga0/flags` & `status`: absent
- **Relevant kernel options (from `/proc/config.gz`):**
  - Enabled: `CONFIG_FPGA=y`, `CONFIG_FPGA_MGR_ZYNQ_FPGA=y`, `CONFIG_FPGA_BRIDGE=y`, `CONFIG_FPGA_REGION=y`, `CONFIG_MODULES=y`, `CONFIG_DEVMEM=y` (`CONFIG_STRICT_DEVMEM` **not set**), `CONFIG_CONFIGFS_FS=m`.
  - Disabled: `CONFIG_OF_OVERLAY`, `CONFIG_OF_FPGA_REGION`, `CONFIG_UIO`, `CONFIG_CMA`, `CONFIG_XILINX_PR_DECOUPLER`, `VFAT`.
- **Device tree `amba` children:** standard PS peripherals (`devcfg@f8007000`, `ethernet@e000b000`, `serial@e0000000`/`e0001000`, `gpio@e000a000`, `mmc@e0100000`, `dmac@f8003000`, `slcr@f8000000`, etc.). No PL AXI peripheral nodes defined yet.

## 5. Existing PS7 / PL Shell Design

- **Working OpenXC7 shell:** [top.v](../emio-uart/openxc7/top.v) and [top.xdc](../emio-uart/openxc7/top.xdc).
  - Routes `EMIOUART0` to HelloFPGA ZJB05 jumpers (`H16` RX, `H17` TX) → Linux `/dev/ttyPS1`.
  - Routes `EMIOENET0` (4-bit MII/GMII + MDIO) directly to external PHY (`U14`, `U15`, `W16`, `Y16`, `V16`, `V17`, `Y17`, `W18`, `Y18`, `V18`, `Y19`, `W19`, `W15`, `Y14`).
  - Routes `EMIOGPIO[1:0]` to LEDs (`W14`, `W13`).
  - Instantiates `PS7` with `MAXIGP0ACLK(fclk[0])`.
- **Critical constraint for live PL reload:** both Ethernet (`eth0`) and jumper UART (`ttyPS1`) pass through the PL. Every full bitstream loaded while Linux runs **must** preserve this `PS7` EMIO pass-through shell, or Ethernet/serial will drop until power cycle.
- **Golden firmware backups:**
  - `firmware/blkf2016-0104e25-BOOT.BIN` (original blkf2016 Buildroot boot image)
  - `emio-uart/openxc7/build/BOOT.BIN` (currently verified OpenXC7 jumper-UART + Ethernet image)
  - `openxc7/smoke/build/BOOT.BIN` (standalone KEY1 → LED1 smoke test, no Ethernet/UART)
  - Packaging helper: `emio-uart/package.py` (replaces bitstream inside `BOOT.BIN` without rebuilding FSBL).

## 6. Evidence Logs Already Collected

- `evidence/jumper-runtime.txt` — `/dev/ttyPS1` login, `fpga0` `operating`.
- `evidence/lan-preparation.txt` — `dnsmasq` disabled, `eth0` switched to DHCP, SSH key-only enabled.
- `evidence/lan-ssh-test.txt` — Ethernet `100/Full`, ping 0% loss, SSH login verified.
