"""Plot per-run planning latency and end-to-end status, including failures."""
import csv
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties
from statistics import median

ROOT = Path(__file__).resolve().parent
cn = FontProperties(fname='/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc')
labels = ['Qwen3.5 0.8B','Qwen3.5 9B','DeepSeek-R1 1.5B','Qwen 9B + 明细','Qwen 9B + 组合','规则','固定方案（事后）']
modes = ['q08','q9','r1','q9list','q9build','rule','fixed']
with (ROOT/'pilot01/sessions.csv').open() as f:
    data = list(csv.DictReader(f))
with (ROOT/'compose01/sessions.csv').open() as f:
    data += [dict(mode='q9build',gen_s=r['generation_s'],qualified=r['valid'],
                  live=r['live'],won=r['won']) for r in csv.DictReader(f)]
ink = '#142c45'
colors = ['#007c72','#73b4cc','#f2b755','#e5e9ef']
fig, (a,b) = plt.subplots(1,2,figsize=(11.5,4.8),gridspec_kw={'width_ratios':[1,1.22]})
fig.subplots_adjust(left=.184,right=.97,top=.79,bottom=.22,wspace=.15)
for i,m in enumerate(modes):
    rows = [r for r in data if r['mode']==m]
    assert len(rows)==12
    times = [float(r['gen_s']) for r in rows]
    t = median(times)
    v,l,w = [sum(int(r[k]) for r in rows) for k in ('qualified','live','won')]
    a.barh(i,t,color='#496999',height=.56)
    a.text(t+.08,i,f'{t:.2f} s' if t>=.001 else f'{t*1e6:.1f} μs',va='center',color=ink)
    left=0
    for n,c in zip([w,l-w,v-l,12-v],colors):
        if n:
            b.barh(i,n,left=left,height=.65,color=c,edgecolor='white')
            b.text(left+n/2,i,str(n),color='white' if c==colors[0] else ink,ha='center',va='center')
            left+=n
for ax,lim,step,title in [(a,6,1,'从询问到方案或失败的中位耗时'),(b,12,2,'每组 12 个问题的最终状态')]:
    ax.set_ylim(len(modes)-.4,-.6)
    ax.set_xlim(0,lim)
    ax.set_xticks(range(0,lim+1,step))
    ax.set_title(title,fontproperties=cn,fontsize=13,color=ink,pad=12,loc='left')
    ax.set_axisbelow(True)
    ax.grid(axis='x',color='#e4ebf2',lw=.7)
    ax.axhline(2.5,color='#a7b4c5',ls='--',lw=.8)
    ax.axhline(4.5,color='#a7b4c5',ls='--',lw=.8)
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0,labelcolor=ink,pad=8)
a.set_yticks(range(len(modes)),labels,fontproperties=cn,fontsize=11)
b.set_yticks([])
fig.text(.03,.935,'替代计划能否抢先交付？',fontproperties=cn,fontsize=17,color=ink)
b.legend([plt.Rectangle((0,0),1,1,color=c) for c in colors],
         ['先交付','生成时有效但晚交付','合格但已过期','未通过或无方案'],
         loc='upper right',bbox_to_anchor=(1,-.14),ncol=4,frameon=False,prop=cn)
fig.savefig(ROOT/'pilot01/results.png',dpi=170)
