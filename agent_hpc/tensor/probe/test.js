const fs=require('fs'),vm=require('vm'),assert=require('assert');
const n={};
for(const k of ['matrix','explain','grid','limit','repeat','real','p','q'])n[k]={checked:true};
for(const [k,v] of Object.entries({time:'8',scope:'interval',menu:'5',budget:'2',prep:'8',many:'5'}))n[k]={value:v};
vm.runInNewContext(fs.readFileSync(process.argv[2],'utf8').split('<script>')[1].split('</script>')[0],{document:{getElementById:k=>n[k]}});
function test(id,count){
 const html=n[id].innerHTML;
 assert.strictEqual(html.match(/<tr[ >]/g).length,count);
 assert(!/NaN|undefined/.test(html));
}
for(let i=0;i<4;i++){n.p.checked=!!(i&1);n.q.checked=!!(i&2);n.p.onchange();test('matrix',9);}
for(const t of ['4','8','16']){n.time.value=t;n.time.onchange();test('real',3);}
for(const scope of ['interval','all'])for(const menu of ['2','5'])for(const budget of ['1','2'])for(const prep of ['2','8','24']){
 for(const [k,v] of Object.entries({scope,menu,prep,budget}))n[k].value=v;
 n.menu.onchange();test('grid',13);
}
for(const m of ['2','5']){n.many.value=m;n.many.onchange();test('repeat',6);}
console.log('All 33 offline page settings passed.');
