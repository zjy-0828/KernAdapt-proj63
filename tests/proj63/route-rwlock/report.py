"""Turn boot-level estimates and raw adapter tallies into a compact report."""
import csv,statistics as st,sys
from pathlib import Path
p=Path(sys.argv[1])
def rows(name):return list(csv.DictReader((p/name).open()))
A={(r['case'],r['scope'],r['metric'],r['arm']):float(r['median']) for r in rows('by-arm.csv')}
C={(r['case'],r['scope'],r['metric'],r['from_arm'],r['to_arm']):r for r in rows('contrasts.csv')}
arms=['native','off','on']
def val(c,s,k,a,unit):return A[c,s,k,a]/unit
def metric(c,s,k,txt,unit=1):
    r=C[c,s,k,'native','on'];delta=r['paired_pct_median'];n=int(r['ratio_n'])
    ds=f"{float(delta):+.2f}%（{n} 对）" if delta else '基线为零或无有效分母'
    print('| '+txt+' | '+' | '.join(f'{val(c,s,k,a,unit):,.3f}' for a in arms)+f" | {ds} |")
def table():print('| 指标 | 直接原生 | 显式宏关 | 显式宏开 | 宏开相对直接原生的区组内变化中位 |\n| --- | ---: | ---: | ---: | ---: |')
print('# 显式线程态读写锁的时延与公平性\n')
print('## 试验和统计单位\n')
print('在 WSL 的 QEMU x86-64 TCG 中，三臂各冷启动六次。一个区组依次运行三个后端，六组覆盖全部可能顺序。六个 vCPU 的进程限制于 WSL CPU 12、14、16、18、20、22。每靴复核 HPET、RT 配额关闭、LockCoop 持续在线、无中途故障、随后主动卸载。阶段四适配器使用统计模式。每臂中位数与区组内百分比变化分别计算，所以后者通常不等于前两列中位数相除。输入配置、工作量、全部串口与逐窗口数据可供离线重算。\n')
flags=[r for r in rows('adapter_counts.csv') if int(r['failed']) or int(r['lost'])]
if [(r['boot'],r['failed'],r['lost']) for r in flags]==[('06-1-on','1','0')]:
    print('**验收分开记录。** 18 次冷启动全部完成且 LockCoop 均持续在线。17 次满足适配器的零失败条件。第六区组的显式宏开靴 06-1-on 有一次 BPF map 更新失败，逐事件 ring 关闭，lost 为零。原始靴、严格拒绝日志与该区组的所有计时全部保留。宏开慢路径有四处更新可合并到此计数，包括入口登记、写者持有记录、阻塞等待或优先级历史。镜像未报失败站点或 errno。该靴的 124 次提升、123 次恢复和一次替换不能确定失败原因。另保留同时去掉该区组三臂的前五个完整区组敏感性结果。\n')
elif flags:print('存在适配器遥测告警。逐靴启动及 failed/lost 为 '+str([(r['boot'],r['failed'],r['lost']) for r in flags])+'。请同时检查零告警配对分析。')
else:print('所有启动都满足适配器 lost=failed=0 的严格验收。')

print('## 定额工作\n')
table()
for k in ('read','write'):metric('solo',k,'operations_per_second',k+' 无竞争锁对/秒')
for k in ('p50','p95','p99','max'):metric('latency','writer',k+'_wait_ns','两读者持锁时 H 写等待 '+k+'（µs）',1000)
for k in ('live_2','mid_before_r0_pre','mid_during_r0_unlock_call','mid_after_r0_unlock_return','r0_preunlock_boost','r1_preunlock_boost'):
    metric('latency','writer',k,dict(live_2='写前快照仍有两个活跃读者的轮数',mid_before_r0_pre='M 在 R0 解锁前采时以前开始',mid_during_r0_unlock_call='M 在 R0 解锁前采时至返回之间开始',mid_after_r0_unlock_return='M 在 R0 解锁返回采时后开始',r0_preunlock_boost='R0 解锁前实际优先级提高轮数',r1_preunlock_boost='R1 解锁前实际优先级提高轮数')[k])
print('\n单线程各测 32,768 对读、写操作。每靴固定样本包含 1,024 次写者从请求到返回的时间。两名读者在共同起点前均已获准，R0 与 FIFO 45 的 M 共用一个 CPU。H 为 FIFO 80。两种后端对活动读者均没有单独 PI 记录。原生读者持自旋锁时禁止正常抢占，可睡眠后端的读者可能更早被 M 抢占。三个 M 起点位置是从原始调度角色的时间戳所作的观察，无法单独识别每次内核阻塞或实际睡眠。\n')
print('## 公共时间窗\n')
for c in ('equal','mixed','equal_paced','mixed_paced'):
    print('### '+c+'\n');table()
    for k,label,u in [('operations_per_second','三个写者完成总量/秒',1),('jain_writer_admissions','三个写者获准次数的 Jain 指数',1),('zero_service_writers','窗内零次获准的写者数',1),('max_writer_gap_ns','任一写者最长窗内无完成间隔（ms）',1e6),('writers_waiting_at_cut','截止时仍待准入的写者数',1)]:
        metric(c,'all_writers',k,label,u)
    for j in (0,1):
        for k,label in [('requests','读请求数'),('acquisitions_by_cut','窗内读准入数'),('waiting_at_cut','截止未获准读者数')]:metric(c,f'R{j}',k,f'R{j} '+label)
    print()
print('各公平窗为 250 ms。读者的准备持锁在起点前完成，窗内准入单独计算。预先创建好每窗全部线程，然后在相同起点比较三臂。三个写者的后续工作采取闭环，试验控制的是窗口、角色和每次临界区计算，未固定各臂最终得到的服务总量。paced 窗口每个写者解锁后至少间隔 200 µs。截止前提出、排空时才获准或返回的申请保留，不计入窗内成功。不同优先级服务差异和本机一个短窗下的零进展均不能直接证明一般性饥饿。\n')
print('## 适配器观察与推论限制\n')
print('| 三臂 | 实测公共等待 | 原生自旋慢路 | 提升 | 恢复 | 替换 | 切片动作 | 丢失 | 失败 |\n| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |')
for a in arms:
    z=[r for r in rows('adapter_counts.csv') if r['arm']==a]
    print('| '+a+' | '+' | '.join(str(sum(int(r[k]) for r in z)) for k in ('waits','spin','donated','restored','replaced','slices','lost','failed'))+' |')
print('\n统计覆盖相应冷启动的整段测量，不能直接定位某一条时延样本。原生直接调用没有进入显式 API 观察入口。显式宏关与直接原生共用同一内核，差异可含显式包装、公共符号及其挂探成本。宏开还改变实际等待、持锁抢占与执行路径。独立功能试验另验写持有者 PI、可执行的动作和原生 IRQ/BH 兼容性。此处没有在中断上下文使用可睡眠锁。全部数值仅限此 QEMU TCG 环境，未在目标硬件、生产工作负载或任意优先级分布上证明性能和公平性。')
if len(sys.argv)>2:
    ab=Path(sys.argv[2])
    boots=list(csv.DictReader((ab/'solo.csv').open()))
    changes=list(csv.DictReader((ab/'paired.csv').open()))
    print('\n## 挂探与后端的独立定额消融\n')
    print('同两套镜像、同一 LockCoop 与同一测量机器的两组反向次序。每组包含完整的三条 API 与两种 typed 观察开关。以下每个数来自一次冷启动，计时只取同样的 16 批 × 2,048 对操作。本节不复用六组正式批次中的样本。\n')
    print('| API | typed 探针 | 读锁对/秒，第1、2组 | 写锁对/秒，第1、2组 |\n| --- | --- | ---: | ---: |')
    for arm in arms:
        for mode in ('off','on'):
            values=lambda k:', '.join(f"{float(x['pairs_per_second']):,.0f}" for x in sorted(boots,key=lambda z:z['block']) if x['arm']==arm and x['observer']==mode and x['access']==k)
            print(f"| {arm} | {mode} | {values('read')} | {values('write')} |")
    print('\n| 对照 | 读吞吐变化，第1、2组 | 写吞吐变化，第1、2组 |\n| --- | ---: | ---: |')
    for a0,o0,a1,o1,label in [('native','off','off','off','未挂探，显式自旋 API 相对直接原生'),('off','off','on','off','未挂探，可睡眠后端相对显式自旋'),('native','off','native','on','直接原生，挂探相对不挂探'),('off','off','off','on','显式自旋，挂探相对不挂探'),('on','off','on','on','显式可睡眠，挂探相对不挂探')]:
        def effects(k):return ', '.join(f"{float(x['delta_pct']):+.2f}%" for x in sorted(changes,key=lambda z:z['block']) if (x['access'],x['from_arm'],x['from_probe'],x['to_arm'],x['to_probe'])==(k,a0,o0,a1,o1))
        print(f"| {label} | {effects('read')} | {effects('write')} |")
    print('\n这里的运行时“关”只关 typed 观察适配器，LockCoop 核心仍在线。不挂探的宏开/关对照仍涵盖两种完整锁后端，不等于单条 PI 指令开销。未启用观察时直接路径仍会有两区组的环境噪声。保留每个实数和反向顺序，未计算置信区间。产品 CLI 默认关闭 typed 探针。有同锁观测需求再启用；即使只输出总计，入口、对象映射等工作仍会执行。')

clean=p/'clean-contrasts.csv'
if clean.exists():
    print('\n## 完整零失败区组的敏感性\n')
    z={(r['case'],r['scope'],r['metric'],r['from_arm'],r['to_arm']):r for r in csv.DictReader(clean.open())}
    print('| 比较 | 六组中位变化 | 前五个完整零失败区组 |\n| --- | ---: | ---: |')
    for c,s,k,old,new,label in [('solo','read','operations_per_second','native','on','宏开 / 直接，读吞吐'),('solo','write','operations_per_second','native','on','宏开 / 直接，写吞吐'),('latency','writer','p99_wait_ns','native','on','宏开 / 直接，H p99'),('latency','writer','p99_wait_ns','off','on','显式宏开 / 宏关，H p99'),('latency','writer','max_wait_ns','off','on','显式宏开 / 宏关，H 最大等待'),('mixed','all_writers','jain_writer_admissions','native','on','混合饱和宏开 / 直接，写者 Jain')]:
        key=(c,s,k,old,new)
        print(f"| {label} | {float(C[key]['paired_pct_median']):+.2f}% | {float(z[key]['paired_pct_median']):+.2f}% |")
    print('\n最大等待的区组中位变化方向取决于是否保留第六组，因此不能作稳健方向判断。完整按指标的全六组和五区组数据在 report/contrasts.csv 与 report/clean-contrasts.csv。')
