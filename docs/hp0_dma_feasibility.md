# `S_AXI_HP0` DDR3 DMA Feasibility Report — Live EBAZ4205 (`Linux 5.1.5`)

Probed directly on live `ssh ebaz` (`root@192.168.50.100`) before attempting any PL→DDR3 bus mastering:

## Live Hardware & Kernel Probe
| Item | Live Readback | Meaning |
| --- | --- | --- |
| `AFI0_RDCHAN` (`0xF8008000`) | `0x00000000` | `S_AXI_HP0` read channel in **64-bit** mode |
| `AFI0_WRCHAN` (`0xF8008014`) | `0x00000F00` | `S_AXI_HP0` write channel in **64-bit** mode |
| `FCLK0` (`0xF8000170`) | `0x00400800` | `50.00 MHz` stock (`LVL_SHFTR=0x0F`, `FPGA_RST=0x00`) |
| `MemTotal` / `MemFree` | `251,436 kB` / `224,444 kB` | `256 MB` DDR3 total |
| `/dev/u-dma-buf*`, `/dev/cma*` | absent | No userspace contiguous DMA allocator |
| `/proc/config.gz` `CONFIG_CMA` | **`# CONFIG_CMA is not set`** | Stock kernel has CMA disabled |

## Safe Path to `S_AXI_HP0` DMA (`500–1,000+ MiB/s`)
Because `CONFIG_CMA` is disabled in stock Buildroot 5.1.5, blind physical-address DMA writes from the PL would risk corrupting live kernel pages. The safe, clean path is a small companion ioctl in `hardware/fpga_load/fpga_load.ko` (already cross-compiled via `localhost/ebaz-kbuild:arm`):
1. Allocate a physically contiguous buffer via `dma_alloc_coherent(dev, 64 KiB, &dma_handle, GFP_KERNEL)`.
2. Return `dma_handle` to userspace and map it via `mmap` (uncached).
3. Pass `dma_handle` over `M_AXI_GP0` (`0x40000000`) to a 64-bit `S_AXI_HP0` burst master.

Measured `M_AXI_GP0` baseline (already verified live in `ebaz_gp0_bram_stream`): **`33.24 MiB/s` at `200.00 MHz`**.
