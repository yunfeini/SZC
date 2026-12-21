<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SZC · 提前完成能多交付吗？</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f6f6f1;color:#16343b;font:16px/1.65 system-ui,"Noto Sans CJK SC",sans-serif}main{max-width:960px;margin:auto;padding:4vh 24px}header{border-bottom:1px solid #a3b4b1;padding-bottom:15px}small{color:#406466;letter-spacing:.05em}h1{font-size:clamp(24px,4vw,38px);line-height:1.35;margin:12px 0}p{margin:10px 0}select,button{background:white;font:inherit;border:1px solid #adc0b9;border-radius:7px;color:inherit;padding:6px 10px}button{cursor:pointer}button:hover{background:#e7f0ee}section{padding:18px 0}.controls{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.plot{background:white;border:1px solid #d0dad7;border-radius:12px;padding:22px}#bars>div{display:grid;grid-template-columns:110px 1fr 112px;align-items:center;margin:12px 0;gap:10px}.track{height:18px;background:#eef3f0;border-radius:3px}i{background:#208678;display:block;height:100%;border-radius:3px}#bars>div:first-child i{background:#597689}b{font-variant-numeric:tabular-nums;text-align:right}h2{font-size:18px;margin:0 0 12px}#interval{color:#9a481b;font-weight:600}#grid{display:flex;flex-wrap:wrap;gap:10px}#grid span{background:#eef3f1;padding:4px 10px;border-radius:5px;font-size:14px}.summary{border-left:4px solid #208678;padding:4px 15px;margin:18px 0}a{color:#066659}footer{font-size:14px;color:#526b6d}@media(max-width:540px){main{padding:14px}.plot{padding:14px}#bars>div{grid-template-columns:90px 1fr 91px;font-size:13px;gap:5px}}
</style>
<main>
<header><small>SZC　/　论文证据图　01　 ·　历史估时，非实测加速比</small>
<h1>两份计算能更早完成，就能多交付吗？</h1>
<p>6 份输入构成 30 个有序对。28 对有望缩短总完成时间，现有 5 档期限下，预计多交付的组合为 0。</p></header>
<section class="controls"><label>输入对 <select id="pair"></select></label><button id="swap">对调 A 与 B</button></section>
<div class="plot" aria-live="polite">
<h2>从通道开放到两份任务均完成的最短预计时间</h2>
<div id="bars"></div>
<p id="interval"></p>
<div id="grid"></div>
<small>每项对应现有服务期限，箭头前后分别是仅有 CPU 与两方均可选 GPU 时的预计交付数。</small>
</div>
<div class="summary" aria-live="polite"><strong>A 的回复会改变为 B 增加 GPU 选项的价值吗？</strong><p id="value"></p></div>
<footer>假设 CPU 和 GPU 各有一条通道。两份任务都可用 CPU，额外方案在开放前就绪，执行时间取独立基准的中位数。此图忽略生成耗时与失败，展示同一估时模型下的机会边界。实际结果见<a href="../experiments/evidence/cross/effects.csv">配对实验</a>。<a href="intervals.csv">查看全部区间</a></footer>
</main>
<script>
const {data,prior,windows}=__DATA__;
const el=id=>document.getElementById(id),pair=el("pair"),ms=x=>(x*1000).toFixed(3);
data.forEach((r,i)=>pair.add(new Option("A  "+r.a+"   /   B  "+r.b,i)));
function show(){
 const r=data[+pair.value], vals=[r.cpu_s,r.add_a_gpu_s,r.add_b_gpu_s,r.both_s];
 el("bars").innerHTML=vals.map((v,i)=>'<div><span>'+["仅有 CPU","A 可选 GPU","B 可选 GPU","均可选 GPU"][i]+'</span><div class="track"><i style="width:'+100*v/r.cpu_s+'%"></i></div><b>'+ms(v)+' ms</b></div>').join("");
 el("interval").textContent=r.gain_s>0?"期限在 ["+ms(r.both_s)+", "+ms(r.cpu_s)+") 毫秒内，才可能多交付 1 份。":"没有能多交付一份的期限区间。";
 const first=Math.min(prior[r.a].cpu,prior[r.b].cpu);
 el("grid").innerHTML=windows.map(w=>{const n=v=>Number(w>=first)+Number(w>=v);return "<span>"+w*1000+" ms　"+n(r.cpu_s)+" → "+n(r.both_s)+"</span>"}).join("");
 el("value").textContent="A 只有 CPU 时，为 B 增加 GPU 可节省 "+ms(r.b_saves_if_no_a_gpu)+" 毫秒。A 也有 GPU 选项时，可节省 "+ms(r.b_saves_if_a_gpu)+" 毫秒。两者相同，提前知道 A 的回复没有改变这项估计。";
}
pair.onchange=show;
el("swap").onclick=()=>{const r=data[+pair.value];pair.value=data.findIndex(p=>p.a===r.b&&p.b===r.a);show()};
show();
</script></html>
