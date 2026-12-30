// Run with node tests/js/smoke_factory.js
const fs = require("node:fs"), vm = require("node:vm"), assert = require("node:assert/strict");
const context = {};
vm.runInNewContext(fs.readFileSync(require("node:path").resolve(__dirname,"../../eqtwin/ui/static/app/factory.js"),"utf8"), context);
const {linePreset,lineNetwork,lineRun,lineCommand}=context;
for(const [agvs,policy] of [[1,"auto"],[3,"auto"],[8,"auto"],[3,"A"],[3,"B"]]){
  const cfg={...linePreset(),agvs,policy},net=lineNetwork(cfg),run=lineRun(cfg,net,0);
  assert.equal(net.errors.length,0);
  let last=0;
  for(let i=0;i<3;i++){
    run.advance(240);
    const {number,delivered}=run.stats();
    assert.ok(delivered>last);
    last=delivered;
    const active=[...run.boxes,...run.cars.map(c=>c.load).filter(Boolean)];
    assert.equal(active.length+delivered,number);
    assert.equal(new Set(active.map(t=>t.id)).size,active.length);
    if(policy==="A")assert.equal(run.serviced[1],0);
    if(policy==="B")assert.equal(run.serviced[0],0);
    for(const [j,c] of run.cars.entries()){
      if(agvs>1)assert.ok((run.cars[(j+1)%agvs].d-c.d+net.total)%net.total>=1.999);
    }
  }
}
const cfg=linePreset();
cfg.edges.shift();
assert.ok(lineNetwork(cfg).errors.length);
assert.equal(lineCommand("투입 2초, AGV 5대",cfg).agvs,5);
assert.throws(()=>lineCommand("AGV 15대",cfg));
assert.throws(()=>lineCommand("투입 1초, 알 수 없는 명령",cfg));
console.log("Factory routing and tray conservation passed");
