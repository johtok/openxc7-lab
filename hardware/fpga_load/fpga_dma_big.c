// SPDX-License-Identifier: GPL-2.0
/*
 * Coherent DDR3 DMA buffer allocator (default 1 MiB, max 4 MiB) for
 * Zynq S_AXI_HP0/HP1 weight-streaming overlays.
 *
 * Exposes /dev/fpga_dma_big:
 *   - ioctl(fd, FPGA_DMA_GET_PHYS, &phys_u64) returns DMA bus address
 *   - ioctl(fd, FPGA_DMA_GET_SIZE, &size_u64) returns allocated byte count
 *   - mmap() maps the coherent buffer directly into userspace
 */
#include <linux/dma-mapping.h>
#include <linux/fs.h>
#include <linux/ioctl.h>
#include <linux/miscdevice.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/uaccess.h>

#define FPGA_DMA_GET_PHYS _IOR('D', 1, u64)
#define FPGA_DMA_GET_SIZE _IOR('D', 2, u64)

static unsigned int size_kb = 1024;
module_param(size_kb, uint, 0444);
MODULE_PARM_DESC(size_kb, "Coherent DMA buffer size in KiB (default 1024, max 4096)");

static void *dma_vaddr;
static dma_addr_t dma_handle;
static size_t dma_bytes;

static long fpga_dma_big_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
	u64 val;

	switch (cmd) {
	case FPGA_DMA_GET_PHYS:
		val = (u64)dma_handle;
		break;
	case FPGA_DMA_GET_SIZE:
		val = (u64)dma_bytes;
		break;
	default:
		return -ENOTTY;
	}
	if (copy_to_user((void __user *)arg, &val, sizeof(val)))
		return -EFAULT;
	return 0;
}

static int fpga_dma_big_mmap(struct file *file, struct vm_area_struct *vma)
{
	size_t size = vma->vm_end - vma->vm_start;

	if (size > dma_bytes)
		return -EINVAL;
	vma->vm_page_prot = pgprot_noncached(vma->vm_page_prot);
	return remap_pfn_range(vma, vma->vm_start,
			       PFN_DOWN(dma_handle), size,
			       vma->vm_page_prot);
}

static const struct file_operations fpga_dma_big_fops = {
	.owner          = THIS_MODULE,
	.unlocked_ioctl = fpga_dma_big_ioctl,
	.mmap           = fpga_dma_big_mmap,
};

static struct miscdevice fpga_dma_big_dev = {
	.minor = MISC_DYNAMIC_MINOR,
	.name  = "fpga_dma_big",
	.fops  = &fpga_dma_big_fops,
};

static int __init fpga_dma_big_init(void)
{
	int ret;

	if (size_kb < 64 || size_kb > 4096)
		size_kb = 1024;
	dma_bytes = (size_t)size_kb * 1024U;

	ret = misc_register(&fpga_dma_big_dev);
	if (ret)
		return ret;
	ret = dma_set_mask_and_coherent(fpga_dma_big_dev.this_device, DMA_BIT_MASK(32));
	if (ret)
		pr_warn("fpga_dma_big: dma_set_mask_and_coherent returned %d\n", ret);
	dma_vaddr = dma_alloc_coherent(fpga_dma_big_dev.this_device, dma_bytes,
				       &dma_handle, GFP_KERNEL);
	if (!dma_vaddr) {
		misc_deregister(&fpga_dma_big_dev);
		return -ENOMEM;
	}
	pr_info("fpga_dma_big: allocated %zu bytes at phys 0x%llx\n",
		dma_bytes, (unsigned long long)dma_handle);
	return 0;
}

static void __exit fpga_dma_big_exit(void)
{
	if (dma_vaddr)
		dma_free_coherent(fpga_dma_big_dev.this_device, dma_bytes,
				  dma_vaddr, dma_handle);
	misc_deregister(&fpga_dma_big_dev);
}

module_init(fpga_dma_big_init);
module_exit(fpga_dma_big_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Coherent DDR3 DMA buffer allocator (1 MiB) for weight-streaming HP0/HP1");
