const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(process.argv[2],'utf8'),items={};
const document={getElementById(id){assert(html.includes('id="'+id+'"'));return items[id]??={value:({scene:'pai60',ttl:'-1'})[id]||''}}};
const js=html.split('<script>')[1].split('</script>')[0];
vm.runInNewContext(js+`
for(const sc of ['pai60','pai600','hpc600','hpc3600']){
 for(const t of [0,1,8,64,-1])for(let i=0;i<13;i++){
 el('scene').value=sc;el('ttl').value=String(t);el('rot').value=String(i);update();
 for(const key of ['stress','cards','pairs','lifetimes','compare','slice','example'])assert(!/undefined|NaN|Infinity/.test(el(key).innerHTML));
 assert.equal(el('lifetimes').innerHTML.split('class="em"').length,2);
 if(sc==='hpc600'&&i===10)assert(el('example').innerHTML.includes('+679.0'));
 }
}
console.log('260 dashboard settings verified.');
`,{document,assert,console});
