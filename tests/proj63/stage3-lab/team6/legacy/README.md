# #19 原夹具的 KVM 功能回归

独立离线复核由 Codex 辅助完成。本目录晚于上级报告单独建立，不改上级封存文件或其清单。此次只读源码及 `legacy01/boots/pair-01-off`。没有启动内核、客体、构建或负载。

## 复验

在 Zhou 的 WSL2 原试验目录执行。检查器仅用 Python 标准库，所有 JSON 都输出到标准输出。首靴核验不读其余目录。

```bash
cd ~/ka-stage3-1220
set -eo pipefail
python3 -IB team6/legacy/check.py legacy01 --first | cmp - team6/legacy/first.json
python3 -IB team6/legacy/selftest.py
```

待 72 靴完全归档后，运行 `python3 -IB team6/legacy/check.py legacy01`。若已有主控 legacy.py 输出的 JSON 数组，可加 `--primary 文件路径` 对照每次的启动名称、镜像、initrd、串口和场景分母。不要把新回执覆盖到首靴文件。任意缺件、重复或规则不符将非零退出。

[首靴记录](first.json) 对应 2 vCPU、off 镜像 `7b56768f…`，7 个 mutex 与 6 个 rwsem 场景，单调时钟区间 1,043,016,846 ns。它只是一靴，不能算成一对。17 个内存负例均被预设规则拒绝，包括同时改两份镜像标识、错误持锁者、错误捐赠者、撤销顺序交换与时钟区间重叠。没有写入假串口。独立 [语法自测](selftest.py) 使用内存数据，V5 样本调用原仓的 tests/rwlock/test_synthetic.py，旧 typed 单独构造。它们不增加任何实测分母。

| 启动类 | 完整计划 | 每靴要点 |
|---|---|---|
| pair | 20 对共 40 靴，2 vCPU | 同一靴先跑普通 mutex 5 场景和两条同类链，再跑 rwsem 6 场景。总计 280 与 240，冷启动只计 40 |
| old | off/on 各 10 靴，4 vCPU | 每次 3 项争用、2 条抢占脉冲、6 项原生契约，总计 60 项争用和 120 项原生契约 |
| v5 | A/B/C 各 2 靴，6 vCPU | 首轮 A、B、C，第二轮反序。C 映射目录 on。每次含两读者和三读者，单独查实际门锁、槽、接收顺序、末名匿名读者与原生控制 |
| compat | off/on 各 3 靴，4 vCPU | 每靴 768、384、384，检查开关和 PROVE_LOCKING |

### 证据身份

[检查器](check.py) 不导入启动脚本或原判分器。完整模式检查 72 个指定目录、客体断言、PI 角色、撤销顺序、QMP 暂停与退出、KVM、主线程和 vCPU 前后绑核、调度计数、唯一串口、启动参数以及复验结果。各镜像和用到的 initrd 各读取一次，与本臂 files.sha256 或 ramdisks.sha256 交叉核对，再按每靴记录绑定。首靴身份、单调时间记录、串口和 off 镜像另有独立固定摘要。其余三镜像以留存构建表、实物与配置的一致性为依据，不能替代外部签名。

按 `guest.py` 的 CLOCK_MONOTONIC 记录和宿主 boot ID 判断先后，要求前次 end 严格小于后次 start。宿主区间包含进程准备和退出，不能当作锁时延。结果中的墙钟跨度和 QMP 墙钟单列，非正值提示异常。全部结果须来自同一 WSL 宿主启动。v5 和 old 通过各自的 sysfs 触发器执行，pair 和 compat 在运行 init 前执行。完整模式另查 8 项只在其他启动中出现的负例。

### 协议对照

审查对象为 `repo/tests/proj63/stage3/legacy.py` 初读 SHA-256 `fd9b3c70ac9e508319bf7a8ea5146a1ed9056c609a77d933054ea0380ceb38b2`，构建入口为同目录 legacy-build.sh、stage.sh 和 guest.py。以下路径从 `repo/tests` 起算。

- 旧 typed 的 `proj63.rwlock=1` 先启用入口，写 `proj63_rwlock_fixture/parameters/run` 后执行。原 proj63/rwlock-vm/fixture.c 第 265–298、352–373 行要求 4 个在线 CPU、控制者 CPU 0，前两场景 PULSE 的 active 为 PI 位且 owner_on_cpu 相反。原 measurement.py 第 31–54、104–169 行额外限定 NR_CPUS=4、两臂均开启 RWSEM_PI、只切 RWLOCK_PI、相同 initrd、TCG 及客体主动关机。当前五位全关与全开共用候选内核，保留原事件及契约判定，无法把差异单独归给一项开关。
- V5 的 `proj63_typed_reader_fixture` 源码与 rwlock/provenance/fixture-v4-hardctx.c 摘要相同，均为 `6396391e…`。A/B/C 对应五位 11100、11110、11111，pi/slot_pi 为 00、10、11。sysfs 写入要求 CPU 0 单核允许集和 CPU 0–5 在线，夹具自身检查。原 rwlock/outer.py 和 p63-trigger 还核对 p63run.id/arm、printk.devkmsg、panic_on_oops、SCX 状态及 enable_seq、前后 debug_locks 和干净关机。当前只保留触发边界、CPU 设置与内核见证，退出由 QMP 管理。hard 控制是 raw_spinlock，soft 控制是原生 rwlock，均未赋予睡眠型接口 IRQ 语义。
- compat 由 stage.sh 第 90–103 行的 ka_compat=1 包装执行原函数。原 proj63/compat-fair-vm/compat.c 第 101–105 行的 gpi 读 PROJ63_READER_GROUP_PI，区别于 RWSEM_READER_PI 和 RWLOCK_READER_PI。本轮两臂 gpi 都为 0，prove 都为 1，匹配 judge.py 的 native 和 control 签名。未测原 debug、lean、RT 或 fairness。原壳还要求 NR_CPUS=4、P63_GUEST 和客体关机。
- 初读 legacy.py 以 result 的墙钟判断不重叠，已向主控提示。另有依赖字符串包含关系的触发与兼容行，本工具检查整行、顺序和参数。现有启动用于联合候选下原夹具的功能回归，不能据此宣称完整复现历史外层环境、单宏因果或原性能结果。
