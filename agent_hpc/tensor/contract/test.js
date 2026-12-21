const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(process.argv[2],'utf8'),items={};
const document={getElementById(id){assert(html.includes('id="'+id+'"'));return items[id]??={value:({source:'pai',condition:'dynamic',reserve:'0',cap:'2',which:'0'})[id]||''}}};
const js=html.split('<script>')[1].split('</script>')[0];
vm.runInNewContext(js+`
let transitions=0;
for(const source of ['pai','hpc'])for(const env of ['fixed','dynamic'])for(const cut of ['0','20'])for(const cap of ['1','2','8'])for(const ref of ['direct','step','backoff']){
 for(const [k,v] of Object.entries({source,condition:env,reserve:cut,cap,ref}))el(k).value=v;
 update();
 const full=source!=='pai'||env!=='dynamic'||cap==='2';
 assert.equal(el('cap').value,full?'2':cap);
 for(const k of ['tag','matrix','diff','interaction','tenants','role','compare','joint','pressure','extraResult'])assert(!/undefined|NaN|Infinity/.test(el(k).innerHTML));
 assert.equal(el('compare').innerHTML.split('<tr class=').length,full?9:5);
 assert.equal(el('tenants').innerHTML.split('<tr class=').length,4);
 assert.equal(el('extra').hidden,!full||env!=='dynamic');
 assert.equal(el('pressure').innerHTML.split('<tr class=').length,3);
 transitions++;
}
for(let i=0;i<4;i++){
 el('which').value=i;showCase();
 assert(el('lead').innerHTML.includes(3827+i));assert(!/undefined|NaN/.test(el('detail').innerHTML));
}
console.log(transitions,'dashboard transitions and four epochs checked.');
`,{document,assert,console});
