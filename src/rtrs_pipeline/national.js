const BR=D.national;
let brState='*',brMode='all',brId='';
function resetBR(){brState='*';brMode='all';brId=''}
function brRows(){return BR.points.filter(p=>(brState==='*'||p.uf===brState)&&(brMode==='all'||(brMode==='explicit'?p.explicit:brMode==='strict'?p.explicit&&!p.uf_conflict:brMode==='prior'?p.prior_hits>0:!p.explicit)))}
function brTools(rows,detail){
 const ufs=uniq(BR.points.map(p=>p.uf)).sort();
 return controls(select('brState',[['*','Brasil'],...arr(ufs)],brState)+select('brMode',[['all','Todos os pontos'],['explicit','Sinais explícitos'],['strict','Explícitos sem conflito de UF'],['infer','Só inferidos'],['prior','Nome e parcela anterior']],brMode)+(detail?select('brId',rows.map(p=>[p.point,p.point+' · '+p.municipality+' / '+p.uf]),brId):link('brserie','Investigar um ponto')))
}
V.addEventListener('change',e=>{
 const id=e.target.id,v=e.target.value;
 if(id==='brState')brState=v;else if(id==='brMode')brMode=v;else if(id==='brId')brId=v;else return;
 panels[current]()
});
V.addEventListener('click',e=>{const b=e.target.closest('[data-br]');if(b){brId=b.dataset.br;go('brserie')}});
function brMap(rows){
 const xy=([x,y])=>[(x+75)*11.6,(6-y)*12];
 const paths=Object.entries(BR.outlines).map(([uf,polys])=>'<path fill="'+(brState===uf?'#c7dfd4':'#edece3')+'" stroke="#fff" stroke-width="1" d="'+polys.map(poly=>'M'+poly.map(p=>xy(p).map(x=>x.toFixed(1)).join(',')).join('L')+'Z').join('')+'"/>').join('');
 const pts=rows.map(p=>{let [x,y]=xy([p.lon,p.lat]);return '<circle data-br="'+p.point+'" style="cursor:pointer" cx="'+x+'" cy="'+y+'" r="3.2" stroke="white" stroke-width=".5" opacity=".82" fill="'+(p.explicit?'#007d6a':'#bb511c')+'"><title>'+esc(p.point+' · '+p.municipality+' / '+p.uf)+'</title></circle>'}).join('');
 return '<svg role="img" aria-label="Pontos documentais por UF" viewBox="0 0 500 490" style="width:100%;max-height:445px">'+paths+pts+'</svg>'+legend('Sinal explícito','#007d6a')+legend('Somente inferido','#bb511c')
}
function brasil(){
 const rows=brRows(),ids=new Set(rows.map(p=>p.point)),docs=BR.documents;
 const cnt=key=>new Set(rows.map(p=>p[key])).size;
 const split=uniq(rows.map(x=>x.uf)).map(uf=>{let a=rows.filter(p=>p.uf===uf);return [uf,a.length,new Set(a.map(z=>z.ibge)).size,a.filter(z=>z.explicit).length,a.filter(z=>z.parcels>0).length]}).sort((a,b)=>b[1]-a[1]);
 output=rows;
 V.innerHTML=pageIntro('Onde estão as coordenadas dos relatórios?','Acervo completo · '+docs.length+' PDFs, dos quais '+docs.filter(x=>x.points).length+' contêm ao menos um par localizado na malha IBGE 2024. Um ponto pode indicar uma sede, parcela ou outra referência. Pontos distintos podem pertencer à mesma unidade.')+
 brTools(rows,false)+kpis([['Pontos',rows.length,'seis casas decimais'],['Municípios',cnt('ibge'),cnt('uf')+' UFs'],['PDFs no filtro',new Set(BR.observations.filter(x=>ids.has(x.point)).map(x=>x.pdf)).size,'com localização'],['Até 100 m',rows.filter(x=>x.near100).length,'com outro ponto no acervo']])+
 grid(card('01 / Localização','Coordenadas candidatas',brMap(rows)+note('Clique em um ponto ou selecione pela tabela. Laranja indica inferência de hemisfério. A malha atual não recompõe limites históricos.')),card('02 / Cobertura por UF','Onde há parcela no SIGEF?',table('UF|Pontos|Municípios|Explícitos|Em parcela',split)+note('A consulta usa o código municipal da malha. Municípios sem registros na cópia SIGEF ficam sem avaliação. Nenhuma interseção confirma o perímetro certificado.')))+
 card('03 / Consulta','Abrir a série de um ponto',table('Ponto|Município|UF|PDFs|Sinal|Parcelas|Nome e data',rows.map(p=>['<button class="link" data-br="'+p.point+'">'+p.point+' ↗</button>',esc(p.municipality),p.uf,p.pdfs,p.uf_conflict?'Rever UF':p.explicit?'Explícito':'Inferido',p.sigef_base?p.parcels:'—',p.sigef_base?p.prior_hits:'—']))+note('Nome e data exige pista nominal, sinal explícito e aprovação anterior ao ano do bloco em alguma ocorrência. Ainda falta validar a área, a vigência e o escopo.'));
}
function brserie(){
 const rows=brRows();let p=rows.find(x=>x.point===brId)||rows[0];brId=p?.point||'';
 let top=pageIntro('O que aparece no entorno?','Selecione um ponto para conferir o trecho original e a série de 2017 a 2025.')+brTools(rows,true)+(D.landscape?link('limites','CAR, PRODES e água'):'');
 if(!p){output=[];V.innerHTML=top+note('Nenhum ponto neste filtro. Use Limpar.');return}
 const a=BR.annual.filter(x=>x.point===brId),obs=BR.observations.filter(x=>x.point===brId),hits=BR.sigef.filter(x=>x.point===brId);
 const inside=(BR.parcel_fires||[]).filter(x=>hits.some(h=>h.prior&&x.parcel===h.parcel));
 output=a.map(r=>({...p,...r,...Object.fromEntries(inside.filter(h=>h.year===r.year).map(h=>['parcela_'+h.parcel,h.inside]))}));
 V.innerHTML=top+card(p.point+' / '+p.uf,esc(p.municipality)+' · '+f(p.lat,6)+' / '+f(p.lon,6),note((p.explicit?'Há coordenada com sinais explícitos.':'Hemisfério inferido. Confira a página.')+' '+(p.uf_conflict?'Possível divergência de UF na origem. ':'')+(p.near100?'Há outro ponto a até 100 m. ':'')+'Os círculos são cumulativos e podem se sobrepor. Não some focos entre pontos.'))+
 grid(card('01 / INPE','Focos por distância',table('Ano|Até 1 km|Até 5 km|Dias com dados no Brasil',a.map(r=>[r.year,r.fire1,r.fire5,r.days_br]))+note('Satélite de referência. Zero significa nenhuma detecção na base disponível. Não mede área queimada nem autoria.')),card('02 / CHIRPS v3','Chuva anual estimada (mm)',bars(a.map(r=>[r.year,Math.round(r.rain_mm)]))+note('Soma mensal na célula de 0,05° que contém o ponto. Não representa uma medição na fazenda.')))+
 card('03 / Registro fundiário','Parcelas que contêm o ponto',!p.sigef_base?note('Sem registros do município na cópia consultada.'):hits.length?table('Nome cadastral|Aprovação|Área ha|Pista nominal|Anterior e explícita',hits.map(h=>[esc(h.title),esc(h.approved),f(h.ha,2),h.name_hit?'Sim':'—',h.prior?'Sim':'—'])):note('Nenhuma parcela encontrada neste recorte.'))+
 (inside.length?card('04 / Limite fixo','Focos dentro da parcela candidata',table('Ano|Parcela SIGEF|Focos internos',inside.map(h=>[h.year,esc(h.parcel),h.inside]))+note('O polígono consultado é fixo nos nove anos, inclusive antes de sua aprovação. Uma parcela pode reaparecer em outros pontos. A série não comprova domínio, área queimada ou infração.')):'')+
 card('05 / Evidências','Ocorrências no documento',table('PDF|Pág.|Ano do bloco|Organização candidata|Formato|Trecho',obs.map(r=>[esc(r.pdf),r.page,esc(r.year||'—'),esc(r.organization||'—'),esc(r.method),esc(r.context+' '+r.quote)]))+note('A organização é do bloco. A vinculação individual à fazenda exige conferência.'))
}
function brdocs(){
 let a=BR.documents;output=a;
 V.innerHTML=pageIntro('Quais documentos ficaram sem localização?','Inventário completo, incluindo relatórios sem coordenada aproveitável. A contagem de nomes usa linhas candidatas e pode incluir fragmentos e homônimos.')+controls(link('brasil','Ver o mapa'))+bars([['Com ponto explícito',a.filter(x=>x.explicit).length],['Só com ponto inferido',a.filter(x=>!x.explicit&&x.points).length],['Sem ponto localizado',a.filter(x=>!x.points).length]])+
 card('01 / Acervo','Cobertura por arquivo',table('PDF|Páginas|Nomes candidatos|Pontos|Explícitos|Pares rejeitados|Páginas com sinais residuais',[...a].sort((x,y)=>x.points-y.points).map(x=>[esc(x.pdf),x.pages,x.farm_labels,x.points,x.explicit,x.issues,x.pending_pages]))+note('Sinais residuais incluem possíveis falsos positivos. O pacote privado contém os excertos e as chaves de origem.'))
}
function limites(){
 const L=D.landscape,rows=brRows(),p=rows.find(x=>x.point===brId)||rows[0];
 brId=p?.point||'';
 const ids=new Set(rows.map(x=>x.point)),hits=L.car_points.filter(x=>ids.has(x.point)),cars=new Set(hits.map(x=>x.car)),pts=new Set(hits.map(x=>x.point));
 const top=pageIntro('O que muda com o limite escolhido?','Compare o entorno de 1 km com os perímetros candidatos. As interseções usam limites fixos. Não comprovam autoria, infração, vigência ou escopo certificado e não alteram os escores.')+brTools(rows,true);
 if(!p){output=[];V.innerHTML=top+note('Nenhum ponto neste filtro. Use Limpar.');return}
 const parcels=new Set(BR.sigef.filter(x=>ids.has(x.point)&&x.prior).map(x=>x.parcel));
 const counts=[['Raio de 1 km',ids],['CAR ativo',cars],['SIGEF com nome e data',parcels]].map(([label,set])=>{
   const years=L.annual.filter(x=>set.has(x.id)),n=f=>new Set(years.filter(f).map(x=>x.id)).size;
   return [label,set.size,n(x=>x.loss_ha>0),n(x=>x.interior_ha>0),n(x=>x.loss_ha>=1),n(x=>x.fires>0),L.water.filter(x=>set.has(x.id)&&(x.permanent_ha>0||x.seasonal_ha>0)).length]
 });
 const hs=hits.filter(h=>h.point===brId),keys=new Set([brId,...hs.map(x=>x.car),...BR.sigef.filter(x=>x.point===brId&&x.prior).map(x=>x.parcel)]);
 const w=new Map(L.water.filter(x=>keys.has(x.id)).map(x=>[x.id,x])),fmt=x=>x==null?'—':x.toLocaleString('pt-BR',{maximumFractionDigits:5});
 output=L.annual.filter(x=>keys.has(x.id)).map(x=>({...x,point:brId,...(x.year===2024?w.get(x.id):{})}));
 V.innerHTML=top+kpis([['Pontos no filtro',rows.length,'referências documentais'],['Dentro de CAR',pts.size,'um ou mais ativos'],['Sem CAR',rows.length-pts.size,'neste recorte cadastral'],['CAR distintos',cars.size,'sem repetir polígonos por código']])+
 card('01 / Universo filtrado','Quantos recortes têm sinal?',table('Limite|Total|PRODES|Interior|≥ 1 ha em um ano|Foco|Água 2024',counts)+note('Cada recorte conta uma vez por coluna. PRODES e focos do satélite de referência do INPE entre 2017 e 2025. Interior exclui 30 m da borda. Os recortes se sobrepõem, evite somar linhas.'))+
 card('02 / '+brId,esc(p.municipality)+' · '+p.uf+' · '+(p.explicit?'sinais explícitos':'hemisfério inferido')+(p.uf_conflict?' · conferir UF no documento':''),link('brserie','Conferir no PDF e ver chuva')+(hs.length?table('CAR ativo|Criação|Código no mesmo PDF|Interseção ÷ união com SIGEF',hs.map(h=>[esc(h.car),esc((h.created||'').slice(0,10)),esc(h.same_pdf||'Sem coincidência'),L.agreement.filter(x=>x.point===brId&&x.car===h.car).map(x=>fmt(x.iou*100)+'%').join(', ')||'—'])):note('Sem CAR ativo contendo o ponto no município.'))+note('A comparação geométrica usa apenas candidatos SIGEF com pista nominal e aprovação anterior ao ano de algum bloco. O mesmo PDF pode listar várias unidades.'))+
 card('03 / Água superficial','Meses com água detectada em 2024',table('Recorte|1 a 11 meses (ha)|12 meses (ha)|Sem dados (ha)',[...w.values()].map(x=>[esc(x.id),fmt(x.seasonal_ha),fmt(x.permanent_ha),fmt(x.masked_ha)]))+note('Source: EC JRC/Google · Global Surface Water v1.5. Área por centro de pixel. Zero pode incluir cursos estreitos não detectados. A série não mede qualidade da água.'))+
 card('04 / Série anual','Supressão mapeada e focos',table('Recorte|Ano|Área (ha)|PRODES (ha)|Interior (ha)|Focos',output.map(x=>[esc(x.id),x.year,fmt(x.ha),fmt(x.loss_ha),fmt(x.interior_ha),x.fires]))+note('A exportação usa o ponto selecionado. O ano PRODES segue o ciclo do produto. Focos não medem área queimada.'))+
 card('05 / Acervo completo','PDFs sem ponto utilizável no Brasil',table('Relatório|Pág.|Motivo|Referência',L.residual.map(x=>[esc(x.pdf),esc(x.page),esc(x.status),esc(x.anchor)]))+note('A referência orienta a conferência. Nenhum endereço foi substituído pelo centro do município.'))
}

function teamPanel(){
 const a=D.agents,v=a.validation,q=a.review.queue,rows=a.engineering.actions;
 const names={todos:'Todos os CAR candidatos',explicitos:'Ponto explícito sem conflito de UF',unicos:'Anterior e um só CAR por ponto'};
 const jobs={'insuficiente':'Evidência insuficiente','sem_pista_localizada':'Sem pista','somente_cruzada':'Só evidência cruzada','verificacao_tecnica':'Trecho não confirmado','tensao_a_conferir':'Evidências em tensão','vinculo_temporal':'Vigência','ressalva_a_conferir':'Ressalva','multiple':'Vários CAR por ponto','no_car':'Sem CAR','scope':'Escopo da auditoria','territorio':'Edição territorial'};
 output=rows.map(x=>({...x,groups:a.batches[x.group]||''}));
 V.innerHTML=pageIntro('O que ainda exige uma decisão?','A equipe local verifica a edição, pesquisa as fontes e agrupa exceções. As propostas ficam separadas das decisões científicas.')+
 controls('')+kpis([['Posições',v.positions,'auditoria × critério'],['Identidade',a.engineering.identity_pending,'registros a conferir'],['Escopo',q.length,'páginas a conferir'],['Chamadas a modelos',a.model_calls,'processamento local']])+
 card('01 / Validação e engenharia','Encaminhamentos',table('Motivo|Quantidade|Grupos de fontes|Regra aplicada',output.map(x=>[esc(jobs[x.group]||x.group),x.count,x.groups||'—',esc(x.action)]))+note('Os motivos de SE contam posições. As linhas territoriais contam pontos. As pendências de identidade podem compartilhar fontes.'))+
 card('02 / Pesquisa documental','Escopos sem confirmação',q.length?table('Relatório|Página|Eventos|Códigos com escopos divergentes',q.map(x=>[esc(x.pdf),esc(x.page),x.events,x.conflicting]))+note('Uma página reúne vários eventos. O uso do mesmo código em outros PDFs serve como pista, sem alterar a classificação.'):note('Nenhuma página com escopo desconhecido.'))+
 (a.execution?card('Pesquisa local','Relatos semelhantes em outros PDFs',note(a.execution.local_jobs+' tarefas locais, incluindo resultados recuperados do cache. O índice compara termos do mesmo indicador. Proximidade textual não confirma escopo.')+table('Indicador|Referências candidatas',a.analogies.map(x=>[esc(x.indicator),x.matches.map(y=>esc(y.pdf)+' · p. '+esc(y.page)+' · '+esc(y.scope)).join('<br>')||'Sem referência suficiente']))):'')+
 (a.exploration.available?card('03 / Exploração e inferência','Sensibilidade ao vínculo territorial',table('Filtro|CAR distintos|PRODES|Interior de 30 m|PRODES (%)',a.inference.environment.map(x=>[names[x.filter],x.n,x.prodes,x.inner,x.percent==null?'—':x.percent.toLocaleString('pt-BR')]))+note('Uma interseção em 2017–2025 é suficiente. O filtro é aplicado aos pontos antes de contar cada CAR uma vez. Os grupos se sobrepõem. Não há identificação causal nem atribuição de responsabilidade.')):note('Aguardando edição ambiental compatível.'))
}

let soyYear='2024',soyState='BR',soyFilter='points',soySort='tonnes',soyPage=0;
function resetSoja(){soyYear='2024';soyState='BR';soyFilter='points';soySort='tonnes';soyPage=0}
V.addEventListener('change',e=>{
 const k=e.target.id,t=e.target.value;
 if(k==='soyYear')soyYear=t;else if(k==='soyState')soyState=t;else if(k==='soyFilter')soyFilter=t;else if(k==='soySort')soySort=t;else return;
 soyPage=0;soja()
});
V.addEventListener('click',e=>{const b=e.target.closest('[data-soypage]');if(b){soyPage=Number(b.dataset.soypage);soja();V.querySelector('#soy-list').scrollIntoView()}});
function soja(){
 const B=D.brazil,Y=+soyYear,uf=soyState,m=soyFilter,rank=soySort;
 const all=B.summary,yr=all.filter(x=>x.year===Y),hist=all.filter(x=>x.uf===uf),s=yr.find(x=>x.uf===uf);
 const fmt=x=>x==null?'—':x.toLocaleString('pt-BR',{maximumFractionDigits:2}),pct=x=>x==null?'—':fmt(x)+'%';
 const field=m+'_pct',ind=m+'_n',prod=m+'_t';
 const selected=B.rows.filter(r=>r[B.columns.indexOf('year')]===Y&&(uf==='BR'||r[B.columns.indexOf('uf')]===uf)).map(r=>Object.fromEntries(B.columns.map((k,i)=>[k,r[i]])));
 const missing=selected.filter(x=>x.tonnes>0&&!x[m]).sort((a,b)=>b.tonnes-a.tonnes);
 output=selected.sort((a,b)=>(b[rank]??-1)-(a[rank]??-1));
 const sets=[['points','Acervo histórico'],['strict','Sinal explícito sem conflito de UF'],['same_year','Bloco do mesmo ano']];
 const filters=select('soyState',yr.map(x=>[x.uf,x.uf==='BR'?'Brasil':x.uf]),uf)+select('soyYear',arr(hist.map(x=>String(x.year))),soyYear)+select('soyFilter',sets,m)+select('soySort',[['tonnes','Produção'],['fires','Focos'],['polygons','Polígonos PRODES']],rank);
 const chart=hist.map(x=>'<div class="bar"><div class="line"><span>'+x.year+'</span><b>'+pct(x[field])+'</b></div><div class="track"><i style="width:'+(x[field]||0)+'%;background:'+(x.year===Y?'#b94b1b':'#187f72')+'"></i></div></div>').join('');
 const linkPage=(i,label)=>'<button data-soypage="'+i+'">'+label+'</button>';
 V.innerHTML=pageIntro('Onde o acervo alcança a soja brasileira?','PAM • IBGE e INPE · 2017–2024. Cada município entra uma vez por ano. O percentual mede toda a soja produzida nos municípios com ponto documental. A parcela certificada permanece desconhecida.')+
 controls(filters)+kpis([['Produção total',fmt(s.tonnes),'toneladas em '+uf],['Municípios produtores',fmt(s.producers),'produção positiva'],['Com ponto',s[ind],'entre os produtores'],['Participação',pct(s[field]),fmt(s[prod])+' toneladas nesses municípios']])+
 grid(card('01 / '+uf,'Participação na produção',chart+note('Escala de 0 a 100%. A presença histórica usa pontos de qualquer ano. O filtro anual usa apenas o ano do bloco associado ao ponto.')),card('02 / '+Y,'Maiores produtores sem ponto no filtro',missing.length?bars(missing.slice(0,8).map(x=>[x.name+' · '+x.uf,x.tonnes]))+note('Toneladas de soja. A falta de um ponto no acervo não indica ausência de certificação.') :note('Nenhum município produtor fora do recorte.'))) +
 card('03 / Sensibilidade','O que muda ao exigir coincidência temporal?',table('Filtro|Produtores com ponto|Toneladas|Fração da produção',sets.map(([k,n])=>[n,s[k+'_n'],fmt(s[k+'_t']),pct(s[k+'_pct'])]))+note('Os dois filtros históricos incluem todo o período. O filtro anual admite sinais inferidos e pode perder relatórios sem data.'))+
 card('04 / Brasil · '+Y,'Distribuição estadual',table('UF|Produtores|Com ponto|Soja (t)|Participação no estado|Focos|Polígonos PRODES',yr.filter(x=>x.uf!=='BR').sort((a,b)=>b.tonnes-a.tonnes).map(x=>[x.uf,x.producers,x[ind],fmt(x.tonnes),pct(x[field]),fmt(x.fires),fmt(x.polygons)]))+note('Focos do satélite de referência e polígonos da classe DESMATAMENTO em toda a UF. Cada polígono é contado pelo ponto interno. Não representam hectares, incêndios únicos ou responsabilidade do produtor.'))+
 '<div id="soy-list"></div>'+card('05 / Consulta municipal','Municípios de '+uf+' · '+Y, (soyPage?linkPage(soyPage-1,'Anterior'):'')+' '+(soyPage+1)+' / '+Math.ceil(output.length/50)+' '+((soyPage+1)*50<output.length?linkPage(soyPage+1,'Próxima'):'')+table('Município|UF|Ponto no filtro|Soja (t)|Colhida (ha)|Focos|Polígonos',output.slice(soyPage*50,soyPage*50+50).map(x=>[esc(x.name),x.uf,x[m]?'Sim':'—',fmt(x.tonnes),fmt(x.harvest_ha),fmt(x.fires),fmt(x.polygons)]))+note('Exportar CSV inclui todas as linhas da UF e do ano nos três filtros. Malha IBGE 2024 fixa. Traço na coluna de produção indica informação indisponível. A PAM pode usar limites distintos em anos anteriores.'))
}
