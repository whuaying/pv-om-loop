const assert=require("node:assert/strict");
const model=require("../frontend/cleaning.js");
const defaults=Object.fromEntries(model.fields.map(([k,,v])=>[k,v]));
const s={arrays:["A01","A05","A06"].map(id=>({id,stringCount:2})),strings:[],
  dustAreas:["A05","A06"],station:{weather:{irradiance:800}},workOrders:[],scenario:{dust:true}};
for(const a of s.arrays)for(let i=0;i<2;i++)s.strings.push({arrayId:a.id,status:a.id==="A01"?"normal":"warning",
  power:a.id==="A01"?5:a.id==="A05"?3:4,baseCurrent:8,temperature:45});
const calc=(extra={},ctx=null)=>model.calculate(s,{...defaults,...extra},ctx);
assert.equal(calc({days:1}).best.selected.length,1);
const sample=calc({days:2});
assert.equal(sample.best.selected.length,2);
assert.equal(sample.best.spend,2*(280+200+5*6+70)+120);
assert.equal(sample.best.water,10);
assert.equal(sample.full.water-sample.best.water,5);
assert.equal(sample.best.selected[0].id,"A05");
assert.equal(calc({transport:1e6}).best.day,null);
assert.equal(calc({price:0}).best.day,null);
assert.equal(calc({rainDay:1,rinse:100}).best.day,null);
assert.equal(calc({rainDay:1,rinse:100,dust:10}).best.day,2);
assert.ok(calc({dust:0}).best.kwh>calc({dust:1}).best.kwh);
const ctx={asOf:"2026-12-16T00:00Z",forecast:{fetchedAt:"2026-12-15T23:00Z",windows:[
 {start:"2026-12-16T00:00Z",end:"2026-12-16T12:00Z",rainMm:10}]}};
assert.equal(calc({rinse:100},ctx).best.day,null);
assert.equal(calc({},ctx).weather[0].source,"部分覆盖");
assert.equal(calc({},ctx).weather[1].mm,null);
s.workOrders.push({kind:"dust",status:"已关闭",verifyPassed:true,code:"W1",closedAt:"2026-12-15",
 recoveryMetrics:{washSample:{A05:{efficiency:0}}}});
assert.deepEqual(calc().best.selected.map(x=>x.id),["A06"]);
s.arrays[2].status="fault";
assert.equal(calc().best.day,null);
s.station.weather.irradiance=0;
assert.equal(calc().eligible.length,0);
console.log("CLEANING_OK");
