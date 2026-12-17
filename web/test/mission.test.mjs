import {test} from 'node:test'
import assert from 'node:assert/strict'
import {missionFlights,missionRoute} from '../src/scene/mission.js'
import {readFileSync} from 'node:fs'
const site=JSON.parse(readFileSync(new URL('../../teamkit/shared/site.json',import.meta.url)))
const m={id:'M',type:'inspect',target:'A05-A06',droneId:'U02',status:'飞行中',progress:46}
test('双区巡检按同一机巢往返，航点时间递增',()=>{
 const {points}=missionRoute(m,site)
 assert.equal(points.length,16)
 assert.deepEqual(points.at(-1).enu,site.fleet.find(d=>d.id==='U02').dock)
 assert.deepEqual(points[0].enu,points.at(-1).enu)
 assert(points.every((p,i)=>!i||p.tSec>points[i-1].tSec))
})
test('计划采用自己的起始时刻与折线，暂缓冻结',()=>{
 const flightRoute={droneId:m.droneId,startSec:72,endSec:82,points:[{tSec:0,enu:[0,0,0]},{tSec:5,enu:[0,0,35]},{tSec:10,enu:[0,60,35]}]}
 const f=missionFlights([{...m,flightRoute,progress:75}],site)[0]
 assert.deepEqual(f.enu,[0,30,35]);assert.deepEqual(f.xyz,[0,35,-30])
 const paused=missionFlights([{...m,flightRoute,progress:75,weatherHold:'强风'}],site)[0]
 assert.deepEqual(paused.enu,f.enu);assert.equal(paused.phase,'气象暂缓')
})
test('已落地、排队中、机器人及未知位置不画在飞机队',()=>{
 assert.deepEqual(missionFlights([{...m,status:'completed'},{...m,status:'排队中'},{...m,type:'robot'},{...m,target:'A99'}],site),[])
})
