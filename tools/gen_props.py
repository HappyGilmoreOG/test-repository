from CoolProp.CoolProp import PropsSI as P, set_reference_state
import json
F='Ammonia'; set_reference_state(F,'ASHRAE')
K=lambda f:(f-32)/1.8+273.15
h0=2326.0; rho=16.018463; mu=0.0014881639 # Pa.s per lb/ft-s =1.488; cP=1e-3
sat=[]
for t in range(-60,141,5):
    T=K(t); g=lambda o,q:P(o,'T',T,'Q',q,F)
    sat.append([t,round(g('P',0)/6894.757,3),round(g('D',0)/rho,3),float('%.5g'%(g('D',1)/rho)),round(g('H',0)/h0,2),round(g('H',1)/h0,2),round(g('S',1)/4186.8,5),float('%.4g'%(g('V',0)*1e3)),float('%.4g'%(g('V',1)*1e3)),round(g('CPMASS',0)/4186.8,3)])
print(json.dumps(sat[:3]),sat[16],len(sat))
# vapor grid: pressures psia x temps -> h,s,v
ps=[5,7.5,10,15,20,30,40,50,60,80,100,125,150,175,200,225,250,300,350]
dT=[0,10,20,40,60,80,120,160,200,250,300]
grid=[]
for p in ps:
    pa=p*6894.757; ts=P('T','P',pa,'Q',1,F); row=[]
    for d in dT:
        a=('T',ts+d/1.8,'P',pa) if d else ('P',pa,'Q',1)
        row.append([round(P('H',*a,F)/h0,2),round(P('S',*a,F)/4186.8,5),float('%.5g'%(rho/P('D',*a,F)))])
    grid.append(row)
# steam sat
W='Water'; st=[]
for p in [5,10,14.696,20,25,30,40,50,60,70,80,90,100,115,125,140,150,165,175,200,215,250,265,300,350]:
    g=lambda o,q:P(o,'P',p*6894.757,'Q',q,W)
    st.append([p,round((g('T',0)-273.15)*1.8+32,2),round(g('H',0)/h0,2),round(g('H',1)/h0,2),float('%.5g'%(g('D',1)/rho)),float('%.4g'%(g('V',1)*1e3)),round(g('D',0)/rho,2)])
wa=[]
for t in range(35,301,15):
    a=('T',K(t),'P',7e5); wa.append([t,round(P('D',*a,W)/rho,2),round(P('C',*a,W)/4186.8,4),float('%.4g'%(P('V',*a,W)*1e3)),round(P('P','T',K(t),'Q',0,W)/6894.757,4)])
def inc(name,x,ts):
    o=[]
    for t in ts:
        a=('T',K(t),'P',5e5,f'INCOMP::{name}[{x}]'); o.append([t,round(P('D',*a)/rho,2),round(P('C',*a)/4186.8,4),float('%.4g'%(P('V',*a)*1e3))])
    return o
g={'pg30':inc('MPG',.30,[15,20,30,40,60,80,100,140,180]),'pg40':inc('MPG',.40,[0,10,20,30,40,60,80,100,140,180]),'pg50':inc('MPG',.50,[-20,-10,0,10,20,30,40,60,80,100,140,180]),'eg30':inc('MEG',.30,[10,20,30,40,60,80,100,140,180])}
J=lambda o:json.dumps(o,separators=(',',':'))
open('app/props.js','w').write('// Property tables generated from CoolProp (Helmholtz equations of state; glycols from its incompressible library). US units.\n// Regenerate with tools/gen_props.py.\nconst PROPS={\n// degF, psia, rhoL, rhoV lb/ft3, hf, hg Btu/lb, sg Btu/lb-R, muL, muV cP, cpL\nnh3:'+J(sat)+',\n// superheated ammonia: rows by psia, columns by degF superheat, cells [h, s, v ft3/lb]\nnh3p:'+J(ps)+',nh3d:'+J(dT)+',\nnh3v:'+J(grid)+',\n// psia, degF, hf, hg, rhoV, muV cP, rhoL\nsteam:'+J(st)+',\n// degF, rho lb/ft3, cp, mu cP, (vapor pressure psia)\nwater:'+J(wa)+',\n'+',\n'.join(k+':'+J(v) for k,v in g.items())+'\n};\nif(typeof module!=="undefined")module.exports=PROPS;\n')
