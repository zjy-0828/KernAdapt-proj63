"""Display the Stage 2 cold-boot results in a terminal, or write the figure."""
import argparse,csv
from pathlib import Path
from statistics import median

NAMES={"plain":"原生","coop":"原生 + LockCoop","pi":"仅 mutex PI","both":"PI + 集成 LockCoop",
       "legacy":"PI + 旧策略","sensor":"PI + 仅传感"}
ORDER=["plain","coop","pi","legacy","sensor","both"]
def show(analysis):
    rows={r["arm"]:r for r in csv.DictReader((analysis/"by-arm.csv").open())}
    print("MariaDB 10.6.7 × sysbench OLTP read/write | 4 vCPU / QEMU TCG")
    print("6次独立冷启动/臂，8客户端，4张表×2000行，单次6秒；以下为启动中位数。")
    print(f"{'Arm':10} {'TPS':>8} {'P50 ms':>8} {'P95 ms':>8} {'P99 ms':>8} {'Max ms':>8} {'Jain':>9} {'Total commits*':>14}")
    for arm in ORDER:
        r=rows[arm]
        print(f"{arm:10} {float(r['tps']):8.2f} {float(r['p50_ms']):8.2f} {float(r['p95_ms']):8.2f}"
              f" {float(r['p99_ms']):8.2f} {float(r['max_ms']):8.2f} {float(r['jain']):9.6f} {int(r['transactions']):14d}")
    print("* 最末列为该策略六次冷启动成功提交总数。Jain 按各客户端成功事务计算。")
    print("plain 原生，coop 原生+LockCoop，pi 仅普通 mutex PI，legacy PI+旧策略，sensor PI+仅传感，both PI+集成 LockCoop。")

def plot(analysis,output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties
    from matplotlib.ticker import MaxNLocator,ScalarFormatter
    font=Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    if font.exists():
        matplotlib.font_manager.fontManager.addfont(str(font))
        plt.rcParams["font.family"]=FontProperties(fname=str(font)).get_name()
    plt.rcParams.update({"axes.spines.top":False,"axes.spines.right":False,"axes.spines.left":False,"axes.unicode_minus":False})
    data=list(csv.DictReader((analysis/"boots.csv").open()))
    fig,axes=plt.subplots(1,4,figsize=(13.4,5.4),sharey=True)
    fig.subplots_adjust(left=.155,right=.977,top=.73,bottom=.18,wspace=.21)
    fig.text(.035,.929,"MariaDB 的吞吐、延迟与客户端公平度",fontsize=22,fontweight="bold",color="#17324d")
    fig.text(.035,.855,"六个平衡区组 · 每点一次冷启动 · 深色竖线为该策略的六次中位数",fontsize=13,color="#344657")
    for ax,(key,title,unit) in zip(axes,[("tps","吞吐","事务/秒"),("p99_ms","P99 延迟","毫秒"),
                                     ("max_ms","最大延迟","毫秒"),("jain","Jain 公平指数","0 至 1，越高越均匀")]):
        for i,arm in enumerate(ORDER):
            values=[float(r[key]) for r in data if r["arm"]==arm]
            assert len(values)==6
            ax.axhline(i,color="#e4e8ed",lw=1,zorder=0)
            ax.scatter(values,[i+j for j in (-.13,-.08,-.025,.025,.08,.13)],
                       s=32,facecolor="#86bace",edgecolor="#28586b",linewidth=.6,zorder=3)
            x=median(values);ax.plot([x,x],[i-.23,i+.23],color="#142d49",lw=2.5,zorder=4)
        ax.set_title(title,fontsize=15,loc="left",fontweight="bold",color="#17324d",pad=15)
        ax.set_xlabel(unit,fontsize=10)
        ax.tick_params(axis="y",length=0,labelsize=12)
        ax.tick_params(axis="x",labelsize=9,color="#567")
        ax.xaxis.set_major_locator(MaxNLocator(nbins=4))
        fmt=ScalarFormatter(useOffset=False);fmt.set_scientific(False);ax.xaxis.set_major_formatter(fmt)
        ax.set_ylim(5.55,-.55)
    axes[0].set_yticks(range(6),[NAMES[a] for a in ORDER])
    fig.text(.035,.054,"4 vCPU · QEMU TCG / HPET · 8 客户端 · 4 张 InnoDB 表 × 2000 行 · 每次测量 6 秒 · 数据位于客体内存文件系统",fontsize=10,color="#344657")
    fig.savefig(output,dpi=165,bbox_inches="tight",pad_inches=.22,metadata={"Title":"MariaDB OLTP six-arm cold-boot comparison"})
    plt.close(fig)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("analysis",type=Path);p.add_argument("--png",type=Path)
    a=p.parse_args();show(a.analysis)
    if a.png:plot(a.analysis,a.png)
