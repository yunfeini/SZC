const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(process.argv[2],'utf8'),items={};
const document={getElementById(id){assert(html.includes('id="'+id+'"'));return items[id]??={value:({source:'pai',policy:'direct',restricted:'fifo',chances:'3',tick:'3827'})[id]||''}}};
const js=html.split('<script>')[1].split('</script>')[0];
vm.runInNewContext(js+`
let transitions=0;
for(const source of ['pai','hpc'])for(const policy of ['direct','always'])for(const restricted of ['fifo','hash'])for(const chances of ['1','3']){
 for(const [k,v] of Object.entries({source,policy,restricted,chances}))el(k).value=v;
 update();
 for(const k of ['stats','hist','explain','matrix','detail','pool','jobs','state','gate'])assert(!/undefined|NaN|Infinity/.test(el(k).innerHTML));
 assert.equal(el('gate').innerHTML.split('<tr class=').length,5);
 assert.equal(el('matrix').innerHTML.split('<tr class=').length,3);
 const terms=data.effects.filter(x=>x.source===source&&x.policy===policy&&x.restricted===restricted);
 assert(Math.abs(+terms[0].served-terms[1].served-terms[2].served)<1e-6);
 assert.equal(data.hist.filter(x=>x.source===source&&x.policy===policy&&x.restricted===restricted).reduce((v,x)=>v+x.count,0),156);
 transitions++;
}
for(let i=3827;i<=3830;i++){
 el('tick').value=i;show();assert(el('stage').innerHTML.includes('19579'));
 assert.equal(el('stage').innerHTML.includes('已完成集合相同'),i===3830);
 assert.equal(el('witness').innerHTML.split('<tr class=').length,5);
}
console.log(transitions,'dashboard combinations and four case steps checked');
`,{document,assert,console});
