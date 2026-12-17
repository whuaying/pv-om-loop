const fs=require('fs'),path=require('path');
const read=p=>fs.readFileSync(path.resolve(__dirname,p),'utf8');
const root='../', dir=root+'deliverables/007_kubuqi_real_station_layout/';
const src=read(dir+'m3_real_station_console_3d_dual.html');
const [,,lib,core]=src.split('<script>');
function cut(a,b){let i=core.indexOf(a),j=core.indexOf(b,i+1);if(i<0||j<0)throw Error(a);return core.slice(i,j)}
const cases=JSON.parse(cut('const CASES=',', IMG=new Image()').slice(12));
const audit=require('./bind.cjs')(src,cases);
fs.writeFileSync(path.join(__dirname,'panel-audit.json'),JSON.stringify(audit,null,2))
const data={rows:JSON.parse(read(dir+'m2_real_strategy_cost_comparison.json')).strategy_comparison.rows.filter((r,i)=>[1,3,5].includes(i))};
for(const c of Object.values(cases)){delete c.site_config;delete c.tasks;delete c.alarms;if(c!==cases.baseline)delete c.terrain}
const engine=cut('function interp(', 'function rebuildDynamic3DFleet(')
.replace("if(window.__threeState.mainView==='orbit') renderOrbitView(current);","dirty=true;")
.replace('0x7fb3e2','0x1a2b38').replace('0xc9d7e2','0xbcc5c6')
.replace('renderer3d.toneMappingExposure=1.08','renderer3d.toneMappingExposure=1.15')
.replace('scene3d.add(gltf.scene);','scene3d.add(gltf.scene); styleScene(gltf.scene,sun);')
.replace('varying vec3 vWPos; varying vec3 vWNorm;\n        vec3 ironbow','varying vec3 vWPos; varying vec3 vWNorm;\n        vec3 ironbow')
.replace('uniform float uTime;', 'uniform float uTime; uniform float uPanel;')
.replace('bool isPanel = (N.z > 0.30 && N.y > 0.55 && vWPos.y > 0.4);', 'bool isPanel = uPanel > 0.5;')
.replace('float maskFactor = isPanel ? 1.15 : (isEquip ? 0.55 : 0.14);','float maskFactor = isPanel ? 1.15 : 0.0;')
.replace('uTime:{value:0.0}', 'uTime:{value:0.0},uPanel:{value:0.0}')
.replaceAll('draw(current);','dirty=true;')
.replace('orbitControls.minDistance=isMultiKm?120:25','orbitControls.minDistance=32')
.replace('isMultiKm?2.0:0.5','0.7')+cut('function carStates(t)','function drawMap(t)');
const filtered=engine.replace('float maskFactor = isPanel ? 1.15 : 0.0;', 'float maskFactor = isPanel ? 1.15 : 0.0;')
.replace('vec2((d.x - 12.0) / 14.0, (d.y - 6.0) / 7.5)', 'vec2(d.x / 2.4, d.y / 1.6)')
.replace('broad + max(core1, core2)', 'broad * 0.14 + core1')
.replace('31.0 + 9.5 * ndl', '28.0 + 5.0 * ndl');
const bundle=lib.split('</script>')[0]+'</script><script>\nconst CASES='+JSON.stringify(cases)+',EX='+JSON.stringify(data)+', '+cut('SAT=','let D=CASES.baseline;')+'\n'+(read('stage.js')+'\n'+read('link.js')).replace('/*ENGINE*/',()=>filtered);
const out=read('stage.html').replace('/*BUNDLE*/',()=>bundle).replace('<!--LICENSE-->',()=> '<!--\n'+read(root+'LICENSE')+'\n'+read(root+'THIRD_PARTY_NOTICES.md').replaceAll('-->','→')+'\n-->');
fs.writeFileSync(path.resolve(__dirname,'../deliverables/command-v49.html'),out);
console.log(out.length);
