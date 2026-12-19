# KernAdapt 文档

## proj63 · Linux 锁优先级传递

| 文档 | 阅读内容 |
| --- | --- |
| [评审速查](proj63/JUDGE_QUICKSTART.zh.md) | 查一条继承与撤销记录，再从源码或完整历史复算 |
| [设计文档](../proj63-Linux锁优先级传递.md) | 锁依赖、继承与恢复，调度协同和实验分析 |
| [锁与调度协同](proj63/kernadapt-cooperation/README.md) | 高优先级请求退出后的普通依赖、读者服务、动作消融与批次策略 |
| [专项验收清单](proj63/kernadapt-cooperation/acceptance.md) | 16 项交付、七个问题及各项研究结论的证据边界 |
| [实验对照表](proj63/kernadapt-cooperation/tables/README.md) | 按负载核对原值、动作、成对变化、代价和计时资格 |
| [协同复验入口](../tests/proj63/kernadapt-cooperation/README.md) | 仓库数据离线复算，或在隔离的 KVM 客体重建与实测 |
| [复现手册](环境配置与复现.md) | 离线复算、QEMU 启动与容器构建 |
| [验收标准](测试与验收说明.md) | 通过条件与负例判读 |
| [适用范围](已知问题与适用范围.md) | 接口限制、平台差异与已知问题 |

下方索引保留 KernAdapt 原作说明与原始应用试验。原作展示资料不属于本届赛题成果。

[项目首页](../README.md) · [English documentation](README.en.md)

## 开始使用

| 文档 | 可以解决的问题 |
| --- | --- |
| [构建与运行](构建与运行.md) | 体验离线控制流程、编译工具和加载实际调度器 |
| [环境与兼容性](compatibility.md) | Python、Linux 内核、CPU 架构和权限要求 |
| [集成与测量](integration.md) | 按自己的负载确定目标、安排对照并记录结果 |
| [常见问题](faq.md) | 演示输出、内核源码、平台支持与数据差异 |

## 理解实现

- [系统架构（English）](architecture.md)：控制面、内核机制、状态与恢复。
- [代码与脚本索引](代码与脚本索引.md)：从机制找到源码、配置和实验入口。
- [控制面](../src/agent/) · [LockCoop](../src/lockcoop/) · [FlowCausal](../src/flowcausal/)。
- [依赖与许可](第三方依赖与工具说明.md)：外部工具、许可范围及文件级标识。

## 研究与复现

- [结果、数据与统计方法（English）](benchmarks.md)：首页数字的来源与计算口径。
- [实验结果来源](实验结果来源.md)：各专题报告和数据目录。
- [OpenHarmony / RK3568 性能数据](../tests/lockcoop/openharmony-rk3568/)：240 条数据库记录、全部基线、环境说明与统计图。
- [DAYU200 适配与运行手册](openharmony-dayu200.md)：OpenHarmony 6.0.0.1、Linux 6.17、板级支持、ABI 与锁事件采集。
- [测试与实验说明](../tests/README.md)：检查入口、逐轮结果和实验协议。
- [原作与增量说明](原作与本届增量说明.md)列出专题资料的版本及查找方法。
- [作品说明书](项目文档.md)：90 页 PDF 的章节导航。

## 演示与协作

[离线演示](../demo/README.md) · [本届复现说明](环境配置与复现.md) · [项目署名及来源](../NOTICE.md)

## 项目材料

| 材料 | 入口 |
| --- | --- |
| 原作演示资料 | [历史版本和材料位置](原作与本届增量说明.md) |
| 作品说明书 | [90 页 PDF](作品说明书.pdf) · [章节导航](项目文档.md) |
| 开发设计文档 | [14 页 PDF](开发设计文档.pdf) · [内容导航](开发设计文档.md) |

[OpenHarmony 接入设计](openharmony.md) · [部署信息记录表](部署信息记录表.md) · [中文实验结果说明](实验结果说明.md)
