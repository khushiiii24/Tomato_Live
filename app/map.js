// OSRM routes are stored in Leaflet [latitude, longitude] order.
export const tracks=await fetch('/dashboard/tracks.json').then(r=>r.json())
export const shop=tracks[0].points[0]
export const destinations=tracks.filter((_,i)=>i%2===0).map(t=>t.points.at(-1))
export const geo=([lat,lng])=>({lat,lng})
export const project=p=>[p.lat,p.lng]
export const bike='<circle cx="5" cy="17" r="3"/><circle cx="19" cy="17" r="3"/><path d="M5 17l5-9h5l4 9M8 5h4m-2 3 4 9H5m9 0 4-12h-3"/>'
const kitchen='<path d="M4 11v10h16V11M2 10l3-7h14l3 7q-2.5 5-5 0-2.5 5-5 0-2.5 5-5 0M10 21v-6h4v6"/>'
const home='<path d="M2 11L12 3l10 8M5 10v11h14V10m-9 11v-7h4v7"/>'
export function closest(points,pt){
 let best=Infinity,idx=0
 points.forEach(([a,b],i)=>{const d=(a-pt[0])**2+(b-pt[1])**2;if(d<best){best=d;idx=i}})
 return idx
}
export const pathTo=target=>tracks[2*closest(destinations,target)].points
export function incoming(pt){
 for(let i=1;i<tracks.length;i+=2){
  const line=tracks[i].points,j=closest(line,pt)
  if(L.latLng(pt).distanceTo(line[j])<2)return line.slice(j)
 }
 return []
}
const map=L.map('city',{zoomControl:false,zoomSnap:.25,scrollWheelZoom:false}).setView(shop,14)
map.attributionControl.setPrefix(false)
const tiles=L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{
 maxZoom:19,attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> · OSRM'
}).addTo(map)
tiles.on('tileerror',()=>document.getElementById('mapNote').textContent='Map tiles unavailable · route only')
new ResizeObserver(()=>map.invalidateSize()).observe(document.getElementById('city'))
const markers=new Map(),route=L.layerGroup().addTo(map)
let focus,lastId,lastRoute
const fit=()=>{if(focus)map.fitBounds(focus,{padding:[42,42],maxZoom:16,animate:false})}
document.getElementById('plus').onclick=()=>map.zoomIn()
document.getElementById('minus').onclick=()=>map.zoomOut()
document.getElementById('reset').onclick=fit
function pin(pos,symbol,color,label,important=false){
 const html='<svg viewBox="0 0 24 24" fill="none" stroke="white" stroke-linecap="round" stroke-linejoin="round" stroke-width="2" style="background:'+color+'">'+symbol+'</svg>'
 return L.marker(pos,{title:label,icon:L.divIcon({html,className:'pin'+(important?' chosen':''),iconSize:[32,32]}),zIndexOffset:important?500:0}).bindTooltip(label)
}
function move(m,points,ms){
 cancelAnimationFrame(m.frame)
 const lengths=[0]
 for(let i=1;i<points.length;i++)lengths.push(lengths[i-1]+L.latLng(points[i-1]).distanceTo(points[i]))
 const t0=performance.now()
 function animate(now){
  const fraction=Math.min(1,(now-t0)/ms),d=lengths.at(-1)*fraction
  const j=lengths.findIndex(v=>v>d)
  if(j<1){m.setLatLng(points.at(-1));return}
  const f=(d-lengths[j-1])/(lengths[j]-lengths[j-1])
  m.setLatLng(points[j].map((v,k)=>v*f+points[j-1][k]*(1-f)))
  m.frame=requestAnimationFrame(animate)
 }
 m.frame=requestAnimationFrame(animate)
}
export function draw(feed,studio){
 const o=feed.order, active=o&&['READY','PICKED_UP'].includes(o.status)?o.rider:null
 const points=o&&studio?pathTo(project(o.dropoff)):[]
 const key=[o?.id,o?.status,active].join(':')
 if(key!==lastRoute){
  route.clearLayers();lastRoute=key
  if(o){
   const line=o.status==='READY'&&o.location&&studio?[...incoming(project(o.location)),...points]:points
   if(line.length){
    L.polyline(line,{color:'white',weight:8}).addTo(route)
    L.polyline(line,{color:'#e7492c',weight:5,dashArray:active?null:'7 7'}).addTo(route)
   }
   pin(project(o.pickup),kitchen,'#e5472e','Pickup').addTo(route)
   pin(project(o.dropoff),home,'#303d69','Drop-off').addTo(route)
   focus=L.latLngBounds([project(o.pickup),project(o.dropoff),...line])
  }else if(feed.riders.length)focus=L.latLngBounds(feed.riders.map(project))
  if(o?.id!==lastId||!o){fit();lastId=o?.id}
 }
 for(const [id,m] of markers)if(!feed.riders.some(r=>r.id===id)){
  cancelAnimationFrame(m.frame);m.remove();markers.delete(id)
 }
 for(const r of feed.riders){
  const pt=project(r),chosen=r.id===active||r.id===feed.offer?.rider
  let m=markers.get(r.id)
  if(!m){
   m=pin(pt,bike,'#00795f','Rider '+r.id.slice(0,6),chosen).addTo(map)
   markers.set(r.id,m);m.dest=pt
  }
  m.getElement()?.classList.toggle('chosen',chosen)
  m.setZIndexOffset(chosen?500:10)
  if(m.dest.join()==pt.join())continue
  let segment
  if(studio)for(const track of tracks){
   const a=closest(track.points,m.dest),b=closest(track.points,pt)
   if(b>a&&L.latLng(track.points[a]).distanceTo(m.dest)<1&&L.latLng(track.points[b]).distanceTo(pt)<1){
    segment=track.points.slice(a,b+1);break
   }
  }
  if(segment)move(m,segment,chosen?2100:4300)
  else{cancelAnimationFrame(m.frame);m.setLatLng(pt)}
  m.dest=pt
 }
}
