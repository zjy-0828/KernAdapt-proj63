# 技术报告与研究资料 / Research materials

[项目首页](../../README.md) · [English overview](../README.en.md) · [Results and reproduction](../benchmarks.md)

本目录收录团队原作的技术报告及补充材料。本届 KernAdapt-PI 的软件引用见 [docs/CITATION.cff](../CITATION.cff)，并记录实际使用的提交版本。

These technical reports describe the mechanisms and experiments included in this repository. Use the software citation for code reuse, and identify the report, experiment configuration, and commit when discussing specific results. The reports are primarily in Chinese.

| 主题 / Topic | 报告 / Report | 代码 / Code | 数据 / Data |
| --- | --- | --- | --- |
| LockCoop：锁持有者推进与同锁放置 | [报告](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/papers/E1-LockCoop.pdf) · [补充附录](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/papers/E1-LockCoop-%E8%A1%A5%E5%85%85%E9%99%84%E5%BD%95.pdf) | [src/lockcoop](../../src/lockcoop/) | [论文数据](../../tests/lockcoop/paper-data/) · [实验记录](../../tests/lockcoop/records/) |
| KernAdapt：配置选择、执行与恢复 | [报告](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/papers/E2-KernAdapt.pdf) | [src/agent](../../src/agent/) | [配置预测与独立决策汇总](../../tests/kernadapt/current_e1_public.v4.json) |
| FlowCausal：工具返回依赖与会话调度 | [报告](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/papers/E3-FlowCausal.pdf) | [src/flowcausal](../../src/flowcausal/) | [配置与逐轮汇总](../../tests/flowcausal/dependency-turn-20261003/) |

[完整项目报告与章节导航](../upstream/项目文档.md)连接项目背景、总体方法和各机制分析；[原作演示归档](../archive/upstream/README.md)收录 57 页演示文稿及讲稿的固定版本链接。

## 本届软件引用 / Cite KernAdapt-PI

```bibtex
@software{kernadapt_pi,
  author = {{KernAdapt-PI 团队}},
  title = {KernAdapt-PI},
  url = {https://github.com/zjy-0828/proj63-KernAdapt-PI}
}
```

## 原作引用 / Cite the original KernAdapt

下列条目保留[原作引用文件](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/c69ae749f5a18ce993204f8be65c1d57e7a2da86/CITATION.cff)的署名及项目地址。版本关系见[原作与本届增量](../原作与本届增量说明.md)。

```bibtex
@software{kernadapt,
  author = {{OSKernel}},
  title = {KernAdapt: Adaptive Linux Resource Control for Mixed Workloads},
  url = {https://github.com/Lss-lmj/kernadapt-industry-2026}
}
```

在实验记录中补充所用提交标识和访问日期；讨论具体机制或实验结果时，同时注明相应技术报告。

Record the commit and access date used in your experiment, and identify the relevant technical report when discussing a mechanism or result.
