# 路线复审的本地证据

本目录保存用于架构判断的四组冷启动、从归档镜像解压后的独立复验，以及单独的传感器/动作对照。本批只说明当时的实现与观测条件。三类锁的最终覆盖范围见[测试与验收说明](../../../docs/测试与验收说明.md)。

| 目录或文件 | 内容 |
|---|---|
| [official](official/) | 成功从 2026 西北赛区目录取回的 proj63 原始 JSON、请求体和端点。initial-mirror-request 为早期镜站尝试，实际成功地址在 request.json |
| [tools](tools/) | 正式批方案、客体 PID1、普通 mutex 夹具、原版 pthread convoy、驱动与离线分析器 |
| [build](build/) | 源码和工具指纹、两个配置的差异、原 ELF 的三处 6.18 helper 兼容差异、先导构建失败及续建记录。identity.json 中 cpio 属于先导版本，正式四组及动作消融分别用下列两个 manifest 的 initrd_sha |
| [guest-images.tar.gz](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-06-route-review/guest-images.tar.gz) | 两种内核的 bzImage 与完整 .config、两个正式 initramfs；可在本机使用原 QEMU 环境复跑 |
| [factorial](factorial/manifest.json) / [analysis](analysis/by-arm.csv) | 首批 16 次启动、128 轮 H/M/L、16 次原版 convoy。每次启动的 JSON 与原串口并存；paired.csv 是先按区组配对后取中位数 |
| [recheck](recheck/factorial/manifest.json) / [第二批指标](recheck/analysis/by-arm.csv) | 从本目录的镜像包解压后重新冷启动 16 次、128 轮、16 次 convoy。原始输出在同级 factorial 目录 |
| [sensor-pairs](sensor-pairs/manifest.json) / [sensor-analysis](sensor-analysis/comparison.csv) | PI 内核不变，原 LockCoop 在执行动作和 --sensor-only 之间切换，8 次启动、64 轮、8 次 convoy |
| [observer](observer/README.md) | 同一 PI 镜像、独立 BPF 旁路、真实 mutex 的 8 条 donor/owner 边、脚本和串口。它与正式性能试验分批进行 |
| [pilots](pilots/) | 原 kernel/futex 各探针组合的成功和失败、夹具控制 CPU 更正前的试跑以及冻结前的四臂预跑，均不计入正式结果 |

本机 WSL 使用 x86_64 Linux 6.18 客体、QEMU TCG、四个 vCPU，宿主核掩码固定为 12,14,16,18。完整内核构建使用已有 Linux 6.18 源归档及本项目补丁；原始源包校验和记录在 build/identity.json。宿主路径与先导版本在原始构建日志中原样保留。只读重算可从仓库根目录运行，无需虚拟机。

```bash
bash evidence/proj63/2026-12-06-route-review/recheck.sh offline
```

复跑脚本另有 `smoke`、`factorial`、`sensor` 模式，分别用归档镜像启动一个完整双开客体、重做四组、重做动作消融。默认使用本机 `$HOME/proj63-vm-stage1` 的 QEMU 实验环境；实验输出始终进入新临时目录。CPU 掩码、时钟、启动参数和测试输入均会记录在运行清单。原始臂定义中的 plain/coop 使用打有共同实验补丁、关闭三个 PI 选项的原生锁路径，pi/both 使用相同源树打开对应选项。严格 PI 的核内夹具和随后运行的普通 pthread 负载分别取数，两个负载属于一次启动；系统级动作计数不能分摊到某一把锁。公开基线源码、原论文和历史成绩以主仓库已有出处为准。
