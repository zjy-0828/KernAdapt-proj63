# 答辩材料与实测证据

[下载 9 页可编辑答辩 PPT](KernAdapt-proj63.pptx) · [核对文件摘要](SHA256SUMS) · [六项 P99 对照图](../acceptance/showcase.png) · [完整报告](../README.md)

使用 16∶9 版式，含原生表格、内嵌工作簿的图表和带来源的逐页备注。使用微软雅黑。已检查文件结构、图表、备注和渲染预览，未在 Microsoft PowerPoint 桌面端实机检查。

| 页码 | 讲解要点 | 核验入口 |
|---|---|---|
| 1–2 | 高优先级线程实际等了多久，为什么要在同一区组内比较 | [版本冻结](../acceptance/freeze.md) · [环境与公式](../reproduce.md) |
| 3 | 六项原生对照均通过门槛，前五项 F，最后一项 L | [原始精度 CSV](../acceptance/showcase.csv) · [区组降幅](../acceptance/six/six-paired.csv) |
| 4 | 优先级翻转和多等待者的等待来源不同，P 和 F 的差异较小 | [长负载](../stress/README.md) · [角色代价](../stress/role-pairs.csv) |
| 5 | 双锁链和受干扰的读写信号量。链式 P 端未通过读钟门槛 | [链式干扰](../extra/README.md) · [预检与正式门槛](../acceptance/six/six-timing.csv) |
| 6 | 混合场景服务已启用，派发为 0。高优先级写者先获取的次数和其他角色的代价 | [后端分解](../backend/README.md) · [14 次启动的派发次数](../acceptance/six/six-jobs.csv) · [交接次序](../backend/role-levels.csv) |
| 7 | 一次请求如何进入单靴 P99 | [01-F 原始记录](../../../../results/dec16/stress12/01-F/) · [终端截图](../acceptance/six-sample.png) |
| 8 | 撤销后保留剩余捐赠，受压写者在两窗内都取得进展 | [诊断回归](../checks/README.md) |
| 9 | 默认版退化与显式线程态使用边界 | [双读者对照](../readerorder/README.md) · [供电变化](../stress/power-through.json) |

## 本地现场复核

在保留原始数据的工作区依次执行，第一条重算六项展示成绩，第二条打开第 7 页的单次请求。两条命令都不会启动新客体。

```bash
cd /home/zhoujingyi/kernadapt-dot-ab926dd-isolated
bash tests/proj63/latency16/accept.sh six
python3 -B tests/proj63/latency16/sample.py results/dec16/stress12/01-F 1 4800000
```

[真实终端输出](../acceptance/six-terminal.png) · [六项独立复核](../acceptance/six/six-review.txt) · [脚本](../../../../tests/proj63/latency16/review/six.py)
