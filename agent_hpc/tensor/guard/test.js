const fs = require('fs'), vm = require('vm'), assert = require('assert');
const nodes = Object.fromEntries(['slack','deadline','batch','trace','live','sweep','delta','detail'].map(k=>[k,{}]));
nodes.limit={value:'0.75'};nodes.cap={value:'0'};nodes.front={};nodes.comparison={};nodes.slack.value='0.25';nodes.deadline.value='0.75';nodes.batch.value='12';
const html=fs.readFileSync(process.argv[2],'utf8');
const scope=vm.createContext({document:{getElementById:id=>nodes[id]}});
vm.runInContext(html.split('<script>')[1].split('</script>')[0],scope);
const data=vm.runInContext('D',scope);
for(const s of ['0.1','0.25','0.5','1']){
  for(const d of ['0.5','0.75','1','1.25']){
    nodes.slack.value=s; nodes.deadline.value=d; nodes.slack.onchange();
    assert.strictEqual(nodes.sweep.innerHTML.match(/<tr>/g).length,5);
    assert(!/NaN|undefined/.test(nodes.sweep.innerHTML+nodes.delta.innerHTML));
  }
}
assert.strictEqual(data.windows.length,40);
for (const n of ['6','12','18']){
  nodes.batch.value=n;nodes.batch.onchange();
  assert.strictEqual(nodes.live.innerHTML.match(/<tr>/g).length,4);
  assert.strictEqual(nodes.trace.innerHTML.match(/<option /g).length,({'6':12,'12':24,'18':4})[n]);
  data.windows.forEach((r,i)=>{
    if(r.n!==n)return;
    nodes.trace.value=i;nodes.trace.onchange();
    assert(!/NaN|undefined/.test(nodes.detail.innerHTML));
    assert(nodes.detail.innerHTML.includes(data.names[r.index][0]));
  });
}
console.log('Checked 16 deadline settings, three batch lengths and 40 live traces.');

for (const d of ['0.5','0.75','1','1.25']) for(const cap of ['0','5','10','144']) {
  nodes.limit.value=d;nodes.cap.value=cap;nodes.limit.onchange();
  assert.strictEqual(nodes.front.innerHTML.match(/<tr>/g).length,4);
  assert(!/NaN|undefined/.test(nodes.front.innerHTML+nodes.comparison.innerHTML));
}
