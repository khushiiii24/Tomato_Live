import {geo,tracks,destinations,pathTo,draw,bike,project,closest} from './map.js'
const $=id=>document.getElementById(id)
let lastInteraction=Date.now()
for(const event of ['pointerdown','keydown','visibilitychange'])document.addEventListener(event,()=>{lastInteraction=Date.now()})
const paused=()=>document.hidden||(cloudDemo&&!auto&&Date.now()-lastInteraction>120000)
let cloudDemo=false,studio=false,admin='',actors,feed,selected='',busy=false,auto=false,refreshSeq=0
const closed=o=>['DELIVERED','CANCELLED'].includes(o.status)
const short=id=>'#'+id.slice(0,6).toUpperCase()
const money=o=>'₹'+o.total/100
const time=t=>new Date(t).toLocaleTimeString('en-GB',{hour12:false})
const label=o=>({PLACED:o.paid?'Paid':'Awaiting payment',ACCEPTED:'Preparing',READY:o.rider?'Assigned':'Ready',PICKED_UP:'In transit',DELIVERED:'Delivered',CANCELLED:'Cancelled'})[o.status]
const pill=o=>`<span class="pill ${closed(o)?o.status==='DELIVERED'?'':'off':o.rider?'blue':'wait'}">${label(o)}</span>`
const targetName=o=>studio?['Commercial Street area','Richmond Town area','Gandhi Nagar area'][closest(destinations,project(o.dropoff))]:'Customer'
const paths=['<path d="M4 7l8-4 8 4v11l-8 4-8-4zM4 7l8 4 8-4m-8 4v11M8 5l8 4"/>',bike,'<path d="M2 5h12v12H8M2 17h2m10-9h4l4 5v4h-2m-4 0h-2M2 9h7m-7 4h4"/><circle cx="6" cy="17" r="2"/><circle cx="18" cy="17" r="2"/>','<circle cx="12" cy="12" r="9"/><path d="M8 12l3 3 6-6"/>']
const palette=[['#fff0e8','#de4c2b'],['#e5f6ef','#10785f'],['#e9efff','#3c62c9'],['#efeafd','#7654bf']]
function showError(e){$('notice').hidden=false;$('notice').textContent=e.message||String(e)}
async function api(url,token,body,key){
 const headers={}
 if(token)headers.Authorization='Bearer '+token
 if(key)headers['Idempotency-Key']=key
 if(body)headers['Content-Type']='application/json'
 const res=await fetch(url,{headers,method:body?'POST':'GET',body:body?JSON.stringify(body):undefined,cache:'no-store'})
 const d=await res.json()
 if(!res.ok)throw Error(d.error?.message||d.detail||'Request failed')
 return d
}
const displayRider=id=>studio?'Rider '+(actors.riders.findIndex(r=>r.id===id)+1):short(id)
function rows(){
 const list=feed.orders.filter(o=>$('filter').value==='all'||closed(o)===($('filter').value==='closed'))
 $('count').textContent='('+list.length+')'
 const markup=list.map(o=>`<button class="row ${o.id===selected?'selected':''}" data-id="${o.id}">${short(o.id)} <span class="sub">${o.rider?displayRider(o.rider):'Unassigned'}</span>${money(o)} ${pill(o)}</button>`).join('')||'<p class="empty">No orders in this view</p>'
 if($('rows').innerHTML!==markup)$('rows').innerHTML=markup
}
function render(){
 const {order:o,riders,orders,events,offer}=feed
 const cards=[['Open orders',orders.filter(x=>!closed(x)).length],['Riders online',riders.length],['In transit',orders.filter(x=>x.status==='PICKED_UP').length],['Delivered',orders.filter(x=>x.status==='DELIVERED').length]]
 $('metrics').innerHTML=cards.map(([name,n],i)=>`<article class="metric"><span class="tile" style="--bg:${palette[i][0]};--fg:${palette[i][1]}"><svg viewBox="0 0 24 24" width="23" height="23" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round">${paths[i]}</svg></span><div><span class="sub">${name}</span><b>${n}</b></div></article>`).join('')
 $('connection').textContent='Live'
 $('subtitle').textContent=(studio?'Bengaluru · Simulation':'Dispatch operations')+' · Updated '+time(Date.now())
 if(!$('mapNote').textContent.includes('unavailable'))$('mapNote').textContent=studio?'Road simulation · OSRM':'Live positions'
 draw(feed,studio);rows()
 $('auto').textContent=auto?'Ⅱ Pause demo':'▷ Run demo'
 $('new').disabled=busy||auto
 $('help').hidden=!studio||!o
 $('actions').hidden=!studio
 $('step').disabled=busy||auto
 $('cancel').hidden=!o||closed(o)||o.status==='PICKED_UP'||auto
 $('cancel').disabled=busy
 $('badge').innerHTML=o?pill(o):''
 if(!o){
  $('detail').innerHTML='<div class="empty">Select an order to view its timeline.</div>'
  $('step').textContent='Create first order'
  return
 }
 const steps=[['Order placed',events[0]],['Payment verified',events.find(e=>e.paid)],['Restaurant accepted',events.find(e=>e.status==='ACCEPTED')],['Food ready',events.find(e=>e.status==='READY')],['Rider assigned',events.find(e=>e.rider)],['Picked up',events.find(e=>e.status==='PICKED_UP')],['Delivered',events.find(e=>e.status==='DELIVERED')]]
 if(o.status==='CANCELLED'){
  const done=steps.filter(t=>t[1]);steps.splice(0,steps.length,...done,['Cancelled',events.at(-1)])
 }
 const pending=steps.findIndex(s=>!s[1])
 const rider=o.rider?displayRider(o.rider):offer?'Offered to '+displayRider(offer.rider):'Unassigned'
 $('detail').innerHTML=`<div class="total"><h3 title="${o.id}">${short(o.id)}</h3><h3>${money(o)}</h3></div>
 <div class="meta"><span>${rider}</span><span>${o.stale?'GPS offline':o.eta_minutes===0?'At drop-off':o.eta_minutes?(o.remaining_meters!=null?(o.remaining_meters/1000).toFixed(2)+' km · ':'')+'ETA '+o.eta_minutes+' min':o.paid?'Paid':'Unpaid'}</span></div>
 <div class="trip"><div><i></i>${studio?'Tomato Kitchen':'Restaurant'}</div><div><i></i>${targetName(o)}</div></div>
 <div class="timeline">${steps.map(([t,e],i)=>`<div class="line ${e?'done':pending===i?'next':''}"><i>${e?'✓':pending===i?'•':''}</i><b>${t}</b><time>${e?time(e.at):'—'}</time></div>`).join('')}</div>`
 $('step').textContent=next(o)
 $('step').disabled=busy||auto||next(o)==='Finding rider…'
}
function next(o){
 if(!o||closed(o))return 'New order'
 if(!o.paid)return 'Simulate payment · '+money(o)
 if(o.status==='PLACED')return 'Accept at restaurant'
 if(o.status==='ACCEPTED')return 'Mark food ready'
 if(!o.rider)return feed.offer?'Accept offer · '+displayRider(feed.offer.rider):'Finding rider…'
 if(o.status==='READY')return 'Confirm pickup'
 return progress(o)<1?'Move rider closer':'Mark delivered'
}
const signal=o=>JSON.stringify([o?.id,o?.status,o?.paid,o?.rider,o?.stale,o?.eta_minutes,o?.remaining_meters])
async function refresh(){
 const seq=++refreshSeq
 const data=await api((cloudDemo?'/demo/feed':studio?'/studio/feed':'/api/admin/dispatch')+(selected?'?oid='+selected:''),admin)
 if(seq!==refreshSeq)return
 if(signal(feed?.order)!==signal(data.order)&&!$('ask').hasAttribute('aria-busy'))$('answer').textContent=''
 feed=data
 selected=data.order?.id||''
 if(studio&&actors?.first){
  sessionStorage.setItem(storageKey,JSON.stringify({selected,first:actors.first}))
  for(const r of actors.riders){
   const live=data.riders.find(x=>x.id===r.id)
   if(live){
    r.active=live.active
    r.reserved=live.reserved
    if(r.active)r.pos={lat:live.lat,lng:live.lng}
   }
  }
 }
 render()
}
function choose(id){
 selected=id;$('answer').textContent='';$('notice').hidden=true
}
function setAuto(v){auto=v;if(feed)render()}
async function act(fn){
 if(busy)return
 busy=true;$('notice').hidden=true
 try{if(feed)render();await fn();await refresh()}
 catch(e){auto=false;showError(e)}
 finally{busy=false;if(feed)render()}
}
const riderFor=id=>actors.riders.find(r=>r.id===id)
const ping=(r,pos)=>api('/api/riders/'+r.id+'/location',r.token,pos)
const starts=[.86,.34,.51,.22,.69]
async function heartbeat(){
 if(busy||paused())return
 await Promise.all(actors.riders.map((r,i)=>{
  let line=tracks[r.leg].points
  if(!r.active&&!r.reserved){
    if(r.index>=line.length-1){
      r.leg=r.leg%2?r.leg-1:r.leg+1
      line=tracks[r.leg].points;r.index=0
    }
    r.index=Math.min(line.length-1,r.index+2)
    r.pos=geo(line[r.index])
  }
  const pos=r.pos||geo(line[r.index])
  r.pos=pos
  return ping(r,pos)
 }))
}
async function create(){
 const order=await api('/api/orders',actors.customers[0].token,{restaurant_id:actors.restaurants[0].id,items:[{item_id:$('item').value,quantity:Number($('quantity').value)}],dropoff:geo(destinations[Number($('destination').value)])},crypto.randomUUID())
 choose(order.id)
}
function progress(o){
 if(!o.location)return 0
 const path=pathTo(project(o.dropoff)),[x,y]=project(o.location)
 const distances=path.map(([a,b])=>Math.hypot(x-a,y-b))
 return distances.indexOf(Math.min(...distances))/(path.length-1)
}
const status=(o,state,actor)=>api('/api/orders/'+o.id+'/status',actor.token,{status:state})
async function advance(){
 const o=feed.order,c=actors.customers[0],s=actors.restaurants[0]
 if(!o||closed(o))return create()
 if(!o.paid)return api((cloudDemo?'/demo/pay/':'/studio/pay/')+o.id,c.token,{})
 if(o.status==='PLACED')return status(o,'ACCEPTED',s)
 if(o.status==='ACCEPTED')return status(o,'READY',s)
 if(!o.rider){
  const f=feed.offer
  if(!f)return
  const r=riderFor(f.rider)
  await api('/api/riders/'+r.id+'/offers/'+f.id+'/accept',r.token,{})
  r.active++
  return
 }
 const r=riderFor(o.rider)
 if(o.status==='READY'){
  r.pos=o.pickup;await ping(r,r.pos)
  return status(o,'PICKED_UP',r)
 }
 if(progress(o)<1){
  const path=pathTo(project(o.dropoff)),idx=Math.min(path.length-1,Math.round(progress(o)*(path.length-1))+Math.ceil((path.length-1)/5))
  r.pos=geo(path[idx]);await ping(r,r.pos)
 }else{
  await status(o,'DELIVERED',r);r.active--;r.leg=closest(destinations,project(o.dropoff))*2+1;r.index=0;auto=false
 }
}
$('step').onclick=()=>!feed.order||closed(feed.order)?$('modal').showModal():act(advance)
$('new').onclick=()=>$('modal').showModal()
$('close').onclick=()=>$('modal').close()
$('builder').onsubmit=e=>{e.preventDefault();$('modal').close();act(create)}
$('auto').onclick=()=>{setAuto(!auto);if(auto)act(advance)}
$('cancel').onclick=()=>act(async()=>{
 const o=feed.order
 await status(o,'CANCELLED',actors.restaurants[0])
 if(o.rider)riderFor(o.rider).active--
})
$('filter').onchange=rows
$('rows').onclick=e=>{
 const id=e.target.closest('button')?.dataset.id
 if(!id||busy)return
 setAuto(false);choose(id);refresh().catch(showError)
}
let questionId=0
async function ask(question){
 const current=++questionId
 const id=selected
 $('ask').setAttribute('aria-busy','true')
 $('answer').textContent='Checking the order…'
 try{
  const data=await api('/api/support/ask',actors.customers[0].token,{order_id:id,question})
  if(current!==questionId||id!==selected)return
  $('model').textContent=data.model||'Local fallback'
  $('answer').textContent=signal(data.order)===signal(feed.order)?data.answer:'The order changed. Ask again for the latest update.'
 }catch(error){showError(error);$('answer').textContent=''}
 finally{if(current===questionId)$('ask').removeAttribute('aria-busy')}
}
document.querySelector('.questions').onclick=e=>{if(e.target.tagName==='BUTTON')ask(e.target.textContent)}
$('ask').onsubmit=e=>{e.preventDefault();const input=$('ask').querySelector('input');if(input.value.trim())ask(input.value.trim());input.value=''}
$('login').onsubmit=async e=>{
 e.preventDefault();admin=$('login').querySelector('input').value.trim()
 try{await refresh();$('login').hidden=true;$('notice').hidden=true}
 catch(err){admin='';showError(err)}
}
const storageKey='tomato:synthetic-session'
async function init(){
 const check=await fetch('/studio/feed',{cache:'no-store'})
 studio=check.ok
 if(!studio && !location.search.includes('admin')){
  const start=await fetch('/demo/start',{method:'POST',cache:'no-store'})
  if(start.ok){
   actors=await start.json()
   admin=actors.customers[0].token
   cloudDemo=studio=true
  }else if(start.status!==404)throw Error('Demo unavailable. Please retry in a minute.')
 }
 if(!studio){$('login').hidden=false;$('connection').textContent='Sign in';return}
 const saved=JSON.parse(sessionStorage.getItem(storageKey)||'null')
 const existing=cloudDemo?{orders:[]}:await check.json()
 if(!cloudDemo)actors=await api('/studio/start',null,{})
 actors.riders.forEach((r,i)=>{
  r.active=0;r.leg=2*(i%3)+1
  r.index=Math.floor(starts[i]*tracks[r.leg].points.length)
 })
 if(!existing.orders.length){
  await heartbeat()
  await create()
  actors.first=selected
 }else{
  actors.first=existing.orders.at(-1).id
  selected=existing.orders.some(o=>o.id===saved?.selected)?saved.selected:existing.orders[0].id
  await refresh()
  await heartbeat()
 }
 $('controls').hidden=false
 await refresh()
 setInterval(()=>heartbeat().catch(showError),5000)
 setInterval(()=>{if(auto&&!busy)act(advance)},3500)
}
setInterval(()=>{
 if(!paused()&&(studio||admin)&&!busy&&(!studio||actors?.first))refresh().catch(e=>{$('connection').textContent='Offline';showError(e)})
},1800)
init().catch(showError)

