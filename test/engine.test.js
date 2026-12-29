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
