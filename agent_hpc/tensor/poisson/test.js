const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(process.argv[2],'utf8');
const items={},document={getElementById(id){
  assert(html.includes('id="'+id+'"'));
  return items[id]??={value:({scene:'pai60',mode:'primary',caseid:'0'})[id]||''};
}};
const code=html.split('<script>')[1].split('</script>')[0];
vm.runInNewContext(code+`
D.cases.forEach((c,i)=>{
  el('caseid').value=String(i);
  for(const k of [0,1,2,3])assert.equal(draw(k),k===3?c.joint:c.base);
});
for(const sc of ['pai60','pai600','hpc600','hpc3600'])for(const a of ['primary','shape']){
  el('scene').value=sc;el('mode').value=a;update();
  assert.equal(el('algorithm').innerHTML.split('<tr>').length,5);
  for (const key of ['cards','algorithm','matrix','baselines','meaning'])assert(!/NaN|undefined/.test(el(key).innerHTML));
}
for (const n of new Set(D.paths.map(x=>x.n))){
 el('grid').value=n; paths();
 assert.equal(el('widths').innerHTML.split('<tr>').length,D.paths.filter(x=>x.n===n).length+2)
}
console.log(D.cases.length+' cases, 8 scenario settings, 13 grids verified.');
`,{document,assert,console});
