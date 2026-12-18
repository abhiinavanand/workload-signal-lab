import {useMemo, useState} from 'react'
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query'
import {ReactFlow, Background, Controls, MarkerType, type Node, type Edge} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import {Button} from './components/ui/button'

type Pod = {name:string; ready:number; restarts:number; usage:{name:string;usage:{cpu:string;memory:string}}[]|null}
type ServiceNode = {id:string; name:string; namespace:string|null; kind:string; identity:string; x:number; y:number; available?:number; desired?:number; restarts?:number; pods?:Pod[]}
type Link = {caller:string; callee:string; count:number; first_observed:number; last_observed:number; errors:number; mean_latency_seconds:number|null; source:string}
type TopologyData = {state:string; nodes:ServiceNode[]; edges:Link[]; observed_traces:number; window_seconds?:number; coverage?:{services_queried:number;services_available:number;trace_limit_per_service:number;discovery_warnings:string[]}}
type TraceHealth = {endpoint:string|null; state:string; services:string[]}
async function call<T>(path:string, options?:RequestInit):Promise<T>{
 const r=await fetch('/api'+path,options)
 if(!r.ok){const body=await r.json().catch(()=>({}));throw new Error(typeof body.detail==='string'?body.detail:'Request failed')}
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
export function Topology(){
 const [namespace,setNamespace]=useState(''),[selected,setSelected]=useState<string|null>(null)
 const query=useQuery({queryKey:['topology'],queryFn:()=>call<TopologyData>('/topology'),retry:false,refetchInterval:60000})
 const d=query.data
 const namespaces=[...new Set(d?.nodes.map(n=>n.namespace).filter((n):n is string=>!!n)||[])].sort()
 const graph=useMemo(()=>{
  const included=new Set((d?.nodes||[]).filter(n=>!namespace||n.namespace===namespace).map(n=>n.id))
  const links=(d?.edges||[]).filter(e=>included.has(e.caller)||included.has(e.callee))
  links.forEach(e=>{included.add(e.caller);included.add(e.callee)})
  const nodes:Node[]=(d?.nodes||[]).filter(n=>included.has(n.id)).map(n=>({
   id:n.id,position:{x:n.x,y:n.y},selected:n.id===selected,
   data:{label:<div><strong>{n.name}</strong><div>{n.namespace||'Unknown namespace'} · {n.identity==='unverified'?'Unresolved':n.available===n.desired&&n.desired?'Healthy':'Check status'}</div></div>},
   style:{background:'#202923',color:'#e5e9e6',border:'1px solid '+(n.identity==='unverified'?'#796d51':'#526b59'),borderRadius:7,width:175,fontSize:12}
  }))
  const edges:Edge[]=links.map(e=>({id:e.caller+'-'+e.callee,source:e.caller,target:e.callee,markerEnd:{type:MarkerType.ArrowClosed,color:'#86b998'},style:{stroke:'#86b998'}}))
  return {nodes,edges}
 },[d,namespace,selected])
 const node=d?.nodes.find(n=>n.id===selected)
 const related=d?.edges.filter(e=>e.caller===selected||e.callee===selected)||[]
 const name=(id:string)=>d?.nodes.find(n=>n.id===id)?.name||'Unresolved'
 return <><section><h3>Service topology</h3>
 {query.isPending&&<p>Loading trace observations…</p>}
 {query.error&&<p role="alert">{query.error.message}</p>}
 {d&&<><p>Trace coverage · {d.state} · {d.observed_traces} observed traces · {d.edges.length} edges</p>
 {d.coverage&&<p>Queried {d.coverage.services_queried} / {d.coverage.services_available} trace services · last 15 minutes · up to {d.coverage.trace_limit_per_service} traces per service</p>}
 {d.state!=='available'&&<p>Topology is incomplete or unavailable. Configure tracing in Settings and generate instrumented traffic. Kubernetes and Prometheus monitoring remain available.</p>}
 {d.coverage?.discovery_warnings.map(w=><p key={w}>{w}</p>)}
 <select aria-label="Topology namespace" value={namespace} onChange={e=>{setNamespace(e.target.value);setSelected(null)}}><option value="">All namespaces</option>{namespaces.map(n=><option key={n}>{n}</option>)}</select>
 {!!graph.nodes.length&&<div className="flow"><ReactFlow nodes={graph.nodes} edges={graph.edges} fitView onNodeClick={(_,n)=>setSelected(n.id)} nodesDraggable={false}>
 <Background color="#354039"/><Controls showInteractive={false}/></ReactFlow></div>}</>}
 </section>
 {node&&<section><h3>{node.name}</h3><p>{node.namespace||'Unknown namespace'} · {node.kind} · {node.identity}</p>
 {node.pods?.map(p=><p key={p.name}>{p.name} · {p.restarts} restarts · {p.usage?.map(u=>u.name+' '+u.usage.cpu+' CPU / '+u.usage.memory).join(', ')||'Resource metrics unavailable'}</p>)}
 <h3>Observed dependencies</h3>{related.map(e=><p key={e.caller+e.callee}>{name(e.caller)} → {name(e.callee)} · {e.count} observations · {e.errors} errors · {e.mean_latency_seconds===null?'Latency unavailable':(e.mean_latency_seconds*1000).toFixed(1)+' ms mean'} · Last {date(e.last_observed)} · {e.source}</p>)}</section>}</>
}
