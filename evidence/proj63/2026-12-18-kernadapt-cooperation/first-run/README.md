# 首轮中止记录

**首轮不用于修订版结论。** 保留完整的 8 份[预注册方案](registration/)、[实际映像](inputs/)、118 次资格验证和 40 次先导的[原始记录](qualification/)、[诊断事件](witness/)及所有已经启动的负载。首轮脚本与实验源代码可从 `917a710da1d135f7fcc67e3e5917a01e77f54acf` 取出。原先的单侧结论只用于比较版本和审查过程。

|批次|已启动|处理|
|---|---:|---|
|[双锁链](https://github.com/zjy-0828/proj63-KernAdapt-PI/tree/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/chain)、[安静交接](https://github.com/zjy-0828/proj63-KernAdapt-PI/tree/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/quiet)、[周期请求](https://github.com/zjy-0828/proj63-KernAdapt-PI/tree/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/periodic)|各 84|两轮预检及 12 区组完成。[独立复算](https://github.com/zjy-0828/proj63-KernAdapt-PI/tree/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/report)核对了 252 次启动的 1,548,288 对读钟、635,916 个请求和 3,794 项配对汇总。126 个计时系列中 42 个通过资格。|
|[高频热锁](https://github.com/zjy-0828/proj63-KernAdapt-PI/tree/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-18-kernadapt-cooperation/first-run/hot)|5|正序预检 K0 到 K4。第五次 `hot/screen/01-5-K4/serial.log` 报 `proof_err=1`，按约定中止。K5、逆序和正式区组均未开始。|
|两类读写锁的 EXT 和 FIFO 组|0|未启动。没有用未运行的配置替代失败结果。|

首轮 K4 中 `write=6688`、`nest_plan=nest_dsq=6524`、`missed=lost=0`。这些总数无法证明每次写入都具备合法依据。旧版多个检查位置共用 `proof_err`，不能仅凭这一行辨别第一次错误的具体来源。该次客体正常注销，宿主侧校验主动报错并停批。对原始证据的复算必须能重现这一步拒收。

[双锁链分析](../../../../docs/proj63/kernadapt-cooperation/first-chain.md) · [交接分析](../../../../docs/proj63/kernadapt-cooperation/first-quiet.md) · [诊断样本](../../../../docs/proj63/kernadapt-cooperation/first-qualification.md)。
