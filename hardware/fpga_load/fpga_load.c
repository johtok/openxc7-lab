// SPDX-License-Identifier: GPL-2.0
/*
 * Minimal live full-PL bitstream loader wrapping Linux's built-in
 * Zynq FPGA Manager API (f8007000.devcfg). Intended for stock 5.1.5
 * kernels that lack CONFIG_OF_OVERLAY / CONFIG_OF_FPGA_REGION.
 *
 * Protocol:
 *   1. open("/dev/fpga_load", O_WRONLY)
 *   2. write() full raw bitstream (up to 4 MiB)
 *   3. ioctl(fd, FPGA_LOAD_COMMIT) -> calls fpga_mgr_load(), returns errno on failure
 *   4. close(fd)
 */

#include <linux/errno.h>
#include <linux/fpga/fpga-mgr.h>
#include <linux/fs.h>
#include <linux/ioctl.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/slab.h>
#include <linux/uaccess.h>
#include <linux/vmalloc.h>

#define FPGA_LOAD_MAX_BYTES (4U * 1024U * 1024U)
#define FPGA_LOAD_MIN_BYTES (1024U * 1024U)
#define FPGA_LOAD_COMMIT    _IO('F', 1)

struct fpga_load_ctx {
	u8 *buf;
	size_t len;
};

static DEFINE_MUTEX(fpga_load_lock);

static int fpga_load_has_sync_word(const u8 *buf, size_t len)
{
	size_t limit = len < 256 ? len : 256;
	size_t i;

	for (i = 0; i + 4 <= limit; i++) {
		/* Match either big-endian (0xAA995566) or word-swapped (0x665599AA) */
		if (buf[i] == 0xaa && buf[i + 1] == 0x99 &&
		    buf[i + 2] == 0x55 && buf[i + 3] == 0x66)
			return 1;
		if (buf[i] == 0x66 && buf[i + 1] == 0x55 &&
		    buf[i + 2] == 0x99 && buf[i + 3] == 0xaa)
			return 1;
	}
	return 0;
}

static int fpga_load_open(struct inode *inode, struct file *file)
{
	struct fpga_load_ctx *ctx;

	if (!mutex_trylock(&fpga_load_lock))
		return -EBUSY;

	ctx = kzalloc(sizeof(*ctx), GFP_KERNEL);
	if (!ctx) {
		mutex_unlock(&fpga_load_lock);
		return -ENOMEM;
	}
	ctx->buf = vmalloc(FPGA_LOAD_MAX_BYTES);
	if (!ctx->buf) {
		kfree(ctx);
		mutex_unlock(&fpga_load_lock);
		return -ENOMEM;
	}
	ctx->len = 0;
	file->private_data = ctx;
	return 0;
}

static ssize_t fpga_load_write(struct file *file, const char __user *ubuf,
			       size_t count, loff_t *ppos)
{
	struct fpga_load_ctx *ctx = file->private_data;

	if (count > FPGA_LOAD_MAX_BYTES || ctx->len + count > FPGA_LOAD_MAX_BYTES)
		return -EFBIG;
	if (copy_from_user(ctx->buf + ctx->len, ubuf, count))
		return -EFAULT;
	ctx->len += count;
	*ppos += count;
	return count;
}

static long fpga_load_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
	struct fpga_load_ctx *ctx = file->private_data;
	struct device_node *np;
	struct fpga_manager *mgr;
	struct fpga_image_info *info;
	int ret;

	if (cmd != FPGA_LOAD_COMMIT)
		return -ENOTTY;
	if (ctx->len < FPGA_LOAD_MIN_BYTES) {
		pr_err("fpga_load: image too small (%zu bytes)\n", ctx->len);
		return -EINVAL;
	}
	if (!fpga_load_has_sync_word(ctx->buf, ctx->len)) {
		pr_err("fpga_load: missing Xilinx sync word\n");
		return -EINVAL;
	}

	np = of_find_node_by_path("/amba/devcfg@f8007000");
	if (!np)
		np = of_find_node_by_path("/axi/devcfg@f8007000");
	if (!np)
		np = of_find_compatible_node(NULL, NULL, "xlnx,zynq-devcfg-1.0");
	if (!np)
		return -ENODEV;

	mgr = of_fpga_mgr_get(np);
	of_node_put(np);
	if (IS_ERR(mgr))
		return PTR_ERR(mgr);

	info = fpga_image_info_alloc(&mgr->dev);
	if (!info) {
		fpga_mgr_put(mgr);
		return -ENOMEM;
	}
	info->flags = 0; /* full PL reconfiguration */
	info->buf = (char *)ctx->buf;
	info->count = ctx->len;

	ret = fpga_mgr_load(mgr, info);
	pr_info("fpga_load: loaded %zu bytes rc=%d\n", ctx->len, ret);

	fpga_image_info_free(info);
	fpga_mgr_put(mgr);
	return ret;
}

static int fpga_load_release(struct inode *inode, struct file *file)
{
	struct fpga_load_ctx *ctx = file->private_data;

	if (ctx) {
		vfree(ctx->buf);
		kfree(ctx);
	}
	mutex_unlock(&fpga_load_lock);
	return 0;
}

static const struct file_operations fpga_load_fops = {
	.owner          = THIS_MODULE,
	.open           = fpga_load_open,
	.write          = fpga_load_write,
	.unlocked_ioctl = fpga_load_ioctl,
	.release        = fpga_load_release,
};

static struct miscdevice fpga_load_dev = {
	.minor = MISC_DYNAMIC_MINOR,
	.name  = "fpga_load",
	.fops  = &fpga_load_fops,
	.mode  = 0600,
};

static int __init fpga_load_init(void)
{
	return misc_register(&fpga_load_dev);
}

static void __exit fpga_load_exit(void)
{
	misc_deregister(&fpga_load_dev);
}

module_init(fpga_load_init);
module_exit(fpga_load_exit);

MODULE_LICENSE("GPL");
MODULE_AUTHOR("OpenXC7 Lab");
MODULE_DESCRIPTION("Minimal live full-PL loader using Zynq FPGA Manager API");
