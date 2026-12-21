const fs = require("node:fs"), vm = require("node:vm"), assert = require("node:assert/strict");
const html = fs.readFileSync(process.argv[2], "utf8");
const script = html.split("<script>")[1].split("</script>")[0];
const elements = Object.fromEntries(Array.from(html.matchAll(/ id="([a-z]+)"/g), m =>
  [m[1], { style: {}, value: "", innerHTML: "", textContent: "" }]));
elements.state.value = "size1";
elements.deadline.value = "0";
const env = vm.createContext({document: {getElementById: id => elements[id]}});
vm.runInContext(script, env);
const names = vm.runInContext("cases", env);
assert.equal(names.length,15);
let seen=0;
for (const n of names) for (const state of ["size1","size4"]) for (const d of ["0","0.5","1","2","5","10","30"]) {
  elements.instance.value=n;
  elements.state.value=state;
  elements.deadline.value=d;
  elements.deadline.onchange();
  assert.equal((elements.details.innerHTML.match(/<tr /g)||[]).length,11);
  assert.equal((elements.overview.innerHTML.match(/class="bar"/g)||[]).length,6);
  assert(!/NaN|undefined/.test(elements.details.innerHTML+elements.overview.innerHTML+elements.finding.textContent));
  seen++;
}
console.log("Rendered",seen,"filter combinations.");
for (const n of ["1","16"]) {
  elements.batch.value=n;
  elements.batch.onchange();
  assert.equal((elements.race.innerHTML.match(/<tr>/g)||[]).length,4);
  assert(!/NaN|undefined/.test(elements.race.innerHTML));
}
