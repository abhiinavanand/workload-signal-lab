import React, {useState} from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider, useQuery, useMutation, useQueryClient} from '@tanstack/react-query'
import {Activity, Boxes, Settings, LayoutDashboard, GitFork, Search} from 'lucide-react'
import './style.css'
import {Button} from './components/ui/button'
import {PrometheusSettings, WorkloadHistory} from './prometheus'
import {Topology, TracingSettings} from './topology'
import {WorkloadAnomalies} from './anomalies'
import {InvestigationPage} from './investigation'
import {IntegrationStatus, errorMessage} from './integrations'

type Pod = {name:string; ready:number; restarts:number; phase:string; containers:{name:string;reason:string|null;requests:Record<string,string>;limits:Record<string,string>}[]; usage:{name:string;usage:{cpu:string;memory:string}}[]|null}
type Workload = {uid:string; name:string; namespace:string; kind:string; desired:number|null; available:number|null; restarts:number; pods:Pod[]}
type Discovery = {services:{name:string;namespace:string}[];namespaces:string[]; node_count:number; workloads:Workload[]; pods:Pod[]; metrics_status:string; warnings:string[]; events:{namespace:string;reason:string;message:string}[]}
async function api<T>(path:string, options?:RequestInit):Promise<T> {
 const r=await fetch('/api'+path, options)
 if(!r.ok) {const body=await r.json().catch(()=>({})); throw new Error(errorMessage(body.detail))}
 return r.json()
}
export function App(){
 const qc=useQueryClient()
 const [page,setPage]=useState('Overview'), [ctx,setCtx]=useState(''), [ns,setNs]=useState(''), [search,setSearch]=useState(''), [selected,setSelected]=useState<string|null>(null)
 const contexts=useQuery({queryKey:['contexts'],queryFn:()=>api<{contexts:string[]}>('/contexts')})
 const connection=useQuery({queryKey:['connection'],queryFn:()=>api<{context:string|null}>('/connection')})
 const connect=useMutation({mutationFn:()=>api('/connection',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({context:ctx})}),onSuccess:()=>{setNs('');qc.invalidateQueries()}})
 const data=useQuery({queryKey:['discovery',connection.data?.context,ns],enabled:!!connection.data?.context,queryFn:()=>api<Discovery>('/discovery'+(ns?'?namespace='+encodeURIComponent(ns):'')),refetchInterval:30000})
 const permissions=useQuery({queryKey:['permissions',connection.data?.context,ns],enabled:!!connection.data?.context,queryFn:()=>api<{permissions:{group:string;resource:string;namespace:string|null;state:string}[]}>('/permissions'+(ns?'?namespace='+encodeURIComponent(ns):'')),staleTime:60000})
 const limitations=permissions.data?.permissions.filter(p=>p.state!=='allowed')||[]
 const d=data.data
 const rows=d?.workloads.filter(w=>(w.name+' '+w.namespace+' '+w.kind).toLowerCase().includes(search.toLowerCase()))||[]
 const detail=rows.find(w=>w.uid===selected)
 return <div className="shell"><aside><h2><Activity size={22}/> TraceMesh</h2><small>OBSERVABILITY</small>{[['Overview',LayoutDashboard],['Workloads',Boxes],['Topology',GitFork],['RCA',Search],['Settings',Settings]].map(([n,I])=>{const Icon=I as typeof Activity;return <Button aria-label={n as string} variant="ghost" className={page===n?'active':''} key={n as string} onClick={()=>{setPage(n as string);setSelected(null)}}><Icon size={17}/>{n as string}</Button>})}</aside>
 <main><header><div><small>CLUSTER EXPLORER</small><h1>{page}</h1></div><span className="badge">{connection.data?.context||'Disconnected'}</span></header>
 <IntegrationStatus/>
 {page==='Settings'?<><section><h3>Cluster connection</h3><p>Select a local kubeconfig context. Credentials stay on the server.</p><select value={ctx} onChange={e=>setCtx(e.target.value)}><option value="">Select context</option>{contexts.data?.contexts.map(c=><option key={c}>{c}</option>)}</select> <Button onClick={()=>connect.mutate()} disabled={!ctx||connect.isPending}>Connect</Button><p>{connect.error?.message||contexts.error?.message}</p></section><PrometheusSettings/><TracingSettings/></>:page==='Topology'?<Topology/>:page==='RCA'?<InvestigationPage/>:<>
 {connection.error&&<section role="alert">{connection.error.message}</section>}{connection.isPending&&<p>Loading connection…</p>}{connection.isSuccess&&!connection.data?.context&&<section><h3>No cluster connected</h3><p>Connect a Kubernetes context to inspect workloads.</p><Button onClick={()=>setPage('Settings')}>Open settings</Button></section>}
 {data.error&&<section role="alert"><h3>Cluster discovery unavailable</h3><p>{data.error.message}</p>
 <Button onClick={()=>void data.refetch()}>Retry discovery</Button></section>}
 {d&&<p className="sync-time">{data.error?'Showing last successful observations · ':'Last synchronized · '}{new Date(data.dataUpdatedAt).toLocaleString()}</p>}
 {permissions.error&&<section role="alert">Permission check unavailable · {permissions.error.message}</section>}
 {!!limitations.length&&<section role="alert"><h3>Permission limitations</h3>{limitations.map(p=><p key={p.group+p.resource}>{p.group}/{p.resource} · {p.state} · {p.namespace||'cluster-wide'}</p>)}</section>}
 {data.isFetching&&!d&&connection.data?.context&&<p>Loading cluster observations…</p>}
 {d&&<>{page==='Overview'&&<div className="stats">{[['Workloads',d.workloads.length],['Pods',d.pods.length],['Nodes',d.node_count],['Metrics API',d.metrics_status]].map(([k,v])=><section key={k}><small>{k}</small><h3>{v}</h3></section>)}</div>}
 {!!d.warnings.length&&<section>Partial discovery · {d.warnings.join(' · ')}</section>}
 {detail&&<section><Button onClick={()=>setSelected(null)}>Back</Button><h3>{detail.name}</h3>{detail.pods.map(p=><div className="pod-detail" key={p.name}><strong>{p.name}</strong><p>{p.phase} · {p.ready}/{p.containers.length} ready · {p.restarts} restarts</p>{p.containers.map(c=><p key={c.name}>{c.name} · CPU / memory {p.usage?.find(u=>u.name===c.name) ? p.usage.filter(u=>u.name===c.name).map(u=>u.usage.cpu+' / '+u.usage.memory).join(', ') : 'Unavailable'} · Requests {c.requests.cpu||'—'} / {c.requests.memory||'—'} · Limits {c.limits.cpu||'—'} / {c.limits.memory||'—'} {c.reason&&' · '+c.reason}</p>)}</div>)}</section>}
 {detail&&<WorkloadHistory uid={detail.uid} namespace={detail.namespace}/>}
 {detail&&<WorkloadAnomalies uid={detail.uid} namespace={detail.namespace}/>}
 {!detail&&<section><h3>Workloads</h3><div className="filters"><input placeholder="Search workloads" value={search} onChange={e=>setSearch(e.target.value)}/><select value={ns} onChange={e=>setNs(e.target.value)}><option value="">All namespaces</option>{d.namespaces.map(n=><option key={n}>{n}</option>)}</select></div>
 <div className="scroll"><table><thead><tr><th>Name</th><th>Namespace</th><th>Type</th><th>Available</th><th>Restarts</th><th>CPU / Memory</th></tr></thead><tbody>{rows.map(w=><tr key={w.uid}><td><Button variant="link" className="link" onClick={()=>setSelected(w.uid)}>{w.name}</Button></td><td>{w.namespace}</td><td>{w.kind}</td><td>{w.available??'—'} / {w.desired??'—'}</td><td>{w.restarts}</td><td>{w.pods.some(p=>p.usage)?w.pods.flatMap(p=>p.usage||[]).map(u=>u.usage.cpu+' / '+u.usage.memory).join(', '):'Unavailable'}</td></tr>)}</tbody></table></div>{!rows.length&&<p>No workloads found.</p>}</section>}
 {page==='Overview'&&!detail&&<section><h3>Services</h3>{d.services?.map(s=><p key={s.namespace+'/'+s.name}>{s.namespace} / {s.name}</p>)}{!d.services?.length&&<p>No services returned.</p>}</section>}{page==='Overview'&&!detail&&<section><h3>Recent warning events</h3>{d.events.slice(0,10).map((e,i)=><p key={i}>{e.namespace} · {e.reason} · {e.message}</p>)}{!d.events.length&&<p>No warning events returned.</p>}</section>}</>}
 </>}</main></div>
}
if (document.getElementById('root')) createRoot(document.getElementById('root')!).render(<QueryClientProvider client={new QueryClient()}><App/></QueryClientProvider>)
