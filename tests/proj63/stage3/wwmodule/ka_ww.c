// SPDX-License-Identifier: GPL-2.0-only
/* KernAdapt stage 3. Public module ABI exercise, disposable guests only. */
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/ww_mutex.h>

static DEFINE_MUTEX(fixed);
static DEFINE_WW_CLASS(group);
static int round_id;

#define CHECK(x) do { if (unlikely(!(x))) \
	panic("KA_WW FAIL i=%d line=%d check=%s", round_id, __LINE__, #x); \
} while (0)

static void check_ww(void)
{
	struct ww_acquire_ctx ctx;
	struct ww_mutex obj;

	ww_mutex_init(&obj, &group);
	ww_acquire_init(&ctx, &group);
	CHECK(!ww_mutex_lock(&obj, &ctx));
	CHECK(ww_mutex_lock(&obj, &ctx) == -EALREADY);
	CHECK(ww_mutex_is_locked(&obj) && obj.ctx == &ctx && ctx.acquired == 1);
	ww_mutex_unlock(&obj);
	CHECK(ww_mutex_trylock(&obj, &ctx) == 1);
	ww_mutex_unlock(&obj);
	CHECK(!ww_mutex_lock_interruptible(&obj, &ctx));
	ww_acquire_done(&ctx);
	ww_mutex_unlock(&obj);
	CHECK(!ctx.acquired && !obj.ctx && !ww_mutex_is_locked(&obj));
	ww_acquire_fini(&ctx);
	ww_mutex_destroy(&obj);
}

static int __init ka_ww_init(void)
{
	struct mutex dynamic;

	pr_info("KA_WW START pi=%d d=%d h=%d mutex=%zu ww=%zu ctx=%zu\n",
		IS_ENABLED(CONFIG_PROJ63_MUTEX_PI), IS_ENABLED(CONFIG_DEBUG_LOCK_ALLOC),
		IS_ENABLED(CONFIG_DETECT_HUNG_TASK_BLOCKER), sizeof(dynamic),
		sizeof(struct ww_mutex), sizeof(struct ww_acquire_ctx));
	for (round_id = 0; round_id < 1000; round_id++) {
		mutex_lock(&fixed);
		CHECK(mutex_is_locked(&fixed));
		mutex_unlock(&fixed);
		mutex_init(&dynamic);
		mutex_lock(&dynamic);
		CHECK(mutex_is_locked(&dynamic));
		mutex_unlock(&dynamic);
		CHECK(mutex_trylock(&dynamic) == 1);
		mutex_unlock(&dynamic);
		CHECK(!mutex_lock_interruptible(&dynamic));
		mutex_unlock(&dynamic);
		CHECK(!mutex_lock_killable(&dynamic));
		mutex_unlock(&dynamic);
		mutex_lock_io(&dynamic);
		mutex_unlock(&dynamic);
		CHECK(!mutex_is_locked(&fixed) && !mutex_is_locked(&dynamic));
		mutex_destroy(&dynamic);
		check_ww();
	}
	pr_info("KA_WW END rounds=%d static dynamic try intr kill io ww tryww intrww already\n",
		round_id);
	return 0;
}

static void __exit ka_ww_exit(void)
{
	mutex_destroy(&fixed);
	pr_info("KA_WW UNLOAD\n");
}

module_init(ka_ww_init);
module_exit(ka_ww_exit);
MODULE_DESCRIPTION("KernAdapt per-configuration mutex and ww_mutex ABI test");
MODULE_LICENSE("GPL");
