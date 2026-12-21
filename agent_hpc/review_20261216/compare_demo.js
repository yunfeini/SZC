// Pure local dry-run of the saved walkthrough's case table. Node 18, no dependencies.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const vm = require('node:vm');
const html = fs.readFileSync(path.resolve(__dirname, '../architecture/walkthrough.html'), 'utf8');
assert.equal(crypto.createHash('sha256').update(html).digest('hex'), 'fa5c62e1a95299130d5d85b451a8d6724565ae35e0e5e08cbd15d55bee03a849');
const source = html.split('<script>')[1].split('const el=id')[0];
const decide = vm.runInNewContext(source + '\ndecide', Object.create(null));
const out = {slots_min:20, slots_max:36, delay_min:1, delay_max:29, pairs:0, same:0,
             new_wins:0, cached_wins:0, targeted:0, targeted_same:0, cached_asks:0};
for(let slots=20; slots<=36; slots++){
  for(let d=1;d<=29;d++){
    const fresh = decide(slots,d,'new');
    const cached = decide(slots,d,'cached');
    out.pairs++;
    out.targeted+=fresh.asks;
    out.cached_asks+=cached.asks;
    if(fresh.score===cached.score){
      out.same++;
      out.targeted_same+=fresh.asks;
      assert.equal(fresh.endA,cached.endA);
      assert.equal(fresh.endB,cached.endB);
    } else if(fresh.score>cached.score) out.new_wins++;
    else out.cached_wins++;
  }
}
assert.equal(out.pairs,out.same+out.new_wins+out.cached_wins);
console.log(JSON.stringify(out,null,2));
