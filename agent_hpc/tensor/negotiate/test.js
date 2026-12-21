const assert=require('assert'),fs=require('fs'),vm=require('vm');
const fields={mode:{value:'fresh'},solver:{value:'joint'},cap:{value:'2500'}};
vm.runInNewContext(fs.readFileSync(process.argv[2],'utf8').split('<script>')[1].split('</script>')[0],{document:{getElementById:k=>fields[k]??={}}});
for(const m of ['fresh','local','omit4'])for(const s of ['greedy','joint'])for(const c of [2000,2500,3000,3500,4000]){
 fields.mode.value=m;fields.solver.value=s;fields.cap.value=String(c);fields.cap.onchange();
 assert(!/NaN|undefined/.test(JSON.stringify(fields)));
 assert.strictEqual(fields.table.innerHTML.match(/<tr[ >]/g).length,8);
 assert.strictEqual(fields.chart.innerHTML.match(/<circle/g).length,20);
}
console.log('30 interactive views passed.');
