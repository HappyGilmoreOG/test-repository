// node --test test/*.js   Expected values: CoolProp, published tables or hand calculation.
const test=require('node:test'),A=require('node:assert'),E=require('../app/engine.js');
const near=(a,b,pct,m='')=>A.ok(Math.abs(a-b)<=Math.abs(b)*pct/100,`${m} got ${a}, want ${b} ±${pct}%`);
test('ammonia properties',()=>{near(E.nh3(5).p,34.27,.5);near(E.nh3(86).p,169.2,.5);near(E.nh3T(34.27),5,3);near(E.nh3(86).rl,37.16,.5)});
test('standard ton 5F/86F: 474 Btu/lb, 3.44 cfm/TR, COP near 4.76',()=>{
 near(E.nh3(5).hg-E.nh3(86).hf,474.4,.5);
 const r=E.comp({rows:[{lvl:'hi',tr:100,use:100}],grow:0,arr:'one',tl:-40,th:5,tc:86,eff:100,ve:100,sl:0,sh:0,nl:1,nh:1});
 near(r.stages[0].cfm/100,3.44,1.5);near(r.cop,4.76,1.5);near(r.stages[0].k.t2s,210,2)});
test('two-stage energy balance and saves power over single stage',()=>{
 const v={rows:[{lvl:'lo',tr:100,use:100}],grow:0,tl:-40,th:20,tc:95,eff:75,ve:85,sl:0,sh:0,nl:1,nh:1};
 const a=E.comp({...v,arr:'two'}),b=E.comp({...v,arr:'one'});
 A.ok(a.bhp<b.bhp);near(a.stages[1].tr*12000,100*12000+a.stages[0].bhp*2544.4,.01)});
test('water in 4 in Sch 40 at 200 gpm: 5.04 ft/s, about 1.0 psi/100 ft (Crane 0.96)',()=>{
 const f=E.liquid('water',60),r=E.line(200*8.0208*f.rho,f.rho,f.mu,4.026,.00015);near(r.v,5.04,.5);near(r.dp,.97,5)});
test('laminar friction is 64/Re',()=>near(E.friction(1000,.0001),.064,1));
test('steam 100 psig',()=>{const s=E.steam(114.696);near(s.t,337.9,.2);near(s.hg-s.hf,881,.3);near(s.rv,.2569,.5)});
test('pump by hand: 200 gpm, 50 ft net static, no friction pieces',()=>{
 const r=E.pump({fluid:'custom',sg:1,mu:1,cp:1,pv:.3,temp:60,gpm:200,mat:'s40',sSize:4,dSize:4,sLen:0,sEl:0,sVal:0,dLen:0,dEl:0,dVal:0,zs:5,zd:55,ps:0,pd:0,eq:0,margin:0,eff:65,elev:0});
 near(r.tdh,50,.1);near(r.bhp,200*50/3960/.65,.1);near(r.npsha,(14.696-.3)*2.309+5,.2)});
const H={type:'phe',hf:'water',cf:'water',hg:100,cg:100,h1:180,h2:140,c1:60,c2:100,hp:100,ct:20,solve:'c2',U:700,over:0,plate:5};
test('exchanger duty, LMTD, inverse solve',()=>{const r=E.hx(H);near(r.Q,100*500*40*.976,1);near(r.lmtd,80,1);
 const b=E.hx({...H,solve:'cg',c2:r.c2});near(b.cg,100,.5);const c=E.hx({...H,solve:'h2',c2:r.c2});near(c.h2,140,.5)});
test('1-2 shell F: R=1, P=0.333 gives 0.957',()=>near(E.hx({...H,type:'st',h1:180,h2:140,c1:60,c2:100}).F,.957,.3));
test('1-2 shell F is continuous at R=1',()=>{const f=h2=>E.hx({...H,type:'st',solve:'hg',h2}).F;near(f(140.05),f(140),.2);near(f(139.95),f(140),.2)});
test('temperature cross is refused',()=>A.ok(E.hx({...H,hg:400}).err));
test('boiler: 34.5 lb/h per hp from and at 212',()=>{
 const r=E.boiler({rows:[{kind:'lb',qty:3450,use:100}],psig:0,loss:0,grow:0,bd:0,tfw:212,ret:100,tret:212,tmu:60,n:1,eff:80});near(r.bhp,100,.5)});
test('boiler water balance closes',()=>{const r=E.boiler({rows:[{kind:'lb',qty:10000,use:100}],psig:100,loss:5,grow:0,bd:4,tfw:227,ret:60,tret:180,tmu:60,n:2,eff:82});
 near(r.fw,r.mu+r.da+r.net*.6,.01);near(r.gross,r.net+r.da,.01);near(r.fw*(227-32),r.net*.6*148+r.mu*28+r.da*r.st.hg,.1)});
test('air: near 4-5 cfm/hp at 100 psig',()=>{const r=E.air({rows:[{scfm:1000,n:1,use:100}],elev:0,tin:68,rh:0,grow:0,leak:0,psig:100,trt:0,eff:78,n:1,sec:60,ev:100,dp:10,hrs:1,kwh:1});
 near(r.acfm,987,.5);A.ok(r.acfm/r.bhp>4&&r.acfm/r.bhp<5);near(r.gal,100*14.696/10*7.4805,.1)});
test('condenser factor is 1 at its rating point and rises as condensing falls',()=>{near(E.hrf(96.3,78),1,.01);A.ok(E.hrf(90,78)>E.hrf(95,78));A.ok(E.hrf(95,70)<1)});
test('liquid valve: 100 gpm water, 10 psi -> Cv 31.6',()=>near(E.valve({svc:'liquid',style:'globe',fluid:'custom',sg:1,mu:1,cp:1,pv:.3,temp:60,gpm:100,p1:60,p2:50,turn:20}).cv,31.6,.2));
test('choked steam: ISA equation by hand',()=>{const r=E.valve({svc:'steam',style:'globe',p1:100,p2:15,lbh:5000,temp:0,turn:20});A.ok(r.choked);
 near(r.cv,5000/(63.3*(2/3)*Math.sqrt(.65*114.696*.2569)),.5)});
test('ammonia: every line type returns a size, and wet return is larger than dry suction',()=>{
 const v={tr:100,ts:20,tc:95,tf:95,td:170,sh:10,n:4,len:100},g=k=>E.nline({...v,kind:k,vmax:E.NLINES[k][1],dmax:E.NLINES[k][2]});
 for(const k in E.NLINES){const r=g(k);A.ok(r.best,k);console.log(k,r.best.n,r.best.v.toFixed(1),r.best.drop.toFixed(3))}
 A.ok(g('wet').best.n>=g('suc').best.n)});
test('vessels',()=>{const v={kind:'rec',ori:'v',t:20,tf:95,tr_:200,K:.15,n:4,min:5,surge:20,sep:24,lvl:50,ld:5,hmax:8};
 const a=E.vessel(v),b=E.vessel({...v,ori:'h'}),c=E.vessel({kind:'hpr',lb:5000,tr:100,fill:80,ld:4});
 console.log(a.d,a.L,a.vs,a.gpm,'|',b.d,b.L,b.gov,'|',c.d,c.L,c.relief);
 A.ok(a.use<=1&&b.use<=1.001);near(a.vs,.15*60*Math.sqrt((40.43-.1693)/.1693),.2);near(c.vol,5000/36.4/.8,1)});
test('electrical: NEC 430.24 feeder by hand',()=>{
 const r=E.elec({volt:'480',adj:100,pfo:90,grow:0,len:200,z:5.75,pft:95,rows:[{kind:'mot',size:100,n:2,run:1,use:100},{kind:'mot',size:50,n:1,run:1,use:100},{kind:'mot',size:10,n:3,run:3,use:100}]});
 near(r.amps,124*1.25+65+42,.01);A.equal(r.rows[0].br,350);A.equal(r.w.label,'300 kcmil');A.equal(r.maxOc,450);A.equal(r.rows[1].w.label,'4 AWG')});
test('electrical: 1000 kVA, 480 V, 5.75% gives 20.9 kA; over 500 kcmil goes parallel',()=>{const r=E.elec({volt:'480',adj:100,pfo:90,grow:0,len:100,z:5.75,pft:95,rows:[{kind:'kw',size:700,n:1,run:1,use:100}]});A.equal(r.xf,1000);near(r.isc,20.9,.5);near(r.kva,777.8,.1);A.equal(E.wire(700).n,2);near(E.flc(600,480),1.18*600,6)});
const Q=require('../app/equipment.js');
const one=(tool,eq,p,v={psig:100})=>Q.toEngine(tool,Object.fromEntries(Object.entries({...Q.make(tool,eq),...p}).map(([k,x])=>[k,x===''?(k==='a'?null:0):x!==null&&k!=='eq'&&k!=='name'&&isFinite(x)?+x:x])),v);
test('steam equipment by hand',()=>{
 near(one('boiler','hose',{d:.25,p:100}).qty,51.43*.04909*114.696*.97,.1);
 near(one('boiler','hx',{gpm:100,a:60,b:140}).qty,100*500*80/1000,1.5);
 near(one('boiler','inj',{f:'water',gpm:10,a:60,b:160}).qty,10*498*100/(1189.6-128),1.5);
 near(one('boiler','tank',{gal:1000,a:60,b:160,min:60}).qty,1000*8.3*100/1000,1);
 near(one('boiler','heater',{mbh:100,n:6}).qty,600,.01);A.ok(one('boiler','hx',{a:140,b:60}).e)});
test('air equipment by hand',()=>{near(one('air','cyl',{d:2,s:6,c:20,p:80}).scfm,2*3.1416*6*20/1728*6.517,.2);near(one('air','blow',{d:.25,p:100}).scfm,104*.97,2)});
test('ammonia equipment by hand',()=>{near(one('comp','freeze',{f:'water',m:1000,a:42,b:22}).tr,1000*(10+144+5)/12000,.1);near(one('comp','ice',{q:1,a:32}).tr,149*2000*1.15/288000,.1);
 near(one('comp','chill',{f:'water',gpm:24,a:54,b:44}).tr,10,1)});
test('every item in every catalog gives a positive load',()=>{for(const t in Q.CAT)for(const c of Q.CAT[t]){const r=one(t,c[0],{},{psig:100,gpm:150,fluid:'water',temp:60});const x=r.psi??r.qty??r.scfm??r.tr??r.size;A.ok(x>0&&isFinite(x),t+' '+c[0]+' '+JSON.stringify(r));if(t==='elec'&&r.kind!=='kw')A.ok(['mot','vfd'].includes(r.kind))}});
test('older saved rows keep the same load',()=>{
 const m=(t,r)=>{const o=Q.migrate(t,r);return Q.toEngine(t,o,{psig:100})};
 near(m('boiler',{name:'a',kind:'liq',qty:120,dt:60,use:70}).qty*1000,120*8.0208*62*60,.01);A.equal(m('boiler',{kind:'lb',qty:1200,use:100}).qty,1200);
 A.equal(m('air',{scfm:60,n:4,use:80}).scfm,60);A.equal(m('comp',{lvl:'lo',tr:90,use:100}).tr,90);
 const e=m('elec',{kind:'mot',size:300,n:2,run:2,use:85});A.equal(e.size,300);A.equal(e.kind,'mot');A.equal(m('elec',{kind:'kw',size:90,n:1,run:1,use:80}).size,90)});
test('liquid sugar matches published sucrose data at 68F',()=>{
 const a=E.liquid('sugar',68,{brix:20}),b=E.liquid('sugar',68,{brix:65});near(a.rho/62.32,1.0829,.2);near(a.mu,1.945,3);near(b.rho/62.32,1.3190,.3);near(b.mu,147,6);A.ok(E.liquid('sugar',120).mu<E.liquid('sugar',68).mu)});
test('slurry density by mass balance, and every liquid works in every liquid tool',()=>{near(E.liquid('slurry',60,{sol:20,ssg:2.5}).rho/62.37,1/(.2/2.5+.8),.1);
 for(const [k] of E.LIQUIDS){const p=E.liquid(k,60,{sg:1,cp:1,mu:1,pv:.3});A.ok([p.rho,p.cp,p.mu].every(x=>x>0&&isFinite(x)),k)}});
test('own liquids: usable, and a deleted one still calculates in old projects',()=>{E.setLiquids([{id:'a',name:'Syrup',sg:1.2,cp:.7,mu:30,pv:.4,del:1}],()=>false);near(E.liquid('my-a',60).rho,1.2*62.37,.01);A.ok(!E.LIQUIDS.some(x=>x[0]==='my-a'));E.setLiquids()});
test('equipment pressure drop three ways',()=>{const v={gpm:200,fluid:'custom',sg:1,mu:1,cp:1,pv:.3,temp:60};
 near(one('pump','phe',{q:100,dp:5},v).psi,20,.01);near(one('pump','cv',{cv:100},v).psi,4,.01);near(one('pump','gauge',{a:50,b:35,q:200,h:23.09},v).psi,5,.1);A.ok(one('pump','gauge',{a:30,b:35},v).e)});
test('pump with head entered: 200 gpm at 100 ft, 65%',()=>{const r=E.pumpPower({fluid:'custom',sg:1,mu:1,cp:1,pv:.3,temp:60,gpm:200,head:100,eff:65});near(r.bhp,200*100/3960/.65,.1);A.equal(r.motor,10);near(r.psi,43.3,.1)});
test('valve styles: sizes rise with Cv, every style sizes, linear travel, own data',()=>{
 const v={svc:'liquid',fluid:'custom',sg:1,mu:1,cp:1,pv:.3,temp:60,gpm:5,p1:60,p2:35,turn:20};
 for(const k in E.VALVES){const L=E.VALVES[k][3];A.ok(L.every((x,i)=>!i||x[0]>L[i-1][0]&&x[1]>L[i-1][1]),k);const r=E.valve({...v,style:k});A.ok(r.best,k);near(r.cv,1,.2,k)}
 const o=E.valve({...v,style:'own',osize:'2',ocv:2,oFL:.9,oxT:.7,ochar:'lin'});near(o.rows[0].t,(.5-.02)/.98*100,.3);A.equal(o.best.n,2)});
test('pasteurizer, CIP skid and case washer by hand',()=>{
 near(one('boiler','past',{f:'water',gpm:100,a:40,b:160,regen:90,loss:0}).qty,100*496*120*.1/1000,1);
 const c={gal:500,a:60,b:160,min:20,gpm:120,dt:10};near(one('boiler','cip',c).qty,25*496*100/1000,1);near(one('boiler','cip',{...c,min:120}).qty,120*8.0208*61*10/1000,1);
 near(one('boiler','wash',{gpm:10,a:60,b:140,loss:25}).qty,10*498*80*1.25/1000,1);
 const d=one('boiler','wash',{gpm:10,a:60,b:140,loss:25,by:'direct'});A.ok(d.open);near(d.qty,10*498*80*1.25/(1189.6-108),1)});
test('exchanger types share one heat balance; older rows without a loss are unchanged',()=>{
 const p={f:'water',gpm:100,a:60,b:140},g=one('boiler','hx',p).qty;near(one('boiler','hxp',p).qty/g,1.02,.01);near(one('boiler','hxs',p).qty/g,1.05,.01);
 near(Q.toEngine('boiler',Q.migrate('boiler',{eq:'hx',...p,n:1,use:100}),{psig:100}).qty,g,.001)});
test('shells in series: two shells at P=0.5, R=1 each act as P=0.333',()=>{near(E.shellF(1,.5,2),.957,.3);near(E.shellF(1.001,.5,2),E.shellF(1,.5,2),.3);
 const r=E.hx({...H,type:'st',h1:90,h2:38,hg:100,cg:250,c1:28,hf:'raw',cf:'pg30'});A.ok(r.shells>1&&r.F>=.8);A.equal(E.hx({...H,type:'st'}).shells,1)});
const HT={use:'htst',rg:'yes',reg:90,pf:'water',pg:100,pa:40,pb:160,pc:38,mh:'water',mhg:150,mht:175,mhp:5,mc:'pg30',mcg:200,mct:25,hs:15,ht:'3',Ur:600,Uh:600,Uc:450,over:0,plate:5};
test('HTST: temperatures, regeneration balance, hold tube by hand',()=>{const r=E.hxRegen(HT);A.equal(r.err,undefined);near(r.t1,148,.01);near(r.t2,52,.01);
 const g=r.sec('Regeneration');near(g.dt,12,.01);near(g.area,g.Q/(600*12),.01);near(g.Q,100*496*108,1);near(r.sec('Heating').Q,100*496*12,2);near(r.sec('Cooling').Q,100*500*14,1);
 near(r.hold,100/60*15/7.4805/(Math.PI/4*(2.87/12)**2),.1);
 const n=E.hxRegen({...HT,rg:'no',mht:200,mhg:200,pc:60});near(n.sec('Heating').Q,100*496*120,1.5);A.equal(n.secs.length,2);A.ok(E.hxRegen({...HT,pc:60}).err);
 const s=E.hxRegen({...HT,mh:'steam'});A.ok(s.sec('Heating').r.stLb>0)});
test('regeneration on a cooler and on a heater cuts the outside duty by its share',()=>{
 const c={use:'cool',rg:'yes',reg:50,hf:'water',hg:100,h1:100,h2:40,cf:'pg30',cg:250,c1:28,solve:'c2',U:550,Ur:600,over:0,plate:5};
 const a=E.hxRegen(c);near(a.sec('Cooling').Q,100*498*30,1);near(a.out,70,.01);near(a.sec('Regeneration').dt,30,.01);
 const h=E.hxRegen({...c,use:'heat',hf:'water',hg:150,h1:180,cf:'water',cg:100,c1:40,c2:120,solve:'h2'});near(h.sec('Heating').Q,100*495*40,1.2);near(h.out,80,.01)});
const Gl=require('../app/glossary.js');
test('legend finds real uses only',()=>{const has=(s,t)=>Gl.glossaryFor(s).some(g=>g.term===t);
 A.ok(has('Low load\n89 TR','TR'));A.ok(!has('TRAVEL','TR'));A.ok(has('Electricity\n$/kWh','kWh'));A.ok(has('80% travel at design','Travel'));A.ok(!has('Travel is credited up to five times','Travel'));A.ok(!has('scfm','cfm'));A.ok(!has('hp/TR','TR'));
 A.equal(new Set(Gl.GLOSSARY.map(g=>g.term)).size,Gl.GLOSSARY.length)});
test('milk products on ammonia: chilled and frozen loads by hand',()=>{
 near(one('comp','freeze',{f:'raw',m:10000,a:45,b:36}).tr,10000*.93*9/12000,.1);
 near(one('comp','freeze',{f:'raw',m:1000,a:41,b:21}).tr,1000*(9.3+126+4.6)/12000,.1);
 const Q=require('../app/equipment.js');Q.MILK.forEach(k=>A.ok(Q.FOOD[k],k))});
test('cooler and freezer rooms',()=>{
 near(E.airH(90,.5),38.6,1);near(E.airH(36,.85),12.6,2);
 const r=E.room(10000,0,36,90,'mid');near(r.V,200000,.01);near(r.shell,8000/30*54+10000/35*54+500*24,.1);near(r.ach,1,.01);near(r.inside,10000*4.912,.1);
 near(r.tr,(r.shell+r.air+r.inside)*1.15*1.2/12000,.01);
 const f=(...a)=>E.room(...a).tr;A.ok(f(10000,400000,36,90,'mid')>r.tr);near(f(10000,200000,36,90,'mid'),r.tr,.001);A.ok(f(10000,0,28,90,'hi')>f(10000,0,28,90,'lo'));for(let t=-40;t<60;t+=4)A.ok(f(10000,0,t,90,'mid')>f(10000,0,t+4,90,'mid'),t);
 near(one('comp','cool',{cf:0}).tr,r.tr,.01);A.ok(one('comp','cool',{cf:0,o:30}).e);A.ok(one('comp','cool',{cf:1000}).e)});
test('storage tank and glycol loop by hand',()=>{
 const D=(2*30000/7.4805/Math.PI)**(1/3),ar=2.5*Math.PI*D*D,q=E.tank('water',30000,null,36,8,90,'yes');
 near(q.gain,ar*.08*54,.1);near(q.agit,7633,.1);A.equal(q.pull,0);near(E.tank('water',30000,46,36,10,90,'yes').pull,30000*8.34,1);
 const g=E.glycol({gf:'pg30',gs:28,gr:38,gh:100,ge:65,gp:5},100);near(g.gpm,1200000/(8.0208*64.4*.908*10),.5);near(g.bhp,g.gpm*100*1.033/3960/.65,.5);near(g.tr,100+5+g.bhp*2544.4/12000,.1);
 near(one('comp','tank',{f:'water',a:null}).tr,q.tr,.1);A.ok(one('comp','tank',{a:30}).e);
 A.equal(Q.make('comp','chill').sc,'gly');A.equal(Q.make('comp','cool').sc,'nh3');A.equal(Q.migrate('comp',{eq:'chill',f:'raw',gpm:1,a:60,b:36,lvl:'hi',n:1,use:100}).sc,'nh3')});
test('glycol system by hand',()=>{
 const v={gf:'pg30',gs:28,gr:38,gh:100,ge:65,gp:5,th:22,U:450,over:0,nc:2,np:2,nsb:1,mat:'s40',len:600,vmax:8,dmax:3,dp:25,min:5,pct:30,loads:[{name:'a',tr:75,n:3},{name:'b',tr:25,n:1}]},r=E.glycolSys(v,100);
 near(r.tin,28+10*r.tr/100,.01);const l=(r.tin-28)/Math.log((r.tin-22)/6);near(r.area,r.tr*12000/450/l,.1);near(r.areaEach*2,r.area,.01);near(r.tank,r.gpm*5/.75,.1);near(r.bhpEach*2,r.bhp,.01);
 A.ok(r.main.v<=8&&r.main.dp<=3);near(r.head,(r.main.dp*6+25)*144/64.44,.3);near(r.branches[0].gpm*3+r.branches[1].gpm,r.gpm,.01);near(r.conc,(r.gpm*5+Math.PI/4*(r.main.id/12)**2*600*7.4805)*1.1*.3,.1)});
test('valve drop worked out from the system',()=>{
 const v={fluid:'water',temp:60,pe:5,hz:23.1,pl:8,el:10,sh:100/3,hd:120},d=E.valveDrop({...v,pm:'design'});
 near(d.dp,9,.1);near(d.lift,10,.3);near(d.pump,42,.3);near(d.ft,97,.5);
 const p=E.valveDrop({...v,pm:'pump'});near(p.dp,52-33,1);near(p.share,19/37*100,1);A.ok(E.valveDrop({...v,pm:'pump',hd:70}).err);near(E.valveDrop({...v,pm:'design',pl:0,el:1}).dp,5,.01)});
test('glycol main uses the size the person picks',()=>{const v={gf:'pg30',gs:28,gr:38,gh:100,ge:65,gp:5,th:22,U:450,over:0,nc:1,np:1,nsb:0,mat:'s40',len:600,vmax:8,dmax:3,dp:25,min:5,pct:30};
 const a=E.glycolSys({...v,size:'auto'},190),b=E.glycolSys({...v,size:'8'},190);A.equal(a.main.n,6);A.equal(b.main.n,8);A.equal(b.mainAuto.n,6);A.ok(b.head<a.head);A.equal(E.glycolSys({...v,size:'3'},190).main.ok,false)});
