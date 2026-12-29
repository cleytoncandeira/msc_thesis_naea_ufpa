const G=D.geo, gLabels={native_ha:'Formações nativas · ha',planted_ha:'Soja plantada · ha',soy_map_ha:'Soja mapeada · ha',water_ha:'Água superficial · ha',harvest_ha:'Soja colhida · ha',tonnes:'Produção · t',kg_ha:'Rendimento · kg/ha',fires:'Focos registrados',prodes_ha:'Incremento PRODES · ha'};
let gi,gy,gk,gr;
function geoReset(){gi=0;gy=2024;gk='native_ha';gr=5}
geoReset();
const gName=i=>'P'+String(i+1).padStart(2,'0')+' · '+G.places[G.points[i].code],
gPick=()=>select('ponto',G.points.map((p,i)=>[i,gName(i)]),gi),
gYears=()=>select('periodo',arr(Array.from({length:9},(_,i)=>2017+i)),gy),
gWarn='Os focos do satélite de referência do INPE são detecções, sem medida de área queimada. Há dias sem registros nacionais em 2003, 2016, 2022 e 2025 nesta extração. PRODES usa ano de referência próprio. O incremento mapeado não determina ilegalidade.';
V.addEventListener('change',e=>{
let t=e.target;
switch(t.id){case 'ponto':gi=+t.value;break;case 'periodo':gy=+t.value;break;case 'variavel':gk=t.value;break;case 'raio':gr=+t.value;break;default:return}
panels[current]();
});
V.addEventListener('click',e=>{let b=e.target.closest('[data-point]');if(b){gi=+b.dataset.point;mapa()}});
function mapa(){
let p=G.points[gi],a=G.links.filter(r=>r.point===p.id),c=G.crosswalk.filter(r=>r.point===p.id).sort((u,v)=>u.year-v.year);
output=a;
let x=v=>197+(v+56)*147,y=v=>20-(v+11.7)*151;
let svg='<svg style="display:block;width:100%;max-height:405px" viewBox="0 0 420 420" role="img" aria-label="Pontos candidatos em Sorriso e Nova Mutum">'+Object.entries(G.boundaries).map(([k,b])=>'<polygon fill="'+(p.code===k?'#badbd0':'#e5eee8')+'" stroke="#668479" points="'+b.map(([u,v])=>x(u)+','+y(v)).join(' ')+'"/>').join('')+
'<g fill="#173c39" font-size="14"><text x="308" y="68">Sorriso</text><text x="6" y="324">Nova Mutum</text><text x="32" y="40">↑ N</text></g>'+
G.points.map((q,i)=>'<circle style="cursor:pointer" data-point="'+i+'" cx="'+x(q.lon)+'" cy="'+y(q.lat)+'" r="5" fill="#11695d" stroke="white"><title>'+gName(i)+'</title></circle>').join('')+
'<circle pointer-events="none" cx="'+x(p.lon)+'" cy="'+y(p.lat)+'" r="8" stroke="#813a17" fill="#ffae67"/></svg>';
V.innerHTML=pageIntro('Onde os relatórios situam as auditorias?','Coordenadas candidatas nos PDFs · malha IBGE 2022 · selecione um ponto no mapa ou na lista.')+
controls(gPick()+link('entorno','Analisar entorno')+link('municipios','Comparar municípios'))+
kpis([['Pontos',G.points.length,'pares distintos'],['Auditorias',uniq(G.links.map(r=>r.unit)).length,'com coordenada no recorte'],['Vínculos',G.crosswalk.length,'auditoria × ponto'],['Ocorrências',G.links.length,'por bloco, página e ponto']])+
grid(card('01 / Mato Grosso',gName(gi),svg+note('Laranja indica o ponto selecionado. Marcadores próximos podem se sobrepor.')),card('02 / Rastreabilidade','O que consta no documento','<p>'+esc(a[0].context)+' <b>'+esc(a[0].quote)+'</b></p>'+note(esc(a[0].pdf)+' · p. '+a[0].page)+table('Ano|Organização|C|NC|SE|NA',c.map(r=>[r.year,esc(aud.get(r.unit).name),r.C,r.NC,r.SE,r.NA]),'auditgeo')+note('Os 28 critérios pertencem à auditoria inteira. O ponto pode ser uma sede ou uma referência do grupo. Não atribua os resultados a uma fazenda.')))+
card('03 / Critérios selecionados','Leitura por auditoria',table('Ano|Organização|4.2 Fogo e resíduos|4.4 Conversão|4.5 Biodiversidade|5.1 Água|5.2 Matas ciliares',c.map(r=>[r.year,esc(aud.get(r.unit).name),...['4.2','4.4','4.5','5.1','5.2'].map(k=>r['audit_'+k])]))+note('C · cumprimento　 NC · não conformidade　 SE · sem evidência　 NA · não aplicável. Triagem documental sem validação independente.'))+
card('04 / Ocorrências','Fontes do ponto selecionado',table('Ano|PDF|Página|Coordenada citada',a.map(r=>[r.year,esc(r.pdf),r.page,esc(r.quote)])));
}
function municipios(){
output=G.annual;
let codes=Object.keys(G.places),mx=Math.max(...output.map(r=>r[gk]||0))*1.06;
let x=t=>90+31*(t-2000),y=v=>246-214*v/mx;
let chart='<svg viewBox="0 0 910 284" style="width:100%;min-width:610px" font-size="13" fill="#47655d">'+[0,.25,.5,.75,1].map(v=>'<path d="M87 '+y(v*mx)+'H875" stroke="#dfe8e2"/><text x="79" y="'+(y(v*mx)+4)+'" text-anchor="end">'+num(mx*v)+'</text>').join('')+[2000,2005,2010,2015,2020,2025].map(t=>'<text x="'+x(t)+'" y="270" text-anchor="middle">'+t+'</text>').join('');
codes.forEach((k,i)=>{let last='';for(let r of output.filter(t=>t.code===k)){let v=r[gk];if(v==null){last='';continue}let pos=x(r.year)+' '+y(v);if(last)chart+='<path d="M'+last+'L'+pos+'" stroke="'+colors[i]+'" stroke-width="2.5"/>';last=pos;chart+='<circle cx="'+x(r.year)+'" cy="'+y(v)+'" r="4" fill="'+colors[i]+'"><title>'+r.place+' · '+r.year+' · '+f(v,2)+'</title></circle>'}});
let t=output.filter(r=>r.code===codes[0]).reverse();
V.innerHTML=pageIntro('Dois municípios, duas trajetórias','2000–2025 · valores municipais. O traço indica dado fora da série ou indisponível.')+controls(select('variavel',Object.entries(gLabels),gk)+link('mapa','Voltar ao mapa'))+
card('01 / Histórico municipal',gLabels[gk],codes.map((k,i)=>legend(G.places[k],colors[i])).join('')+'<div class="wide" style="overflow:auto">'+chart+'</svg></div>'+note(gWarn))+
grid(card('02 / Série selecionada',gLabels[gk],table('Ano|'+codes.map(k=>G.places[k]).join('|'),t.map(r=>[r.year,...codes.map(k=>f(output.find(z=>z.year===r.year&&z.code===k)[gk],gk.endsWith('_ha')?2:0))]))),card('03 / Como ler','Fontes e escalas','<p><b>IBGE · PAM 5457</b>　Soja de 2000 a 2024. A área plantada declarada pode divergir da área mapeada por satélite.</p><p><b>MapBiomas</b>　Formações nativas são aproximadas pelos grupos 1 e 2. A classe 33 mede superfície de água, sem informar sua qualidade. A classe 39 identifica soja.</p><p><b>INPE</b>　Focos desde 2003 e PRODES Amazônia e Cerrado de 2017 a 2025, recortados pela malha de 2022. As demais fontes usam suas próprias referências municipais.</p>'+note('Projeto MapBiomas – Coleção 11 da Série Anual de Mapas de Cobertura e Uso da Terra do Brasil, acessado em 28/12/2026 através de https://brasil.mapbiomas.org/estatisticas/')));
}
function entorno(){
let p=G.points[gi],a=G.rings.filter(r=>r.point===p.id),yearsHere=uniq(G.links.filter(r=>r.point===p.id).map(r=>r.year));
output=a.map(r=>({...r,focos_100km2:10000*r.fires/r.ring_ha,prodes_pct:rate(r.prodes_ha,r.ring_ha),ano_auditoria:yearsHere.includes(r.year)}));
let compare=[1,5,10,25,50].map(k=>{let a=G.rings.filter(r=>r.outer===k);return [a[0].inner+'–'+k+' km',...['fires','prodes_ha'].map(key=>uniq(a.filter(r=>r[key]>0).map(r=>r.point)).length+' / '+G.points.length)]});
let now=output.filter(r=>r.year===gy),series=output.filter(r=>r.outer===gr),label=r=>r.inner+'–'+r.outer+' km',cols='|Focos|Por 100 km²|PRODES ha|% da faixa',vals=r=>[r.fires,f(r.focos_100km2,2),f(r.prodes_ha,2),f(r.prodes_pct,3)+'%'];
V.innerHTML=pageIntro('O que se observa no entorno?',gName(gi)+' · anos de auditoria com menção ao ponto: '+yearsHere.sort().join(', ')+'.')+controls(gPick()+gYears()+select('raio',now.map(r=>[r.outer,label(r)]),gr)+link('mapa','Ver fonte'))+
card('01 / Distância ao ponto','Cinco faixas em '+gy,table('Faixa|Área ha'+cols,now.map(r=>[label(r),num(r.ring_ha),...vals(r)]))+note('Cada faixa exclui o interior da anterior. Elas atravessam divisas. Evite somar pontos distintos, pois os entornos podem se sobrepor.'))+
grid(card('02 / Série por faixa',label(series[0]),table('Ano'+cols,series.map(r=>[(r.ano_auditoria?'● ':'')+r.year,...vals(r)]))+note('● Ano de auditoria. Os eventos do ano podem ser posteriores à visita.')),card('03 / Incremento em hectares','PRODES · '+label(series[0]),bars(series.map(r=>[String(r.year),r.prodes_ha])).replaceAll('width:NaN%','width:0%')+note('Barras arredondadas em hectares. A tabela mostra duas casas decimais.')))+card('04 / Todos os pontos · 2017–2025','Pontos com ao menos um registro na faixa',table('Faixa|Focos|PRODES',compare)+note('Painel fixo para todo o piloto. Faixas mais distantes têm área maior. O mesmo evento pode aparecer no entorno de vários pontos.'))+note(gWarn+' A proximidade não demonstra responsabilidade ou descumprimento.');
}
