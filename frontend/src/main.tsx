import packageInfo from '../package.json'
import {AuthGate, ErrorBoundary, SecuritySettings, type Account} from './auth'
import {apiFetch} from './lib/api'
import React, {useMemo, useState} from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider, useQuery, useMutation, useQueryClient} from '@tanstack/react-query'
import {Activity, Boxes, Settings, LayoutDashboard, GitFork, Search, ClipboardList, Compass, Gauge, Database, FlaskConical} from 'lucide-react'
import './style.css'
import {Button} from './components/ui/button'
import {PrometheusSettings, WorkloadHistory, WorkloadTelemetry} from './prometheus'
import {Topology, TracingSettings} from './topology'
import {WorkloadAnomalies} from './anomalies'
import {InvestigationPage} from './investigation'
import {IntegrationStatus, errorMessage} from './integrations'
import {OnboardingWizard, ReadinessView, BaselineView, ChaosLab} from './onboarding'
import {useMonitoring, MonitoringPanel, MonitoringSettings, IncidentsPage, HealthBadge,
 WorkloadHealthEvidence, displayState} from './monitoring'

type Pod = {name:string; ready:number; restarts:number; phase:string; containers:{name:string;reason:string|null;requests:Record<string,string>;limits:Record<string,string>}[]; usage:{name:string;usage:{cpu:string;memory:string}}[]|null}
type Workload = {uid:string; name:string; namespace:string; kind:string; desired:number|null; available:number|null; restarts:number; pods:Pod[]}
type Discovery = {services:{name:string;namespace:string}[];namespaces:string[]; node_count:number; workloads:Workload[]; pods:Pod[]; metrics_status:string; warnings:string[]; events:{namespace:string;reason:string;message:string}[]}
async function api<T>(path:string, options?:RequestInit):Promise<T> {
 const r=await apiFetch('/api'+path, options)
 if(!r.ok) {const body=await r.json().catch(()=>({})); throw new Error(errorMessage(body.detail))}
 return r.json()
}
function quantity(raw:string|undefined, resource:'cpu'|'memory'):number|null {
 if(!raw)return null
 const match=raw.match(/^([0-9]+(?:\.[0-9]+)?)([a-zA-Z]*)$/)
 if(!match)return null
 const factors:Record<string,number>={ '':1, m:0.001, u:0.000001, n:0.000000001,
 Ki:1024, Mi:1024**2, Gi:1024**3, K:1000, M:1000**2, G:1000**3 }
 const factor=factors[match[2]]
 return factor===undefined?null:Number(match[1])*factor*(resource==='cpu'?1000:1)
}
function resources(w:Workload){
 const containers=w.pods.flatMap(p=>p.containers)
 const usage=w.pods.flatMap(p=>p.usage||[])
 const complete=w.pods.length>0&&w.pods.every(p=>p.usage?.length===p.containers.length)
 const total=(values:(number|null)[])=>values.length&&values.every(v=>v!==null)?values.reduce<number>((a,v)=>a+(v||0),0):null
 const cpu=complete?total(usage.map(u=>quantity(u.usage.cpu,'cpu'))):null
 const mem=complete?total(usage.map(u=>quantity(u.usage.memory,'memory'))):null
 const cpuLimit=total(containers.map(c=>quantity(c.limits.cpu,'cpu')))
 const memLimit=total(containers.map(c=>quantity(c.limits.memory,'memory')))
 const memory=(v:number)=>v>=1024**3?(v/1024**3).toFixed(1)+' GiB':(v/1024**2).toFixed(1)+' MiB'
 const percent=(v:number|null,l:number|null)=>v!==null&&l?Math.round(100*v/l)+'% of limit':'limit unavailable'
 return {cpu:cpu===null?'Unavailable':cpu.toFixed(1)+' mCPU',memory:mem===null?'Unavailable':memory(mem),
 cpuRatio:percent(cpu,cpuLimit),memoryRatio:percent(mem,memLimit),
 saturated:(cpu!==null&&!!cpuLimit&&cpu/cpuLimit>=0.9)||(mem!==null&&!!memLimit&&mem/memLimit>=0.9)}
}
export function App({account, logout}:{account?:Account;logout?:()=>void}){
 const qc=useQueryClient()
 const monitor=useMonitoring()
 const [page,setPage]=useState(new URLSearchParams(window.location.search).has('incident')?'Incidents':'Overview'), [ctx,setCtx]=useState(''), [ns,setNs]=useState(''), [search,setSearch]=useState(''), [selected,setSelected]=useState<string|null>(null)
 const [tablePage,setTablePage]=useState(0)
 const contexts=useQuery({queryKey:['contexts'],queryFn:()=>api<{contexts:string[]}>('/contexts')})
 const connection=useQuery({queryKey:['connection'],queryFn:()=>api<{context:string|null}>('/connection')})
 const connect=useMutation({mutationFn:()=>api('/connection',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({context:ctx})}),onSuccess:()=>{setNs('');qc.invalidateQueries()}})
 const data=useQuery({queryKey:['discovery',connection.data?.context,ns],enabled:!!connection.data?.context,queryFn:()=>api<Discovery>('/discovery'+(ns?'?namespace='+encodeURIComponent(ns):'')),refetchInterval:30000})
 const permissions=useQuery({queryKey:['permissions',connection.data?.context,ns],enabled:!!connection.data?.context,queryFn:()=>api<{permissions:{group:string;resource:string;namespace:string|null;state:string}[]}>('/permissions'+(ns?'?namespace='+encodeURIComponent(ns):'')),staleTime:60000})
 const limitations=permissions.data?.permissions.filter(p=>p.state!=='allowed')||[]
 const d=data.data
 const rows=useMemo(()=>d?.workloads.filter(w=>(w.name+' '+w.namespace+' '+w.kind).toLowerCase().includes(search.toLowerCase()))||[],[d,search])
 const safeTablePage=Math.min(tablePage,Math.max(0,Math.ceil(rows.length/50)-1))
 const detail=rows.find(w=>w.uid===selected)
 return <div className="shell"><a className="skip-link" href="#main-content">Skip to content</a><aside><h2><Activity size={22}/> TraceMesh</h2><small>OBSERVABILITY</small><nav aria-label="Main navigation">{[['Overview',LayoutDashboard],['Workloads',Boxes],['Topology',GitFork],['RCA',Search],['Incidents',ClipboardList],['Guided setup',Compass],['Telemetry',Gauge],['Baselines',Database],['Chaos lab',FlaskConical],['Settings',Settings]].filter(([n])=>!account||account.role==='administrator'||!['Guided setup','Baselines','Chaos lab','Settings'].includes(n as string)).map(([n,I])=>{const Icon=I as typeof Activity;return <Button aria-label={n as string} variant="ghost" aria-current={page===n?'page':undefined} className={page===n?'active':''} key={n as string} onClick={()=>{setPage(n as string);setSelected(null)}}><Icon size={17}/>{n as string}</Button>})}</nav><small className="app-version">v{packageInfo.version}</small></aside>
 <main id="main-content"><header><div><small>CLUSTER EXPLORER</small><h1>{page}</h1></div><span className="badge">{connection.data?.context||'Disconnected'}</span>
 {account&&<div className="account-menu"><span>{account.username} · {account.role}</span><Button onClick={logout}>Sign out</Button></div>}</header>
 <IntegrationStatus/>
 {page==='Guided setup'?<OnboardingWizard onDone={()=>setPage('Overview')}/>:page==='Telemetry'?<ReadinessView/>:
 page==='Baselines'?<BaselineView/>:page==='Chaos lab'?<ChaosLab/>:page==='Settings'?<><section><h3>Cluster connection</h3><p>Select a local kubeconfig context. Credentials stay on the server.</p><select aria-label="Cluster context" value={ctx} onChange={e=>setCtx(e.target.value)}><option value="">Select context</option>{contexts.data?.contexts.map(c=><option key={c}>{c}</option>)}</select> <Button onClick={()=>connect.mutate()} disabled={!ctx||connect.isPending}>Connect</Button><p>{connect.error?.message||contexts.error?.message}</p></section><MonitoringSettings monitor={monitor}/><PrometheusSettings/><TracingSettings/><SecuritySettings/></>:page==='Topology'?<Topology monitor={monitor}/>:page==='RCA'?<InvestigationPage/>:page==='Incidents'?<IncidentsPage monitor={monitor}/>:<>
 {connection.error&&<section role="alert">{connection.error.message}</section>}{connection.isPending&&<p>Loading connection…</p>}{connection.isSuccess&&!connection.data?.context&&<section><h3>No cluster connected</h3><p>Connect a Kubernetes context to inspect workloads.</p>{account?.role!=='viewer'&&<Button onClick={()=>setPage('Settings')}>Open settings</Button>}</section>}
 {data.error&&<section role="alert"><h3>Cluster discovery unavailable</h3><p>{data.error.message}</p>
 <Button onClick={()=>void data.refetch()}>Retry discovery</Button></section>}
 {d&&<p className="sync-time">{data.error?'Showing last successful observations · ':'Last synchronized · '}{new Date(data.dataUpdatedAt).toLocaleString()}</p>}
 {permissions.error&&<section role="alert">Permission check unavailable · {permissions.error.message}</section>}
 {!!limitations.length&&<section role="alert"><h3>Permission limitations</h3>{limitations.map(p=><p key={p.group+p.resource}>{p.group}/{p.resource} · {p.state} · {p.namespace||'cluster-wide'}</p>)}</section>}
 {data.isFetching&&!d&&connection.data?.context&&<p>Loading cluster observations…</p>}
 {page==='Overview'&&account?.role!=='viewer'&&<section className="setup-banner"><div><h3>Guided setup</h3>
 <p>Connect your cluster and check telemetry and baseline readiness.</p></div>
 <Button onClick={()=>setPage('Guided setup')}>Open guided setup</Button></section>}
 {page==='Overview'&&<MonitoringPanel monitor={monitor} readOnly={account?.role==='viewer'}/>}
 {d&&<>{page==='Overview'&&<div className="stats">{[['Workloads',d.workloads.length],['Pods',d.pods.length],['Nodes',d.node_count],['Metrics API',d.metrics_status]].map(([k,v])=><section key={k}><small>{k}</small><h3>{v}</h3></section>)}</div>}
 {!!d.warnings.length&&<section>Partial discovery · {d.warnings.join(' · ')}</section>}
 {detail&&<section><Button onClick={()=>setSelected(null)}>Back</Button><h3>{detail.name}</h3>{detail.pods.map(p=><div className="pod-detail" key={p.name}><strong>{p.name}</strong><p>{p.phase} · {p.ready}/{p.containers.length} ready · {p.restarts} restarts</p>{p.containers.map(c=><p key={c.name}>{c.name} · CPU / memory {p.usage?.find(u=>u.name===c.name) ? p.usage.filter(u=>u.name===c.name).map(u=>u.usage.cpu+' / '+u.usage.memory).join(', ') : 'Unavailable'} · Requests {c.requests.cpu||'—'} / {c.requests.memory||'—'} · Limits {c.limits.cpu||'—'} / {c.limits.memory||'—'} {c.reason&&' · '+c.reason}</p>)}</div>)}</section>}
 {detail&&<WorkloadHealthEvidence workload={monitor.data?.monitoring.snapshot[detail.uid]} monitor={monitor} onIncidents={()=>setPage('Incidents')}/>}
 {detail&&<WorkloadHistory uid={detail.uid} namespace={detail.namespace}/>}
 {detail&&<WorkloadTelemetry uid={detail.uid} namespace={detail.namespace}/>}
 {detail&&<WorkloadAnomalies uid={detail.uid} namespace={detail.namespace} readOnly={account?.role==='viewer'}/>}
 {!detail&&<section><h3>Workloads</h3><div className="filters"><input placeholder="Search workloads" value={search} onChange={e=>{setSearch(e.target.value);setTablePage(0)}}/><select value={ns} onChange={e=>{setNs(e.target.value);setTablePage(0)}}><option value="">All namespaces</option>{d.namespaces.map(n=><option key={n}>{n}</option>)}</select></div>
 <div className="scroll"><table><thead><tr><th>Name</th><th>Namespace</th><th>Type</th><th>Ready</th><th>Health</th><th>Restarts</th><th>CPU / Memory</th></tr></thead><tbody>{(page==='Overview'&&!search?rows.slice(0,5):rows.slice(safeTablePage*50,(safeTablePage+1)*50)).map(w=><tr key={w.uid}><td><Button variant="link" className="link" onClick={()=>setSelected(w.uid)}>{w.name}</Button></td><td>{w.namespace}</td><td>{w.kind}</td><td>{w.available??'—'} / {w.desired??'—'}</td><td><HealthBadge state={displayState(monitor.data?.monitoring.snapshot[w.uid],monitor.data?.monitoring)}/></td><td>{w.restarts}</td><td>{resources(w).cpu} / {resources(w).memory}<small className={resources(w).saturated?'saturation':''}>{resources(w).cpuRatio} · {resources(w).memoryRatio}</small></td></tr>)}</tbody></table></div>{!rows.length&&<p>No workloads found.</p>}
 {rows.length>50&&<div className="filters"><Button disabled={!safeTablePage} onClick={()=>setTablePage(safeTablePage-1)}>Previous workloads</Button><span>Page {safeTablePage+1} of {Math.ceil(rows.length/50)}</span><Button disabled={(safeTablePage+1)*50>=rows.length} onClick={()=>setTablePage(safeTablePage+1)}>Next workloads</Button></div>}{page==='Overview'&&rows.length>5&&<Button onClick={()=>setPage('Workloads')}>View all workloads</Button>}</section>}
 {page==='Overview'&&!detail&&<section><h3>Services</h3>{d.services?.map(s=><p key={s.namespace+'/'+s.name}>{s.namespace} / {s.name}</p>)}{!d.services?.length&&<p>No services returned.</p>}</section>}{page==='Overview'&&!detail&&<section><h3>Recent warning events</h3>{d.events.slice(0,10).map((e,i)=><p key={i}>{e.namespace} · {e.reason} · {e.message}</p>)}{!d.events.length&&<p>No warning events returned.</p>}</section>}</>}
 </>}</main></div>
}
if (document.getElementById('root')) createRoot(document.getElementById('root')!).render(<ErrorBoundary><AuthGate>{(account,logout)=><QueryClientProvider client={new QueryClient()}><App account={account} logout={logout}/></QueryClientProvider>}</AuthGate></ErrorBoundary>)
