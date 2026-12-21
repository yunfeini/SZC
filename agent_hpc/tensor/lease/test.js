const fs=require('fs'),assert=require('assert'),vm=require('vm');
const html=fs.readFileSync(process.argv[2],'utf8');
const nodes={epoch:{value:'all'},factor:{value:'1'},timing:{value:'measured'},split:{},kind:{value:'main'},front:{},point:{},real:{},queue:{}};
vm.runInNewContext(html.split('<script>')[1].split('</script>')[0],{document:{getElementById:id=>nodes[id]}});
function check(id,count){
 const h=nodes[id].innerHTML;
 assert.strictEqual(h.match(/<tr>/g).length,count);
 assert(!/undefined|NaN/.test(h));
}
for(const e of ['all','0','1','2']){
 nodes.epoch.value=e;nodes.epoch.onchange();check('real',4);
}
for(const v of ['1','1.15','1.3','1.5','2']){
 nodes.factor.value=v;nodes.factor.onchange();check('front',4);
}
for(const v of ['measured','paired_max']){
 nodes.timing.value=v;nodes.timing.onchange();check('split',4);
}
for (const [v,n] of [['main',7],['delay',6],['shift',8]]){
 nodes.kind.value=v;nodes.kind.onchange();check('queue',n);
}
console.log('Tested all 14 offline view settings');
