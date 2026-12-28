// SPDX-License-Identifier: GPL-2.0
/*
 * Minimal coherent DDR3 DMA buffer allocator for Zynq S_AXI_HP0 streaming
 * on stock 5.1.5 kernels where CONFIG_CMA is disabled.
 *
 * Exposes /dev/fpga_dma:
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
#include <linux/mutex.h>
#include <linux/uaccess.h>

#define FPGA_DMA_BYTES    (64U * 1024U)
#define FPGA_DMA_GET_PHYS _IOR('D', 1, u64)
#define FPGA_DMA_GET_SIZE _IOR('D', 2, u64)

static DEFINE_MUTEX(fpga_dma_lock);
static void *dma_vaddr;
static dma_addr_t dma_handle;
static struct miscdevice fpga_dma_dev;

static long fpga_dma_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
	u64 val;

	switch (cmd) {
	case FPGA_DMA_GET_PHYS:
		val = (u64)dma_handle;
		return copy_to_user((void __user *)arg, &val, sizeof(val)) ? -EFAULT : 0;
	case FPGA_DMA_GET_SIZE:
		val = (u64)FPGA_DMA_BYTES;
		return copy_to_user((void __user *)arg, &val, sizeof(val)) ? -EFAULT : 0;
	default:
		return -ENOTTY;
	}
}

static int fpga_dma_mmap(struct file *file, struct vm_area_struct *vma)
{
	size_t size = vma->vm_end - vma->vm_start;

	if (size > FPGA_DMA_BYTES)
		return -EINVAL;
	return dma_mmap_coherent(fpga_dma_dev.this_device, vma,
				 dma_vaddr, dma_handle, size);
}

static const struct file_operations fpga_dma_fops = {
	.owner          = THIS_MODULE,
	.unlocked_ioctl = fpga_dma_ioctl,
	.mmap           = fpga_dma_mmap,
};

static struct miscdevice fpga_dma_dev = {
	.minor = MISC_DYNAMIC_MINOR,
	.name  = "fpga_dma",
	.fops  = &fpga_dma_fops,
	.mode  = 0600,
};

static int __init fpga_dma_init(void)
{
	int ret;

	ret = misc_register(&fpga_dma_dev);
	if (ret)
		return ret;
	ret = dma_set_mask_and_coherent(fpga_dma_dev.this_device, DMA_BIT_MASK(32));
	if (ret) {
		pr_warn("fpga_dma: dma_set_mask_and_coherent returned %d\n", ret);
	}
	dma_vaddr = dma_alloc_coherent(fpga_dma_dev.this_device, FPGA_DMA_BYTES,
				       &dma_handle, GFP_KERNEL);
	if (!dma_vaddr) {
		misc_deregister(&fpga_dma_dev);
		return -ENOMEM;
	}
	pr_info("fpga_dma: allocated %u bytes at phys=0x%llx\n",
		FPGA_DMA_BYTES, (unsigned long long)dma_handle);
	return 0;
}

static void __exit fpga_dma_exit(void)
{
	if (dma_vaddr)
		dma_free_coherent(fpga_dma_dev.this_device, FPGA_DMA_BYTES,
				  dma_vaddr, dma_handle);
	misc_deregister(&fpga_dma_dev);
}

module_init(fpga_dma_init);
module_exit(fpga_dma_exit);

MODULE_LICENSE("GPL");
MODULE_AUTHOR("OpenXC7 Lab");
MODULE_DESCRIPTION("Minimal coherent DDR3 DMA buffer allocator for S_AXI_HP0");
