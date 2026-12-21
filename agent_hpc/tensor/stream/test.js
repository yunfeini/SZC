const fs=require('fs'),vm=require('vm'),assert=require('assert');
const v={scenario:{value:'pai60'},priority:{value:'fifo'},rate:{value:'2'}};
vm.runInNewContext(fs.readFileSync(process.argv[2],'utf8').split('<script>')[1].split('</script>')[0],{document:{getElementById:k=>v[k]??={}}});
for(const s of ['pai60','pai600','hpc600','hpc3600'])for(const p of ['fifo','fair'])for(const r of ['0.5','2','8']){
 v.scenario.value=s;v.priority.value=p;v.rate.value=r;v.rate.onchange();
 assert(!/NaN|undefined/.test(JSON.stringify(v)));
 for(const [id,n] of [['policies',8],['fairness',4],['matrix',3]])assert.strictEqual(v[id].innerHTML.match(/<tr[ >]/g).length,n);
}
console.log('24 offline dashboard states checked.');
