let env_town='',env_zona='CAR',env_metric='ndvi',env_reg='';
const env_ex=D.expansion, env_ef=(v,p=1)=>v==null?'—':v.toLocaleString('pt-BR',{maximumFractionDigits:p});
function resetEnv(){env_town='';env_zona='CAR';env_metric='ndvi';env_reg=''}
function geoControls(extra=''){
 const cities=env_ex.table.filter(t=>t.year===2024&&(!env_reg||env_reg===t.uf)).sort((a,b)=>a.name.localeCompare(b.name));
 return controls(select('euf',[['','Todas as UFs'],...arr(uniq(env_ex.table.map(x=>x.uf)).sort())],env_reg)+select('etown',[['','Todos os municípios'],...cities.map(t=>[t.ibge,t.name+' · '+t.uf])],env_town)+extra);
}
V.addEventListener('change',e=>{
 const k=e.target.id,v=e.target.value;
 if(k==='euf'){env_reg=v;env_town=''}else if(k==='etown')env_town=v;else if(k==='ezone')env_zona=v;else if(k==='emetric')env_metric=v;else return;
 go(current)
});
const env_inGeo=r=>(!env_town||env_town===r.ibge)&&(!env_reg||env_reg===r.uf);
function ambiente(){
 output=env_ex.table.filter(env_inGeo);
 const ys=env_ex.annual.map(({year})=>{
 const t=output.filter(r=>r.year===year),sum=k=>t.reduce((s,v)=>s+v[k],0),rain=t.map(x=>x.rain_pct).sort((a,b)=>a-b);
 return {year,b:sum('burned'),h:sum('high'),s:sum('soy_burned'),p:sum('primary_loss'),l:sum('secondary_loss'),v:sum('regrowth'),rain:(rain[Math.floor(rain.length/2)]+rain[Math.floor((rain.length-1)/2)])/2}
 });
 const top=ys.reduce((a,b)=>a.b>b.b?a:b),t=output.filter(r=>r.year===2024);
 V.innerHTML=pageIntro('Como mudou o território?','2017–2025 · MapBiomas e CHIRPS. As áreas abrangem municípios inteiros. A chuva descreve os pontos dos relatórios.')+geoControls()+
 kpis([['Municípios',t.length,'Na seleção'],['Maior área queimada',top.year,env_ef(top.b,0)+' ha'],['Perda primária no pico',env_ef(top.p,0),'ha no ano de maior queima'],['Chuva no pico',env_ef(top.rain)+'%','Desvio da normal de 1991–2020']])+
 grid(card('01 / Fogo','Área queimada por ano · ha',bars(ys.map(r=>[r.year,Math.round(r.b)]))+note('A mesma área pode queimar em vários anos. A soma histórica não mede a superfície única atingida.')),card('02 / Cobertura','Fogo, vegetação e chuva',table('Ano|Fogo em soja¹|Alta a extrema|Perda primária|Perda secundária|Recuperação|Chuva',ys.map(r=>[r.year,...[r.s,r.h,r.p,r.l,r.v].map(v=>env_ef(v,0)),env_ef(r.rain)+'%']))+note('Áreas em hectares. ¹ Queima na classe soja. O desvio anual de chuva é a mediana dos desvios municipais, calculados pela mediana dos pontos.')))+
 card('03 / Escala local','Proximidade entre perda e água', '<p>Em todo o acervo, '+env_ex.near.CAR+' perímetros candidatos e '+env_ex.near['1 km']+' entornos de 1 km têm interseção PRODES de 2017–2025 a até 100 m do centro de algum pixel com água em 2024. A referência hídrica é fixa. Esse sinal orienta a conferência de campo e não delimita mata ciliar ou infração.</p>'+link('espectro','Ver índices desta seleção'))+
 note('O CSV inclui irrigação e vegetação secundária por município e ano. Célula vazia indica dado ausente. Os escores RTRS permanecem inalterados.');
}
function espectro(){
 const label={ndvi:'NDVI · vegetação',evi:'EVI · vegetação',ndmi:'NDMI · umidade',ndwi:'NDWI · água',mndwi:'MNDWI · água',nbr:'NBR · resposta espectral',ndti:'NDTI · turbidez relativa'};
 output=env_ex.areas.filter(x=>env_inGeo(x)&&x.zone===env_zona);
 const a=env_metric+'_early',b=env_metric+'_late',ok=output.filter(r=>r[a]!=null),n=output.length;
 const list=output.slice().sort((x,y)=>x.name.localeCompare(y.name));
 V.innerHTML=pageIntro('O que o satélite conseguiu observar?','MODIS Terra · 500 m nominais · 2024. Compare junho/julho e agosto/setembro nos mesmos pixels.')+geoControls(select('ezone',[['CAR','CAR candidato'],['ponto','Raio de 1 km'],['anel','Entorno de 2 a 5 km']],env_zona)+select('emetric',Object.entries(label),env_metric))+
 kpis([['Recortes',n,'Na seleção'],['Pares válidos',ok.length,n?env_ef(100*ok.length/n)+'%':'—'],['Municípios com pares',uniq(ok.map(x=>x.ibge)).length,'Pelo menos um recorte'],['Menos de 3 pixels',list.filter(x=>x.pixels<3).length,'Suporte espacial insuficiente']])+
 card('01 / Leitura',label[env_metric],note('O CAR exige pixels inteiros. Para os índices terrestres, pelo menos três pixels e metade do recorte devem ser válidos nas duas janelas. NDTI exige três pixels aquáticos persistentes e não mede contaminação. A diferença de NBR pode variar por safra e estação. Nenhum índice determina conformidade.')+table('Município|Recorte|Pixels|Pares|Início|Fim|Fim − início|dNBR¹',list.map(x=>[esc(x.name)+' · '+x.uf,esc(x.id),x.pixels,x.paired,env_ef(x[a],3),env_ef(x[b],3),env_ef(x[a]==null?null:x[b]-x[a],3),env_ef(x.dnbr,3)]))+note('¹ NBR inicial menos final, mediana por pixel. Traço indica observação insuficiente. O anel exclui os recortes conhecidos da amostra. A certificação das áreas vizinhas é desconhecida.'))+link('ambiente','Ver série municipal');
}
