const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(process.argv[2],'utf8'),items={};
const document={getElementById(id){assert(html.includes('id="'+id+'"'));return items[id]??={value:({scene:'pai60',env:'dynamic',cut:'0',card:'all'})[id]||''}}};
const js=html.split('<script>')[1].split('</script>')[0];
vm.runInNewContext(js+`
for(const sc of ['pai60','pai600','hpc600','hpc3600']){
 for(const t of [0,10,20,30])for(const gpu of ['all','0','1','2','3'])for(const e of ['fixed','dynamic']){
 el('scene').value=sc;el('cut').value=String(t);el('card').value=gpu;el('env').value=e;update();
 assert.equal(el('cut').value,sc==='pai60'?String(t):'0');
 for(const key of ['tag','diff','matrix','dist','paths','compare','result'])assert(!/undefined|NaN|Infinity/.test(el(key).innerHTML));
 assert.equal(el('compare').innerHTML.split('<tr class=').length,9);
 assert.equal(el('paths').innerHTML.split('class="track"').length,10);
 }
}
console.log('160 dashboard transitions checked.');
`,{document,assert,console});
