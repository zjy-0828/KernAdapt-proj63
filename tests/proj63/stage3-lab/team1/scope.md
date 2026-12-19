# #07 与 #12 的 UDF 核查范围

启动于 2026-12-20 05:08:28 +08:00，WSL Ubuntu-22.04，Codex 辅助核查。依据任务看板-续推(1).html 两项原文及 repo/docs/proj63/stage3 的 callsites.md 和 udf.md。未代替人工签认。本目录是本地试验附件，未推送。

## 可复核的静态结果

- audit.json 对照原 F，callsites.tsv 的 199 条文件、行号和规范化内容一致。历史 57,555 个 C/H 文件、3,919 匹配、13 项自测仍属既有记录。本轮没有重跑整树扫描，也未穷尽 766 个未知上下文。
- 介质 results/stage3.udf 为 UDF 1.5，SHA-256 为 537e737b1f5c1876d3c385a5044228834c48f0debbb6674515e752ce8641573c。按 UDF 文件标识描述符检查 256 个文件和 256 个目录，名称与目录位符合约定，512 个 ICB 逻辑块号各异。实际可挂载性与权限元组留给客体验证。
- 构建为主控 u01 四组，提交 3bb97c39578cfba1c37c04f6898d26776f151a53。images.json 记录内嵌配置与构建配置逐字节核对、构建清单和 System.map 入口核对后的摘要。udfbuild01.log 有 make 时间偏差告警，kernel/.bounds.s.cmd 超前 0.0077 秒。不能据此宣称构建全程零警告。
- UDF 的结构字段、初始化、读获取与释放、写获取与释放共六处同步适配。读取发生在可等待的 inode 装入路径，重配置处于 s_umount 写保护内。保留原生 IRQ/BH、原子和混用调用对象。显式接口没有 try 或 killable，真实实例无需这两项。独立接口的 try 成败和取消仍未验收。#12 / T3 只可部分达成。

## 主控执行

在 ~/ka-stage3-1220 中，沿用调度的 host-heavy.lock 文件描述符 9。未继承该描述符时入口会尝试非阻塞独占锁。每个批次使用新目录，失败保留原件并停止。

```bash
python3 -B team1/run.py inspect --check-only
python3 -B team1/run.py smoke01 --boots 1
python3 -B team1/run.py full01
```

默认 reader、spin、native、writer 交替，各 20 个唯一冷启动。可选 --prefix u02 指向修订后的镜像组，--arms reader spin 选择关开对照。udfguest.py 在现有 guest.py 基础上增加只读 raw Virtio 盘、query-block 只读检查及完整结束行判定。prepare.py 记录生成过程。入口静态链接既有 PID 1，用 gen_init_cpio 装入 /dev/console。每次启动强制 KVM、4 vCPU、绑核及 QMP 退出，逐靴、整组调用仓内检查器。以 batch.json、各靴 result.json、qmp.jsonl、serial.log 和复核输出为准。编写本记录时仅执行静态检查，未代主控运行构建或客体。

模式 1 为真实读等写，模式 2 为真实写等双读，模式 3 为同对象写等写夹具，模式 4 为两次实际重挂载在外层 s_umount 串行。后两者不能合并算作两名实际重挂载任务争抢凭据锁。权限、优先级、恢复、错误及每组启动数独立记录。探针仅供隔离诊断。