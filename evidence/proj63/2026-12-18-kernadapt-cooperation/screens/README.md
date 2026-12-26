# 实验截图与原始输出

[项目首页](../../../../README.md)　[实验报告](../../../../docs/proj63/kernadapt-cooperation/README.md)　[原始记录索引](../README.md)　[六项原生锁 P99](https://github.com/zjy-0828/proj63-KernAdapt-PI/blob/4050469ad89c1dd1e6d22476fc345b208320c883/evidence/proj63/2026-12-16-latency/acceptance/six-git.png)

本页选用五张真实终端截图。第一张取诊断客体的一次双锁链。后四张从各自测量记录的统计表读取，包含未获益的配置。每张图都附同内容纯文本。复算以串口、内存导出的逐请求记录和控制面原始决策为准。

|核查内容|截图与文字|对应原表|
|---|---|---|
|H 取消后 L 与 X 恢复普通调度、L 加片和 X 实际获锁的顺序|[诊断截图](trace.png) · [文本](trace.txt)|[事件时间线](../witness/timeline.csv)|
|剩余依赖中谁先运行，无后台时是否回到同核|[互斥锁截图](mutex.png) · [文本](mutex.txt)|[双锁链次序](../analyses/chain-order.csv) · [首跑与获锁](../analyses/quiet-order.csv)|
|H 正常获锁时，普通请求完成率、后台进展、迁移及同核率|[连续请求截图](stream.png) · [文本](stream.txt)|[各次启动](../report/boots.csv) · [成对差异](../report/pairs.csv)|
|两种读写锁在普通与 FIFO40 后台下的写者等待、附加时间片及实际派工|[双读者截图](readers.png) · [文本](readers.txt)|[各配置原值](../report/arms.csv) · [读者完成顺序](../analyses/reader-order.csv)|
|三种策略的选择、保留和回退，以及加载失败后的确认|[控制面截图](control.png) · [文本](control.txt)|[各次决策](../control-report/decisions.csv) · [独立恢复证据](../analyses/control-recovery.json)|

## 怎样核对

在仓库根目录运行下列命令即可读取与截图相同的数字。只查看文本需要 Python 3.10 以上标准库。`make verify-coop` 会从完整 Git 检出重新解码记录并逐份比对文字。截图是留样，字体与显示环境会影响像素，不要求重新截图的图像摘要相同。

~~~bash
T=tests/proj63/kernadapt-cooperation
E=evidence/proj63/2026-12-18-kernadapt-cooperation
for v in trace mutex stream readers control
do
    python3 -B "$T/show.py" "$v" | diff -u "$E/screens/$v.txt" - || exit 1
done
~~~

## 重新截图

若要在本机另存一份，需要 Xvfb、xauth、XTerm、DejaVu Sans Mono 字体与 ImageMagick 的 `import` 命令。用 Xvfb 启动独立显示并运行 XTerm。[采集脚本](../../../../tests/proj63/latency16/terminal.sh)根据终端实际字符位置和窗口像素范围截取输出。另存到新目录可避免修改已收录的文件。

~~~bash
T=tests/proj63/kernadapt-cooperation
out=$(mktemp -d)
for v in trace mutex stream readers control
do
    TERM_COLS=94 bash tests/proj63/latency16/terminal.sh "$out/$v.png" \
        python3 -B "$T/show.py" "$v" || exit 1
done
printf '%s\n' "$out"
~~~
