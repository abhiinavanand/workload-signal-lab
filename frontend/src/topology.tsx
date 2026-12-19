import {apiFetch} from './lib/api'
import {useEffect, useMemo, useState} from 'react'
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query'
import {ReactFlow, ReactFlowProvider, useReactFlow, Background, Controls, MarkerType, type Node, type Edge} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import {Button} from './components/ui/button'
import {WorkloadHistory} from './prometheus'
import {errorMessage} from './integrations'
import {displayState, type MonitoringHook} from './monitoring'

type Pod = {name:string; ready:number; restarts:number; usage:{name:string;usage:{cpu:string;memory:string}}[]|null}
type ServiceNode = {id:string; name:string; namespace:string|null; kind:string; identity:string; x:number; y:number; available?:number; desired?:number; restarts?:number; pods?:Pod[]}
type Link = {caller:string; callee:string; count:number; first_observed:number; last_observed:number; errors:number; mean_latency_seconds:number|null; source:string}
type TopologyData = {state:string; nodes:ServiceNode[]; edges:Link[]; observed_traces:number; window_seconds?:number; diagnostic?:string|null; coverage?:{services_queried:number;services_available:number;trace_limit_per_service:number;infrastructure_services_excluded?:number;discovery_warnings:string[]}}
type TraceHealth = {endpoint:string|null; state:string; services:string[]}
async function call<T>(path:string, options?:RequestInit):Promise<T>{
 const r=await apiFetch('/api'+path,options)
 if(!r.ok){const body=await r.json().catch(()=>({}));throw new Error(errorMessage(body.detail))}
 return r.json()
}
export function TracingSettings(){
 const qc=useQueryClient()
 const [endpoint,setEndpoint]=useState('')
 const health=useQuery({queryKey:['tracing'],queryFn:()=>call<TraceHealth>('/tracing'),retry:false})
 const save=useMutation({mutationFn:()=>call<TraceHealth>('/tracing',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({endpoint})}),
 onSuccess:data=>{qc.setQueryData(['tracing'],data);qc.invalidateQueries({queryKey:['topology']})}})
 const remove=useMutation({mutationFn:()=>call('/tracing',{method:'DELETE'}),onSuccess:()=>{setEndpoint('');qc.invalidateQueries({queryKey:['tracing']});qc.invalidateQueries({queryKey:['topology']})}})
 return <section><h3>Tracing connection</h3><p>Status · {health.isPending?'Checking…':health.data?.state||'Unavailable'} {health.data?.endpoint}</p>
 <form className="filters" onSubmit={e=>{e.preventDefault();save.mutate()}}><input aria-label="Jaeger endpoint" placeholder="http://localhost:16686" value={endpoint} onChange={e=>setEndpoint(e.target.value)}/>
 <Button type="submit" disabled={!endpoint||save.isPending}>Validate and save</Button>
 {health.data?.endpoint&&<Button type="button" onClick={()=>remove.mutate()}>Disconnect</Button>}</form>
 {(health.error||save.error||remove.error)&&<p role="alert">{(health.error||save.error||remove.error)?.message}</p>}
 <p>Connect a trusted Jaeger Query API origin on the backend host allowlist.</p></section>
}
const date=(t:number)=>new Date(t*1000).toLocaleString()
function compactPositions(nodes:ServiceNode[], links:Link[]){
 const ids=new Set(nodes.map(n=>n.id))
 const incoming=new Map(nodes.map(n=>[n.id,0]))
 const outgoing=new Map(nodes.map(n=>[n.id,[] as string[]]))
 for(const e of links)if(ids.has(e.caller)&&ids.has(e.callee)&&e.caller!==e.callee){
  incoming.set(e.callee,(incoming.get(e.callee)||0)+1)
  outgoing.get(e.caller)!.push(e.callee)
 }
 const hasIncoming=new Set(links.filter(e=>ids.has(e.caller)&&ids.has(e.callee)).map(e=>e.callee))
 const sorted=nodes.map(n=>n.id).sort()
 const queue=sorted.filter(id=>incoming.get(id)===0)
 const levels=new Map<string,number>(queue.map(id=>[id,0]))
 const visited=new Set<string>()
 for(let index=0;index<queue.length;index++){
  const id=queue[index]; if(visited.has(id))continue
  visited.add(id)
  for(const next of outgoing.get(id)||[]){
   levels.set(next,Math.max(levels.get(next)||0,(levels.get(id)||0)+1))
   incoming.set(next,(incoming.get(next)||0)-1)
   if(incoming.get(next)===0)queue.push(next)
  }
 }
 // Cycles remain visible in a compact column.
 for(const id of sorted)if(!visited.has(id))levels.set(id,0)
 const groups=new Map<number,string[]>()
 for(const id of sorted){const level=levels.get(id)||0;const group=groups.get(level)||[];group.push(id);groups.set(level,group)}
 const positions=new Map<string,{x:number;y:number}>()
 for(const [level,group] of groups)group.forEach((id,i)=>{
  // Pack isolated nodes into a small grid.
  if(!outgoing.get(id)?.length&&!hasIncoming.has(id)){
   positions.set(id,{x:(i%3)*225,y:Math.floor(i/3)*90+Math.max(1,...groups.keys())*110+110})
  }else positions.set(id,{x:level*235,y:i*95})
 })
 return positions
}

function FitGraph({signature}:{signature:string}){
 const {fitView}=useReactFlow()
 useEffect(()=>{if(signature)void fitView({padding:0.2,maxZoom:1.15,duration:0})},[fitView,signature])
 return null
}

export function Topology({monitor}:{monitor?:MonitoringHook}){
 const [namespace,setNamespace]=useState(''),[selected,setSelected]=useState<string|null>(null)
 const [infrastructure,setInfrastructure]=useState(false),[expanded,setExpanded]=useState(false)
 useEffect(()=>{
  if(!expanded)return
  const close=(e:KeyboardEvent)=>{if(e.key==='Escape')setExpanded(false)}
  window.addEventListener('keydown',close);return ()=>window.removeEventListener('keydown',close)
 },[expanded])
 const query=useQuery({queryKey:['topology',infrastructure],
  queryFn:()=>call<TopologyData>('/topology'+(infrastructure?'?include_infrastructure=true':'')),
  retry:false,refetchInterval:60000})
 const d=query.data
 const namespaces=[...new Set(d?.nodes.map(n=>n.namespace).filter((n):n is string=>!!n)||[])].sort()
 const graph=useMemo(()=>{
  const included=new Set((d?.nodes||[]).filter(n=>!namespace||n.namespace===namespace).map(n=>n.id))
  const links=(d?.edges||[]).filter(e=>included.has(e.caller)||included.has(e.callee))
  links.forEach(e=>{included.add(e.caller);included.add(e.callee)})
  const linked=new Set(links.flatMap(e=>[e.caller,e.callee]))
  const visible=(d?.nodes||[]).filter(n=>included.has(n.id)&&(!links.length||linked.has(n.id)))
  const positions=compactPositions(visible,links)
  const open=(monitor?.data?.incidents||[]).filter(i=>i.status!=='Resolved')
  const nodes:Node[]=visible.map(n=>{
   const state=displayState(monitor?.data?.monitoring.snapshot[n.id],monitor?.data?.monitoring)
   const root=open.some(i=>i.payload.root===n.id)
   const affected=open.some(i=>i.payload.members.includes(n.id))
   return ({
   id:n.id,position:positions.get(n.id)||{x:0,y:0},selected:n.id===selected,
   data:{label:<div><strong>{n.name}</strong><div>{n.namespace||'Unresolved'} · {root?'Probable cause':affected?'Affected':state!=='Unknown'?state:n.identity==='unverified'?'Unverified':'Telemetry unknown'}</div></div>},
   style:{background:'#202923',color:'#e5e9e6',border:'2px solid '+(root?'#d38b7e':affected?'#c5aa73':n.identity==='unverified'?'#796d51':'#526b59'),borderRadius:7,width:175,fontSize:12}
  })})
  const paths=open.flatMap(i=>i.payload.candidates.flatMap(c=>c.paths||[]))
  const onPath=(a:string,b:string)=>paths.some(p=>p.some((v,index)=>v===a&&p[index+1]===b))
  const edges:Edge[]=links.map(e=>({id:e.caller+'-'+e.callee,source:e.caller,target:e.callee,
   markerEnd:{type:MarkerType.ArrowClosed,color:'#86b998'},style:{stroke:onPath(e.caller,e.callee)?'#c5aa73':'#86b998'}}))
  return {nodes,edges}
 },[d,namespace,selected,monitor?.data])
 const isolated=(d?.nodes||[]).filter(n=>(!namespace||n.namespace===namespace)&&
  !graph.nodes.some(v=>v.id===n.id))
 const node=d?.nodes.find(n=>n.id===selected)
 const related=d?.edges.filter(e=>e.caller===selected||e.callee===selected)||[]
 const name=(id:string)=>d?.nodes.find(n=>n.id===id)?.name||'Unresolved'
 const signature=graph.nodes.map(n=>n.id).join(',')+'|'+graph.edges.map(e=>e.id).join(',')
 return <><section><div className="section-heading"><div><h3>Service topology</h3>
 <p>Observed calls · last 15 minutes</p></div>
 <Button onClick={()=>void query.refetch()} disabled={query.isFetching}>Refresh</Button></div>
 {query.isPending&&<p>Loading trace observations…</p>}
 {query.error&&<p role="alert">{query.error.message}</p>}
 {d&&<><p>Trace coverage · {d.state} · {d.observed_traces} observed traces · {d.edges.length} edges</p>
 <small>Last successful query · {date(query.dataUpdatedAt/1000)}</small>
 {d.coverage&&<p>Queried {d.coverage.services_queried} / {d.coverage.services_available} trace services · up to {d.coverage.trace_limit_per_service} traces per service
 {d.coverage.infrastructure_services_excluded? ' · '+d.coverage.infrastructure_services_excluded+' infrastructure services hidden':''}</p>}
 {d.state!=='available'&&<p role="status">Topology is incomplete or unavailable. {d.diagnostic||'Check Jaeger and Kubernetes in Settings. Recent instrumented requests are required for dependency edges.'}</p>}
 {d.coverage?.discovery_warnings?.map(w=><p key={w}>Discovery limitation · {w}</p>)}
 <div className="filters"><select aria-label="Topology namespace" value={namespace} onChange={e=>{setNamespace(e.target.value);setSelected(null)}}>
 <option value="">All namespaces</option>{namespaces.map(n=><option key={n}>{n}</option>)}</select>
 <label className="check-label"><input type="checkbox" checked={infrastructure} onChange={e=>{setInfrastructure(e.target.checked);setSelected(null)}}/> Include observability infrastructure</label>
 {graph.edges.length>0&&<Button onClick={()=>setExpanded(!expanded)}>{expanded?'Exit fullscreen':'Fullscreen'}</Button>}</div>
 {graph.edges.length>0?<div className={expanded?'flow flow-expanded':'flow'} role="region" aria-label="Interactive service graph">
 {expanded&&<Button className="exit-fullscreen" onClick={()=>setExpanded(false)}>Exit fullscreen</Button>}
 <ReactFlowProvider><ReactFlow nodes={graph.nodes} edges={graph.edges} onlyRenderVisibleElements fitView fitViewOptions={{padding:0.2,maxZoom:1.15}}
 minZoom={0.15} onNodeClick={(_,n)=>setSelected(n.id)} nodesDraggable={false}>
 <FitGraph signature={signature}/><Background color="#354039"/><Controls showInteractive={false}/>
 </ReactFlow></ReactFlowProvider></div>:<div className="empty-panel">
 <strong>No dependency paths to display</strong><p>Only observed parent–child calls create edges. Idle services can have no recent traces.</p>
 {!!graph.nodes.length&&<div className="node-list">{graph.nodes.map(n=><Button key={n.id} onClick={()=>setSelected(n.id)}>{name(n.id)}</Button>)}</div>}</div>}
 {!!isolated.length&&<div><small>Other observed services</small><div className="node-list">
 {isolated.map(n=><Button key={n.id} onClick={()=>setSelected(n.id)}>{n.name}</Button>)}
 </div></div>}
 </>}
 </section>
 {node&&<section><h3>{node.name}</h3><p>{node.namespace||'Unknown namespace'} · {node.kind} · {node.identity}</p>
 {node.pods?.map(p=><p key={p.name}>{p.name} · {p.restarts} restarts · {p.usage?.map(u=>u.name+' '+u.usage.cpu+' CPU / '+u.usage.memory).join(', ')||'Resource metrics unavailable'}</p>)}
 <h3>Observed dependencies</h3>{!related.length&&<p>No recent paired calls.</p>}
 {related.map(e=><p key={e.caller+e.callee}>{name(e.caller)} → {name(e.callee)} · {e.count} observations · {e.errors} errors · {e.mean_latency_seconds===null?'Latency unavailable':(e.mean_latency_seconds*1000).toFixed(1)+' ms mean'} · Last {date(e.last_observed)} · {e.source}</p>)}</section>}
 {node?.identity==='verified_pod_uid'&&node.namespace&&<WorkloadHistory uid={node.id} namespace={node.namespace}/>}
 </>
}
