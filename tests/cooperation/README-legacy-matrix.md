# 普通 mutex 的四模式回归

2026-12-13 重新启动四台独立四核 x86 QEMU，替换为本轮从当前源码编译的 legacy ABI loader。镜像取自历史 phase1-final.TBtum6 的原生和 PI 两份内核，每个试验臂的内核、initrd、loader、串口 SHA256 及实际启动 argv 均在 evidence/log/cooperation-legacy-matrix 对应 JSON 中。全程单块，适用于功能对照。原始矩阵协议中的十六次随机交叉冷启动属于另一项工作。

从仓库根运行：

    python3 tests/cooperation/validate-legacy-matrix.py . evidence/log/cooperation-legacy-matrix

四臂分别为无 PI 无 LockCoop、仅 LockCoop、仅 PI、两者开启。各臂均对原判据 check_case/check_chain 执行 uncontended、inversion、multiple、cancel、fatal、chain_release、chain_cancel 及 chain_retry。启用的两臂必须真实挂载并正常注销，所有臂要求夹具完整结束、无互斥违规、结尾 disabled。四次冷启 32 个命名场景通过。具体类别转换和 PI 无重复加片的逐窗口证据另见正式 clean C 的读者试验及历史四模式带跟踪试验。
