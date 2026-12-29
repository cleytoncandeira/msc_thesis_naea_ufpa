const L=D.longitudinal, Lids=L?uniq(L.monthly.map(r=>r.uid)):[], cases=L?L.links.filter(r=>r.concordant):[];
let lid,caseId,limitHa,limitIou;
function longReset(){lid=Lids.includes('I27')?'I27':Lids[0];caseId=cases[0]?.point+'-'+cases[0]?.year;limitHa=2;limitIou=90}
longReset();
V.addEventListener('change',e=>{let v=e.target.value;switch(e.target.id){case 'recorte':lid=v;break;case 'cenario':caseId=v;break;case 'tolerancia':limitHa=+v;break;case 'minimo':limitIou=+v;break;default:return}panels[current]()});
V.addEventListener('click',e=>{const el=e.target.closest('[data-scope]');if(el){caseId=el.dataset.scope;go('mudancas')}});
function fundos(){
let pass=r=>r.concordant&&r.diff_pct<=limitHa&&r.group_iou>=limitIou,rows=L.links;
output=rows.map(r=>({...r,selected:pass(r)}));
V.innerHTML=pageIntro('Quais perímetros resistem à conferência?','Cada linha representa um ponto em um ano de auditoria. Os limites abaixo tornam a seleção original mais exigente. Nenhuma seleção altera a classificação documental.')+
controls(select('tolerancia',[[2,'Área até 2%'],[1,'Área até 1%'],[.5,'Área até 0,5%'],[.1,'Área até 0,1%']],limitHa)+select('minimo',[[90,'Sobreposição ≥ 90%'],[95,'Sobreposição ≥ 95%'],[99,'Sobreposição ≥ 99%'],[99.9,'Sobreposição ≥ 99,9%']],limitIou)+link('mudancas','Verificação ambiental'))+
kpis([['Pontos',G.points.length,'no piloto de MT'],['SIGEF',uniq(L.inventory.map(x=>x.point)).length,'com parcela sobre o ponto'],['Nome',uniq(L.inventory.filter(x=>x.name_hit).map(x=>x.point)).length,'com pista textual e espacial'],['Concordância',rows.filter(pass).length+' / '+rows.length,'combinações ponto e ano']])+
card('01 / Sensibilidade','Uma fazenda pode reunir várias parcelas',table('Ponto e ano|Relatório (ha)|CAR (ha)|Diferença|Parcela isolada|Parcelas|Conjunto|Seleção',cases.map(r=>['<button class="link" data-scope="'+r.point+'-'+r.year+'">'+r.point+' · '+r.year+' ↗</button>',f(r.area_hint,2),f(r.car_ha,2),f(r.diff_pct,3)+'%',pct(r.iou_pct),r.group_n,f(r.group_iou,3)+'%',pass(r)?'Incluído':'Fora do corte']))+note('Sobreposição = área de interseção dividida pela união. A triagem exige datas cadastrais anteriores ao ano, nome compatível, ponto dentro do conjunto e concordância de área. A vigência e o escopo certificado exigem confirmação.'))+
card('02 / Rastreabilidade','Todos os anos com coordenadas',table('Ponto|Ano|CAR anteriores|SIGEF no ponto|Nome anterior|Área citada (ha)|Diferença (%)|Conjunto (%)|Fonte',rows.map(r=>[r.point,r.year,r.n_car_pre,r.n_sigef,r.name_pre,f(r.area_hint,2),f(r.diff_pct,3),f(r.group_iou,3),esc(r.source)]))+note('O campo de área é candidato. Tabelas sem cabeçalho identificado ou com valores conflitantes ficam sem estimativa. O mesmo relatório pode citar vários pontos.'));
}
function mudancas(){
const r=cases.find(z=>z.point+'-'+z.year===caseId);
if(!r){V.innerHTML=note('Nenhum recorte passou na triagem.');return}
const hist=L.history.filter(h=>h.uid===caseId),a=L.checks.filter(z=>z.uid===caseId),events=L.events.filter(z=>z.uid===caseId),photos=L.photos.filter(z=>z.uid===caseId);
output=hist;
let compare=events.length?events.map(ev=>{
const parts=hist.filter(h=>h.year===ev.year);
return card('01 / PRODES · '+ev.year,'O resultado depende do limite usado',table('Recorte|Área ha|Interseção ha|Recuo de 30 m|Recuo de 100 m',parts.map(h=>[({CAR:'CAR histórico',SIGEF:'Parcelas SIGEF',atual:'CAR atual do ponto'})[h.layer],f(h.ha,2),f(h.prodes_ha,4),f(h.core30_ha,4),f(h.core100_ha,4)]))+note('Imagem de referência '+esc(ev.image_date)+' · '+esc(ev.biome)+' · FID '+ev.fid+'. O recuo exclui as bordas do imóvel. A data da cena não indica o dia da supressão.'))}).join(''):note('Sem interseção PRODES no recorte histórico nesta série.');
let pics='';
if(a.length){
const medianLocal=v=>{const z=v.filter(x=>x!=null).sort((a,b)=>a-b);return z.length?(z[Math.floor(z.length/2)]+z[Math.floor((z.length-1)/2)])/2:null};
let pivot=events[0].year;
let regional=[['Até '+(pivot-1),a.filter(x=>Number(x.date.slice(0,4))<pivot)],['Desde '+pivot,a.filter(x=>Number(x.date.slice(0,4))>=pivot)]].map(([name,list])=>{let v=list.filter(x=>x.difference!=null);return [name,v.length+' / '+list.length,f(medianLocal(v.map(x=>x.ndvi)),3),f(medianLocal(v.map(x=>x.ring)),3),f(medianLocal(v.map(x=>x.difference)),3),v.filter(x=>x.difference<0).length]});
let chosen=[2020,2021,2023,2025].map(y=>photos.find(x=>x.date.slice(0,6)===y+'07')).filter(Boolean);
pics=card('02 / Mudança no ano PRODES','Como o trecho se compara à vizinhança?',table('Período|Cenas válidas|NDVI dentro|NDVI fora|Diferença pareada|Abaixo do entorno',regional)+note('Medianas por período. A diferença é calculada em cada data antes da mediana. Esta verificação foi dirigida pelo achado PRODES e não identifica sua causa.'))+card('03 / Sentinel-2 · falsa cor','Mesma janela, mesmo contorno','<div class="grid">'+chosen.map(x=>'<div><img style="display:block;width:100%;max-width:480px" src="data:image/png;base64,'+x.png+'" alt="Sentinel-2 '+x.date+'"><b>'+x.date.slice(6)+'/07/'+x.date.slice(0,4)+'</b> · NDVI '+f(a.find(z=>z.date===x.date).ndvi,3)+'</div>').join('')+'</div>'+note('A linha amarela delimita a interseção PRODES com o CAR histórico. Vermelho indica forte resposta no infravermelho próximo. Cinza marca exclusões. Dados Copernicus Sentinel modificados.'))+
card('04 / Comparação local','NDVI na interseção e na vizinhança',table('Data|Válidos|NDVI dentro|Faixa de 50–200 m|Diferença',a.map(z=>[z.date.slice(6)+'/'+z.date.slice(4,6)+'/'+z.date.slice(0,4),pct(z.valid_pct),f(z.ndvi,3),f(z.ring,3),f(z.difference,3)]))+note('Medianas na mesma data. Mínimo de 90% de pixels válidos em cada região. A vizinhança dentro do CAR é uma referência descritiva e pode ter uso do solo diferente.'))}
V.innerHTML=pageIntro('Como muda a leitura ambiental?',esc(r.source)+' · Ponto '+r.point+' · ano '+r.year+'. A análise conserva os limites de referência ao longo da série.')+controls(select('cenario',cases.map(x=>[x.point+'-'+x.year,x.point+' · '+x.year]),caseId)+link('fundos','Rever seleção'))+compare+pics+
card('05 / CAR histórico','Focos e incremento anual',table('Ano|Focos|PRODES ha|AQ30m ha',hist.filter(x=>x.layer==='CAR').map(h=>[h.year,h.fires,f(h.prodes_ha,4),f(h.aq30_ha,3)]))+note('Focos são detecções. AQ30m cobre parcialmente 2024. Nenhuma interseção estabelece autoria, ilegalidade ou efeito da certificação.'));
}
function hidro(){
const a=L.monthly.filter(x=>x.uid===lid),yy=uniq(a.map(x=>x.year)),mm=[3,5,7,9,11],get=(y,m)=>a.find(z=>z.year===y&&z.month===m);
output=a;
const both=yy.filter(y=>[7,9].every(m=>get(y,m).accepted>0)),strict=both.filter(y=>[7,9].every(m=>get(y,m).accepted===2)),dec=yrs=>yrs.filter(y=>get(y,9).water_ha<get(y,7).water_ha).length;
let mx=Math.max(.01,...a.map(x=>x.water_ha||0));
let line=(y,m)=>{let r=get(y,m);return r.water_ha==null?'—':'<div style="background:rgba(21,126,149,'+(.04+.28*r.water_ha/mx)+');padding:6px">'+f(r.water_ha,2)+(r.accepted===1?' *':'')+'</div>'};
V.innerHTML=pageIntro('Quando muda a água detectada?','Triagem pela classe de água do Sentinel-2. Duas cenas por mês selecionado, de 2017 a 2025. A chuva vem da grade CHIRPS v3.')+
controls(select('recorte',Lids.map(u=>[u,u+' · '+(op.find(x=>x.uid===u)?.place||'CAR histórico')]),lid)+link('orbital','Ver imagens de 2024'))+
kpis([['Recorte',lid,'limite fixo'],['Meses úteis',a.filter(z=>z.accepted).length+' / '+a.length,'com uma ou duas cenas'],['Setembro menor',dec(both)+' / '+both.length,'em relação a julho'],['Corte estrito',dec(strict)+' / '+strict.length,'duas cenas nos dois meses']])+
card('01 / Superfície em hectares','Água identificada por classe espectral',table('Ano|Março|Maio|Julho|Setembro|Novembro',yy.map(y=>[y,...mm.map(m=>line(y,m))]))+note('Asterisco indica uma única cena válida. Traço indica cobertura insuficiente. Zero significa que a classe não identificou água. Uma cena só entra com 95% ou mais de pixels válidos no recorte.'))+
card('02 / Estação seca','Água e chuva antecedente',table('Ano|Julho ha|Setembro ha|Δ ha|Chuva jun.–ago. mm|Amplitude set. ha',yy.map(y=>{let j=get(y,7),s=get(y,9);return [y,f(j.water_ha,2),f(s.water_ha,2),both.includes(y)?f(s.water_ha-j.water_ha,2):'—',f(s.rain_prev,1),f(s.spread,2)]}))+note('Amplitude é a diferença absoluta entre as duas cenas aceitas. A chuva é ponderada pela área das células sobre o recorte. A grade de 0,05° não resolve diferenças finas. A classificação SCL desta guia é distinta da máscara SCL + MNDWI da guia orbital. A série não mede qualidade, volume ou vazão.'));
}
