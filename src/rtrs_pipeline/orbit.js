const O=D.orbit,op=O?.parcels||[],oBest=Math.max(0,op.findIndex(x=>x.delta_ndti!=null));
let oi=oBest;
const originLabel=r=>r.direct?(r.area_match?'Código e área':'Código citado'):(r.overlap?'Sobreposição':'Ponto candidato'),
oPicker=()=>select('imovel',op.map((r,i)=>[i,r.uid+' · '+r.place+' · '+(r.points||r.car.slice(-5))+' · '+num(r.area_ha)+' ha']),oi),
oJump=(r,label,k='orbital')=>'<button class="link" data-plot="'+op.indexOf(r)+'" data-next="'+k+'">'+label+' ↗</button>',
oDetails=r=>note('<b>'+originLabel(r)+'</b> · '+esc(r.car)+' · '+r.status+' · data cadastral '+r.created+' · '+f(r.area_ha,2)+' ha geométricos. '+(r.created>'2024-09-17'?'O registro é posterior às duas imagens. ':'')+'A geometria serve de recorte retrospectivo. Escopo e vigência da certificação permanecem em aberto.');
V.addEventListener('change',e=>{if(e.target.id==='imovel'){oi=+e.target.value;panels[current]()}});
V.addEventListener('click',e=>{const el=e.target.closest('[data-plot]');if(el){oi=+el.dataset.plot;go(el.dataset.next)}});
function cadastro(){
const r=op[oi],refs=O.documents.filter(d=>d.car===r.car),points=G.points.map((p,i)=>{let a=O.matches.filter(x=>x.coord===p.id);return [a[0].point,G.places[p.code],uniq(G.links.filter(l=>l.point===p.id).map(l=>l.year)).sort().join(', '),a[0].active,a[0].other,op.filter(q=>q.points.split(', ').includes(a[0].point)).map(q=>oJump(q,q.uid)).join(' ')||'—']});
output=op;
V.innerHTML=pageIntro('Do relatório ao perímetro rural','SICAR · Sorriso e Nova Mutum · referências textuais e coincidências espaciais são verificadas separadamente.')+
kpis([['Acervo',O.pdf_count,'PDFs distintos examinados'],['Menções diretas',uniq(O.documents.map(x=>x.car)).length,'códigos CAR distintos'],['Pontos',points.filter(x=>x[3]>0).length+' / '+points.length,'em ao menos um CAR ativo'],['Recortes',op.length,'versões de perímetro']])+
controls(oPicker()+link('orbital','Ver imagens')+link('cicatrizes','Fogo e desmatamento'))+
card('01 / Seleção',r.uid+' · '+r.place,oDetails(r)+(refs.length?table('Relatório|Página|Área citada (ha)|Área no CAR (ha)',refs.map(d=>[esc(d.pdf),d.page,f(d.doc_ha,4),f(r.declared,4)])):'<p>O ponto '+esc(r.points)+' está dentro deste polígono. Falta confirmação documental do código.</p>'))+
card('02 / Texto dos PDFs','Versões dos cadastros citados',table('CAR final|Data cadastral|Situação|Área declarada (ha)|Área coincide?|Imagens',op.filter(x=>x.direct).sort((a,b)=>a.car.localeCompare(b.car)||a.created.localeCompare(b.created)).map(x=>[x.car.slice(-6),x.created,x.status,f(x.declared,4),x.area_match?'Sim':'—',oJump(x,x.uid)]))+note('AT · ativo. CA · cancelado. RE · registro da camada histórica. A data cadastral sozinha não delimita a vigência. Várias versões podem retratar a mesma área.'))+
card('03 / Coordenadas','Conferência de pontos',table('Ponto|Município|Anos nos PDFs|Ativos|Pendentes ou suspensos|Recortes ativos',points)+note('Imóveis cancelados ficam fora da seleção espacial. Quando há mais de um ativo, mantemos as alternativas. A exportação desta guia reúne todas as versões selecionadas. '+link('mapa','Ver pontos de origem')));
}
function orbital(){
let r=op[oi],a=O.observations.filter(x=>x.uid===r.uid);
output=a.map(x=>({...x,...r}));
let panel=(i,key)=>card('Sentinel-2A · 21L'+r.tile,a[i].date.split('-').reverse().join('/'),'<div style="background:#0e2422;display:grid;place-items:center"><img style="width:100%;height:305px;object-fit:contain;image-rendering:pixelated" alt="Falsa cor e água no perímetro" src="data:image/png;base64,'+O.images[r.uid][key]+'"></div>'+note(pct(a[i].valid_pct)+' válidos · '+f(a[i].water_ha,2)+' ha de água detectada · NDVI terrestre '+f(a[i].ndvi,3)));
V.innerHTML=pageIntro('Água e vegetação em duas datas','Sentinel-2 L2A · grade comum de 20 m · Mato Grosso, estação seca de 2024.')+
controls(oPicker()+link('cadastro','Conferir CAR')+link('cicatrizes','Ver fogo'))+oDetails(r)+
(a.length?grid(panel(0,'jul'),panel(1,'sep'))+note('Falsa cor em infravermelho, vermelho e verde. Contorno amarelo, vegetação avermelhada, pixels excluídos em cinza, água detectada em azul e núcleo em azul escuro. Faixa externa de 500 m escurecida.')+
card('01 / Comparação espacial','Sinal óptico da água',table('Área|Água jul. (ha)|Água set. (ha)|Pixels comuns|Δ NDTI pareado', [['Dentro do CAR',...a.map(x=>f(x.water_ha,2)),r.paired_core,f(r.delta_ndti,4)],['Faixa externa de 500 m',...a.map(x=>f(x.outer_water_ha,2)),r.paired_outer,f(r.delta_outer,4)]])+note('Amostra mínima de 9 pixels interiores comuns. Traço indica sinal insuficiente. O NDTI compara vermelho e verde. Água, sedimentos, fumaça e atmosfera afetam a leitura. A faixa externa pode conter corpos de água sem ligação hidrológica com o imóvel.')):'<p>Perímetro sem cobertura integral numa única cena.</p>')+
card('02 / Recortes com sinal utilizável','Onde é possível comparar?',table('Versão|Município|Núcleo interno|Δ interno|Núcleo externo|Δ externo',op.filter(x=>x.delta_ndti!=null||x.delta_outer!=null).map(x=>[oJump(x,x.uid),x.place,x.paired_core,f(x.delta_ndti,4),x.paired_outer,f(x.delta_outer,4)]))+note('Sem calibração local, não é possível determinar turbidez em NTU, potabilidade, agrotóxicos ou fontes de poluição. Fonte das imagens modificadas · Copernicus Sentinel data 2024, Earth Search / AWS.'));
}
function cicatrizes(){
let r=op[oi],a=O.annual.filter(x=>x.uid===r.uid);
output=a.map(x=>({...x,car:r.car,aq30_intersection_ha:x.year===2024?r.aq30_ha:null}));
V.innerHTML=pageIntro('Fogo e supressão de vegetação','Interseções com cada versão do perímetro · fontes do INPE. Evite somar áreas de versões sobrepostas.')+
controls(oPicker()+link('orbital','Ver imagens')+link('cadastro','Conferir CAR'))+oDetails(r)+
kpis([['AQ30m · 2024',f(r.aq30_ha,2),'ha de cicatrizes mapeadas'],['Focos · 2024',num(a.find(x=>x.year===2024).fires),'detecções do satélite de referência'],['PRODES · 2024',f(a.find(x=>x.year===2024).prodes_ha,2),'ha de incremento'],['dNBR',f(r.dnbr,3),'mediana em '+f(r.paired_land_ha,1)+' ha de terra']])+
grid(card('01 / Mesmo recorte','Histórico anual',table('Ano|Focos|PRODES (ha)',a.map(x=>[x.year,x.fires,f(x.prodes_ha,4)]))+note('Ano PRODES e ano civil têm janelas distintas. Há dias sem registros nacionais de focos em 2022 e 2025.')),
card('02 / AQ30m · 2024','Recortes com cicatriz',table('Versão|Interseção (ha)|Data cadastral',op.filter(x=>x.aq30_ha).map(x=>[oJump(x,x.uid,'cicatrizes'),f(x.aq30_ha,2),x.created]))+note('União das cicatrizes disponíveis nas cenas selecionadas. A cobertura é parcial. Traço indica ausência de interseção nos arquivos disponíveis, sem comprovar ausência de fogo.')+'<p>O dNBR mede a mudança espectral entre julho e setembro. Seca, colheita e manejo também alteram o índice. Nenhum desses resultados modifica os escores RTRS.</p>'));
}
