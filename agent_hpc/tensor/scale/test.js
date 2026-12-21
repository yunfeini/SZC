const fs=require("fs"),vm=require("vm"),assert=require("assert");
const elt={};
function node(id){return elt[id]??=( {value:"",innerHTML:""} );}
node("mode").value="local";node("menu").value="5";
vm.runInNewContext(fs.readFileSync(process.argv[2],"utf8").split("<script>")[1].split("</script>")[0],{document:{getElementById:node}});
assert.match(elt.focus.innerHTML,/57 组存在互补组合，7 组必须联合/);
assert.match(elt.example.innerHTML,/384/);
assert.match(elt.model.innerHTML,/48/);
let count=0;
for(const mode of ["split","fixed","wide","local"])for(const m of ["2","5"]){
  elt.mode.value=mode;elt.menu.value=m;elt.mode.onchange();
  const size=mode=="split"?6:7;
  for(const n of (mode=="split"?[4,8,16,32,64,128]:[4,8,12,16,32,64,128])){
    elt.n.value=String(n);elt.n.onchange();
    for(const id of ["result","speed"])assert.strictEqual(elt[id].innerHTML.match(/<tr[ >]/g).length,size+1);
    for(const id of ["rates","gain"])assert.strictEqual(elt[id].innerHTML.match(/<circle/g).length,size*3);
    assert(elt.focus.innerHTML.startsWith("<b>"+n+" 个"));
    assert(!/NaN|undefined/.test(JSON.stringify(elt)));
    ++count;
  }
}
console.log(count,"offline dashboard states checked.");
