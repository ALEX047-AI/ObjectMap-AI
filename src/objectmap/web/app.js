'use strict';
const $ = id => document.getElementById(id);
const NS = 'http://www.w3.org/2000/svg';
const state = {mapId:'demo', map:null, route:null, selected:null, editing:false, edgeFrom:null, dirty:false};
const svgElement = (tag, attrs={}, text=null) => {const el=document.createElementNS(NS,tag); for(const [key,value] of Object.entries(attrs)) el.setAttribute(key,String(value)); if(text!==null) el.textContent=text; return el;};
const request = async path => {const response=await fetch(path); if(!response.ok){let error;try{error=(await response.json()).detail;}catch{}throw new Error(error || `HTTP ${response.status}`);}return response.json();};
const points = () => state.map?.nodes || {};
const scale = () => {const values=Object.values(points());if(!values.length)return {x:v=>v,y:v=>v};const xs=values.map(p=>p.x),ys=values.map(p=>p.y);const minX=Math.min(...xs),maxX=Math.max(...xs),minY=Math.min(...ys),maxY=Math.max(...ys);const factor=Math.min(760/Math.max(1,maxX-minX),380/Math.max(1,maxY-minY),80);return {x:v=>80+(v-minX)*factor,y:v=>270+(v-(minY+maxY)/2)*factor};};
function draw(){const svg=$('map');svg.replaceChildren();const nodes=points(),convert=scale();const coord=id=>{const p=nodes[id];return p?[convert.x(p.x),convert.y(p.y)]:null;};
  for(let x=0;x<=900;x+=40)svg.append(svgElement('line',{x1:x,y1:0,x2:x,y2:540,stroke:'#e9eef5'}));for(let y=0;y<=540;y+=40)svg.append(svgElement('line',{x1:0,y1:y,x2:900,y2:y,stroke:'#e9eef5'}));
  for(const [a,b] of state.map?.edges || []){const p=coord(a),q=coord(b);if(p&&q)svg.append(svgElement('line',{x1:p[0],y1:p[1],x2:q[0],y2:q[1],stroke:'#b4c4d5','stroke-width':9,'stroke-linecap':'round'}));}
  const used=new Set();for(const cell of state.map?.cells || []){if(used.has(cell.access_node))continue;used.add(cell.access_node);const p=coord(cell.access_node);if(!p)continue;svg.append(svgElement('rect',{x:p[0]-34,y:p[1]-43,width:68,height:28,rx:4,fill:'#c9d7e8',stroke:'#8ba4c0'}));svg.append(svgElement('text',{x:p[0],y:p[1]-25,'text-anchor':'middle','font-size':12,fill:'#273f5a'},cell.rack));}
  if(state.route?.path?.length){const line=state.route.path.map(coord).filter(Boolean).map(p=>p.join(',')).join(' ');svg.append(svgElement('polyline',{points:line,fill:'none',stroke:'#1679d4','stroke-width':7,'stroke-linejoin':'round','stroke-linecap':'round'}));}
  for(const [id,p] of Object.entries(nodes)){const x=convert.x(p.x),y=convert.y(p.y),isStart=id===$('startSelect').value,isEnd=state.route?.path?.at(-1)===id;const circle=svgElement('circle',{cx:x,cy:y,r:isStart||isEnd?10:7,fill:isStart?'#27865e':isEnd?'#e87934':'#647f9a',stroke:'white','stroke-width':2,class:state.editing?'editing-node':''});circle.addEventListener('click',event=>{if(state.editing){event.stopPropagation();editNode(id);}});svg.append(circle);svg.append(svgElement('text',{x,y:y+23,'text-anchor':'middle','font-size':12,fill:'#364c64'},id));}
}
function showError(error){$('connection').textContent='Ошибка соединения';$('mapHint').textContent=error.message;}
async function loadMap(id){state.dirty=false;state.edgeFrom=null;state.mapId=id;state.map=await request(`/api/maps/${encodeURIComponent(id)}`);state.route=null;state.selected=null;const start=$('startSelect');start.replaceChildren();for(const name of Object.keys(points()))start.add(new Option(name,name));if(points().entrance)start.value='entrance';$('details').textContent='Выберите предмет из результатов поиска.';$('mapHint').textContent='Выберите товар, чтобы построить маршрут.';draw();await search();}
async function search(){if(!state.map)return;const q=$('query').value.trim();const items=q?(await request(`/api/maps/${encodeURIComponent(state.mapId)}/search?q=${encodeURIComponent(q)}`)).items:state.map.items;const box=$('results');box.replaceChildren();for(const item of items){const button=document.createElement('button');button.className='result'+(state.selected===item.sku?' active':'');button.type='button';button.textContent=item.name;const meta=document.createElement('small');meta.textContent=`${item.sku} · ячейка ${item.cell_id}`;button.append(meta);button.addEventListener('click',()=>locate(item.sku));box.append(button);}if(!items.length)box.textContent='Ничего не найдено';}
async function locate(sku){try{const route=await request(`/api/maps/${encodeURIComponent(state.mapId)}/locate/${encodeURIComponent(sku)}?start=${encodeURIComponent($('startSelect').value)}`);state.route=route;state.selected=sku;const box=$('details');box.replaceChildren();const title=document.createElement('strong');title.textContent=route.name;box.append(title);for(const value of [`Артикул: ${route.sku}`,`Адрес: ${route.address}`,`Ячейка: ${route.cell_id}`,`Длина маршрута: ${route.distance_m} м`,`Путь: ${route.path.join(' → ')}`]){const p=document.createElement('p');p.textContent=value;box.append(p);}$('mapHint').textContent=`Маршрут построен: ${route.distance_m} м. Конечная точка — доступ к ячейке ${route.cell_id}.`;draw();await search();}catch(error){state.route=null;draw();$('mapHint').textContent=error.message;}}
async function init(){try{const maps=(await request('/api/maps')).maps;const select=$('mapSelect');select.replaceChildren();for(const id of maps)select.add(new Option(id,id));if(!maps.length)throw new Error('Нет доступных карт');await loadMap(maps.includes('demo')?'demo':maps[0]);select.value=state.mapId;$('connection').textContent='API подключён';}catch(error){showError(error);}}
$('query').addEventListener('input',()=>search().catch(showError));$('mapSelect').addEventListener('change',event=>loadMap(event.target.value).catch(showError));$('startSelect').addEventListener('change',()=>state.selected?locate(state.selected):draw());$('reset').addEventListener('click',()=>{state.route=null;state.selected=null;$('mapHint').textContent='Маршрут сброшен.';$('details').textContent='Выберите предмет из результатов поиска.';draw();search().catch(showError);});init();

// Редактор карты: операции выполняются над копией данных в браузере до сохранения.
const editorHint = message => {$('editorHint').textContent=message;};
const markChanged = () => {state.dirty=true;state.route=null;state.selected=null;draw();editorHint('Есть несохранённые изменения. Нажмите «Сохранить карту».');};
const validId = value => /^[a-zA-Z0-9_-]{1,80}$/.test(value);
const nextId = prefix => {let i=1;while(state.map.nodes[`${prefix}_${i}`])i++;return `${prefix}_${i}`;};
function editNode(id){
  const tool=$('tool').value;
  if(tool==='edge'){
    if(!state.edgeFrom){state.edgeFrom=id;editorHint(`Выбрана точка ${id}. Нажмите вторую точку.`);return;}
    const from=state.edgeFrom;state.edgeFrom=null;
    if(from===id){editorHint('Нельзя соединить точку с самой собой.');return;}
    const p=state.map.nodes[from],q=state.map.nodes[id];
    if(p.x===q.x&&p.y===q.y){editorHint('Точки совпадают по координатам.');return;}
    if(state.map.edges.some(([a,b])=>(a===from&&b===id)||(a===id&&b===from))){editorHint('Соединение уже существует.');return;}
    state.map.edges.push([from,id]);markChanged();return;
  }
  if(tool==='delete'){
    if(state.map.cells.some(cell=>cell.access_node===id)){editorHint('Точка используется ячейкой. Сначала измените или удалите ячейку.');return;}
    delete state.map.nodes[id];state.map.edges=state.map.edges.filter(edge=>!edge.includes(id));markChanged();return;
  }
  if(tool==='rack'){
    const rack=$('rackName').value.trim(),cellId=$('cellId').value.trim();
    if(!validId(rack)||!validId(cellId)){editorHint('Укажите стеллаж и ID ячейки латиницей, цифрами, _ или -.');return;}
    if(state.map.cells.some(cell=>cell.id===cellId)){editorHint('Ячейка с таким ID уже существует.');return;}
    state.map.cells.push({id:cellId,rack,section:'S1',level:'L1',position:'C1',access_node:id});markChanged();return;
  }
  if(tool==='move'){state.edgeFrom=id;editorHint(`Выбрана точка ${id}. Нажмите новое место на карте.`);}
}
$('map').addEventListener('click',event=>{
  if(!state.editing||!state.map)return;
  const tool=$('tool').value;if(tool!=='node'&&tool!=='move')return;
  const svg=$('map'),rect=svg.getBoundingClientRect(),box=svg.viewBox.baseVal;
  const x=(event.clientX-rect.left)*box.width/rect.width+box.x;
  const y=(event.clientY-rect.top)*box.height/rect.height+box.y;
  const values=Object.values(state.map.nodes);
  const xs=values.map(p=>p.x),ys=values.map(p=>p.y);
  const minX=Math.min(...xs),maxX=Math.max(...xs),minY=Math.min(...ys),maxY=Math.max(...ys);
  const factor=Math.min(760/Math.max(1,maxX-minX),380/Math.max(1,maxY-minY),80);
  const point={x:Math.round(((x-80)/factor+minX)*100)/100,y:Math.round(((y-270)/factor+(minY+maxY)/2)*100)/100};
  if(tool==='move'){
    const id=state.edgeFrom;if(!id){editorHint('Сначала нажмите на перемещаемую точку.');return;}
    state.edgeFrom=null;
    if(Object.entries(state.map.nodes).some(([other,p])=>other!==id&&p.x===point.x&&p.y===point.y)){editorHint('В этой позиции уже есть точка.');return;}
    state.map.nodes[id]=point;markChanged();return;
  }
  const id=$('nodeId').value.trim()||nextId('node');
  if(!validId(id)||state.map.nodes[id]){editorHint('ID должен быть уникальным и содержать только латиницу, цифры, _ или -.');return;}
  if(values.some(p=>p.x===point.x&&p.y===point.y)){editorHint('Точка с такими координатами уже существует.');return;}
  state.map.nodes[id]=point;$('nodeId').value='';markChanged();
});
$('editToggle').addEventListener('click',()=>{state.editing=!state.editing;$('editor').hidden=!state.editing;$('editToggle').textContent=state.editing?'Закрыть редактор':'Редактор карты';state.edgeFrom=null;draw();});
$('tool').addEventListener('change',()=>{state.edgeFrom=null;editorHint('Выберите инструмент и работайте с точками на карте.');});
$('saveMap').addEventListener('click',async()=>{
  try{
    const response=await fetch(`/api/maps/${encodeURIComponent(state.mapId)}`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(state.map)});
    if(!response.ok){const error=await response.json();throw new Error(JSON.stringify(error.detail||error));}
    state.dirty=false;editorHint('Карта успешно сохранена в SQLite.');await loadMap(state.mapId);
  }catch(error){editorHint(`Ошибка сохранения: ${error.message}`);}
});
$('cloneMap').addEventListener('click',async()=>{
  const id=prompt('ID новой карты (латиница, цифры, _ или -):');if(id===null)return;
  if(!validId(id)){editorHint('Некорректный ID новой карты.');return;}
  if(state.dirty){editorHint('Сначала сохраните изменения текущей карты.');return;}
  try{
    const response=await fetch(`/api/maps/${encodeURIComponent(state.mapId)}/clone?new_id=${encodeURIComponent(id)}`,{method:'POST'});
    if(!response.ok){const error=await response.json();throw new Error(JSON.stringify(error.detail||error));}
    $('mapSelect').add(new Option(id,id));$('mapSelect').value=id;await loadMap(id);editorHint(`Создана копия карты ${id}.`);
  }catch(error){editorHint(`Ошибка создания копии: ${error.message}`);}
});
