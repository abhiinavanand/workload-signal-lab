import {apiFetch} from './lib/api'
import {useEffect, useState} from 'react'
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query'
import {Background, ReactFlow, type Edge, type Node, MarkerType} from '@xyflow/react'
import {Button} from './components/ui/button'
import {WorkloadHistory} from './prometheus'

export type MetricEvidence = {status:string; observed:number|null; unit:string; z_score:number|null;
 severity:number; consecutive:number; persistent:boolean; timestamp:number|null;
 baseline:{mean:number|null;std:number|null;count:number;sufficient:boolean}|null}
export type WorkloadHealth = {uid:string;name:string;namespace:string;state:string;severity:number;
 metrics:Record<string,MetricEvidence>}
type Candidate = {uid:string;name:string;namespace:string;score:number;rank:number;role:string;paths:string[][]}
export type Incident = {id:string;context:string;namespace:string;status:string;detected_at:number;last_seen:number;
 recovery_at:number|null;resolved_at:number|null;healthy_count:number;payload:{members:string[];
 workloads:Record<string,string>;workload_namespaces?:Record<string,string>;candidates:Candidate[];root:string|null;severity:number;types:string[];
 edges:string[][];node_names?:Record<string,string>;onset_at?:number;limitations:string[];coverage:Record<string,number|boolean>}}
type Monitor = {enabled:boolean;interval:number;namespaces:string[];recovery_count:number;retention_days:number;
 last_success:number|null;last_error:string|null;snapshot:Record<string,WorkloadHealth>;
 cycle_summary?:{analysis_status:string;topology_state:string;limitations:string[];
 collection_freshness?:{inventory_updated_at:number|null;last_trace_success_at:number|null;
 trace_refresh_failed:boolean;current_edges:number;historical_edges:number}}}
type Snapshot = {monitoring:Monitor;incidents:Incident[]}
type Detail = Incident & {history_page?:{offset:number;limit:number;has_more:boolean};observations:({timestamp:number}&Record<string,unknown>)[];
 rankings:{timestamp:number;candidates:Candidate[]}[];transitions:{timestamp:number;status:string;reason:string}[]}
const key=['monitoring']
async function call<T>(path:string,options?:RequestInit):Promise<T>{
 const r=await apiFetch('/api'+path,options)
 if(!r.ok){const b=await r.json().catch(()=>({}));throw new Error(typeof b.detail==='string'?b.detail:'Monitoring request failed')}
 return r.json()
}
export const time=(t:number|null|undefined)=>t==null?'Unavailable':new Date(t*1000).toLocaleString()
export const active=(i:Incident)=>i.status!=='Resolved'
export const rootName=(i:Incident)=>i.payload.root?i.payload.workloads[i.payload.root]||i.payload.root:'Undetermined'
export function displayState(w:WorkloadHealth|undefined,m:Monitor|undefined){
 if(!w||!m?.enabled||!m.last_success||Date.now()/1000-m.last_success>Math.max(120,m.interval*3)||m.last_error)return 'Unknown'
 return w.state
}
export function HealthBadge({state}:{state:string}){
 const tone=state==='Healthy'?'good':state==='Anomalous'?'bad':state==='Pending anomaly'||state==='Recovering'?'warn':'muted'
 return <span className={'health-badge '+tone}>{state}</span>
}
export function useMonitoring(){
 const qc=useQueryClient()
 const [connection,setConnection]=useState(typeof EventSource==='undefined'?'Polling':'Connecting')
 const query=useQuery({queryKey:key,queryFn:()=>call<Snapshot>('/monitoring'),retry:false,staleTime:10000,refetchInterval:connection==='Live'?60000:15000})
 useEffect(()=>{
  if(typeof EventSource==='undefined')return
  const stream=new EventSource('/api/events')
  stream.onopen=()=>setConnection('Live')
  stream.onerror=()=>setConnection('Reconnecting · polling')
  const update=(part:'monitoring'|'workloads'|'incidents',event:Event)=>{
   try {
    const value=JSON.parse((event as MessageEvent).data)
    qc.setQueryData<Snapshot>(key,previous=>{
     if(!previous)return previous
     if(part==='monitoring')return {...previous,monitoring:{...previous.monitoring,...value}}
     if(part==='workloads')return {...previous,monitoring:{...previous.monitoring,snapshot:value}}
     return {...previous,incidents:value}
    })
    if(part==='incidents')void qc.invalidateQueries({queryKey:['incident-detail'],refetchType:'active'})
   }catch{void qc.invalidateQueries({queryKey:key})}
  }
  for(const part of ['monitoring','workloads','incidents'] as const)
   stream.addEventListener(part,e=>update(part,e))
  stream.addEventListener('unavailable',()=>setConnection('Reconnecting · polling'))
  stream.addEventListener('session_expired',()=>{stream.close();window.dispatchEvent(new Event('session-expired'))})
  return ()=>stream.close()
 },[qc])
 const control=useMutation({mutationFn:(action:string)=>call<Monitor>('/monitoring/'+action,{method:'POST'}),
  onSuccess:()=>void qc.invalidateQueries({queryKey:key})})
 return {data:query.data, error:query.error, connection, control, updatedAt:query.dataUpdatedAt}
}
export type MonitoringHook=ReturnType<typeof useMonitoring>
export function MonitoringPanel({monitor,readOnly=false}:{monitor:MonitoringHook;readOnly?:boolean}){
 const m=monitor.data?.monitoring, incidents=monitor.data?.incidents||[]
 const live=Object.values(m?.snapshot||{}).filter(w=>displayState(w,m)==='Anomalous')
 const open=incidents.filter(active)
 if(!m)return <section><h3>Continuous monitoring</h3><p role={monitor.error?'alert':'status'}>
 {monitor.error?.message||'Loading monitoring status…'}</p></section>
 return <section><div className="section-heading"><div><h3>Continuous monitoring</h3>
 <p>{m?.enabled?'Running':'Paused'} · Updates {monitor.connection} · Last successful cycle {time(m?.last_success)}</p></div>
 {!readOnly&&<div className="filters"><Button disabled={!m||m.enabled||monitor.control.isPending} onClick={()=>monitor.control.mutate(m?.last_success?'resume':'start')}>{m?.last_success?'Resume':'Start'} monitoring</Button>
 <Button disabled={!m?.enabled||monitor.control.isPending} onClick={()=>monitor.control.mutate('pause')}>Pause</Button></div>}</div>
 {(monitor.error||monitor.control.error)&&<p role="alert">{(monitor.error||monitor.control.error)?.message}</p>}
 {m?.last_error&&<p role="alert">{m.last_error}</p>}
 {m?.cycle_summary&&<p>Automatic RCA · {m.cycle_summary.analysis_status} · Tracing {m.cycle_summary.topology_state}</p>}
 {m?.cycle_summary?.collection_freshness&&<p>Topology evidence · {m.cycle_summary.collection_freshness.current_edges} current · {m.cycle_summary.collection_freshness.historical_edges} historical · Last trace refresh {time(m.cycle_summary.collection_freshness.last_trace_success_at)}</p>}
 <div className="stats">{[['Active anomalies',m.enabled&&m.last_success&&!m.last_error?live.length:'—'],['Active incidents',open.length],
 ['Affected workloads',new Set(open.flatMap(i=>i.payload.members)).size]].map(([label,n])=><article className="metric-card" key={label}><small>{label}</small><h3>{n}</h3></article>)}</div>
 {open.slice(0,3).map(i=><p key={i.id}>{i.status} · Probable cause {rootName(i)} · {time(i.last_seen)}</p>)}
 {!open.length&&<p>No active incidents recorded.</p>}</section>
}
export function MonitoringSettings({monitor}:{monitor:MonitoringHook}){
 const qc=useQueryClient()
 const m=monitor.data?.monitoring
 const policy=useQuery({queryKey:['monitoring-policy'],queryFn:()=>call<{z_threshold:number;min_samples:number;consecutive:number;max_age_seconds:number}>('/monitoring/policy'),retry:false})
 const [interval,setInterval]=useState(''),[namespaces,setNamespaces]=useState<string|null>(null)
 const [recovery,setRecovery]=useState(''),[retention,setRetention]=useState('')
 const save=useMutation({mutationFn:()=>call<Monitor>('/monitoring',{method:'PUT',headers:{'Content-Type':'application/json'},
 body:JSON.stringify({interval:Number(interval||m?.interval),namespaces:(namespaces??m?.namespaces.join(',')??'').split(',').map(s=>s.trim()).filter(Boolean),
 recovery_count:Number(recovery||m?.recovery_count),retention_days:Number(retention||m?.retention_days)})}),
 onSuccess:()=>{void qc.invalidateQueries({queryKey:key});setInterval('');setNamespaces(null);setRecovery('');setRetention('')}})
 return <><MonitoringPanel monitor={monitor}/><section><h3>Monitoring settings</h3>
 <form className="settings-grid" onSubmit={e=>{e.preventDefault();save.mutate()}}>
 <label>Interval (seconds)<input type="number" min={15} max={300} value={interval||m?.interval||''} onChange={e=>setInterval(e.target.value)}/></label>
 <label>Namespaces (comma-separated, empty for all)<input value={namespaces??m?.namespaces.join(',')??''} onChange={e=>setNamespaces(e.target.value)}/></label>
 <label>Healthy observations to resolve<input type="number" min={1} max={20} value={recovery||m?.recovery_count||''} onChange={e=>setRecovery(e.target.value)}/></label>
 <label>Monitoring cycle retention (days)<input type="number" min={1} max={365} value={retention||m?.retention_days||''} onChange={e=>setRetention(e.target.value)}/></label>
 <Button disabled={!m||save.isPending}>Save monitoring settings</Button></form>
 {save.error&&<p role="alert">{save.error.message}</p>}{save.isSuccess&&<p>Settings saved.</p>}</section>
 <section><h3>Detection policy</h3>{policy.data?<p>Z threshold {policy.data.z_threshold} · Minimum samples {policy.data.min_samples} · Persistence {policy.data.consecutive} · Maximum age {policy.data.max_age_seconds}s</p>:<p>{policy.error?.message||'Loading policy…'}</p>}
 <small>Existing backend policy is read-only here.</small></section></>
}
export function WorkloadHealthEvidence({workload,monitor,onIncidents}:{workload?:WorkloadHealth;monitor:MonitoringHook;onIncidents:()=>void}){
 const m=monitor.data?.monitoring
 const policy=useQuery({queryKey:['monitoring-policy'],queryFn:()=>call<{consecutive:number}>('/monitoring/policy'),retry:false})
 const incidents=(monitor.data?.incidents||[]).filter(i=>active(i)&&i.payload.members.includes(workload?.uid||''))
 return <section><h3>Monitoring evidence</h3><HealthBadge state={displayState(workload,m)}/>
 {workload&&Object.entries(workload.metrics).filter(([,v])=>v.status==='anomalous').map(([k,v])=>
 <p key={k}>{k} · {v.observed??'—'} {v.unit} · baseline {v.baseline?.mean??'—'} · Z {v.z_score?.toFixed(2)??'—'} · {v.consecutive}/{policy.data?.consecutive??'—'} consecutive · severity {v.severity.toFixed(2)}</p>)}
 {!!incidents.length&&<Button onClick={onIncidents}>View active incidents</Button>}</section>
}
export function IncidentGraph({incident}:{incident:Incident}){
 const ids=[...new Set(incident.payload.edges.flat())]
 const nodes:Node[]=ids.map((id,index)=>({id,position:{x:(index%3)*220,y:Math.floor(index/3)*95},
 data:{label:incident.payload.node_names?.[id]||incident.payload.workloads[id]||id},style:{background:'#202923',color:'#e5e9e6',
 border:'2px solid '+(id===incident.payload.root?'#d68b7e':incident.payload.members.includes(id)?'#c5aa73':'#526b59')}}))
 const edges:Edge[]=incident.payload.edges.map(([a,b])=>({id:a+'-'+b,source:a,target:b,markerEnd:{type:MarkerType.ArrowClosed}}))
 return ids.length?<div className="flow"><ReactFlow nodes={nodes} edges={edges} fitView nodesDraggable={false}><Background/></ReactFlow></div>:<p>No verified dependency paths recorded.</p>
}
function recommendations(types:string[]){
 const steps:Record<string,string>={cpuMillicores:'Compare CPU usage with container limits and throttling.',
 cpuThrottledRatio:'Inspect CPU throttling and configured limits.',memoryMb:'Inspect working-set growth and OOM events.',
 latencyMs:'Compare request latency along observed dependency paths.',errorRate:'Inspect response status metrics and application logs.',
 throughputRps:'Compare request rates with upstream callers.',OOMKilled:'Inspect Kubernetes termination events and memory limits.',
 CrashLoopBackOff:'Inspect container termination reasons and logs.',ServiceDown:'Inspect readiness and workload events.',
 ProcessKilled:'Inspect container termination events.'}
 return [...new Set(types.map(t=>steps[t]).filter(Boolean))]
}
export function IncidentsPage({monitor}:{monitor:MonitoringHook}){
 const [filter,setFilter]=useState('all'),[search,setSearch]=useState(''),[selected,setSelected]=useState<string|null>(new URLSearchParams(window.location.search).get('incident'))
 const [offset,setOffset]=useState(0)
 const detail=useQuery({queryKey:['incident-detail',selected,offset],queryFn:()=>call<Detail>('/incidents/'+selected+'?limit=100&offset='+offset),enabled:!!selected,retry:false})
 const rows=(monitor.data?.incidents||[]).filter(i=>(filter==='all'||(filter==='active')===active(i))&&
 JSON.stringify([i.id,i.namespace,rootName(i),i.payload.workloads,i.status]).toLowerCase().includes(search.toLowerCase()))
 const d=detail.data
 if(selected)return <section><Button onClick={()=>{setSelected(null);setOffset(0)}}>Back to incidents</Button>
 {detail.isPending&&<p>Loading incident…</p>}{detail.error&&<p role="alert">{detail.error.message}</p>}
 {d&&<><h3>Incident {d.id}</h3><p>{d.status} · Severity {d.payload.severity.toFixed(2)} · {d.namespace}</p>
 <p>Probable root cause · {rootName(d)}</p><p>Detected {time(d.detected_at)} · Resolved {time(d.resolved_at)}</p>
 <p>Detection delay · {d.payload.onset_at==null?'Unavailable':Math.max(0,d.detected_at-d.payload.onset_at).toFixed(1)+' s from observed onset'} · Recovery duration · {d.resolved_at&&d.recovery_at?Math.max(0,d.resolved_at-d.recovery_at).toFixed(1)+' s':'Unavailable'}</p>
 <h3>Candidate rankings</h3>{d.payload.candidates.map(c=><p key={c.uid}>#{c.rank} {c.name} · {c.score} · {c.role}</p>)}
 <h3>Dependency evidence</h3><IncidentGraph incident={d}/>
 <h3>Timeline</h3>{d.transitions.map((t,i)=><p key={i}>{time(t.timestamp)} · {t.status} · {t.reason}</p>)}
 <h3>Ranking history</h3>{d.rankings.map((r,i)=><p key={i}>{time(r.timestamp)} · {r.candidates.map(c=>c.name+' '+c.score).join(' → ')}</p>)}
 <h3>Supporting observations</h3>{d.observations.map((o,i)=><details key={i}><summary>{time(o.timestamp)}</summary><pre>{JSON.stringify(o,null,2)}</pre></details>)}
 {d.payload.members.map(uid=><WorkloadHistory key={uid} uid={uid} namespace={d.payload.workload_namespaces?.[uid]||d.namespace}/>)}
 {d.history_page&&<div className="filters"><Button disabled={!offset} onClick={()=>setOffset(Math.max(0,offset-100))}>Previous history</Button>
 <Button disabled={!d.history_page.has_more} onClick={()=>setOffset(offset+100)}>Next history</Button></div>}
 <h3>Limitations</h3>{d.payload.limitations.map(l=><p key={l}>{l}</p>)}
 <h3>Investigation steps</h3>{recommendations(d.payload.types).map(step=><p key={step}>{step}</p>)}
 <p>Compare the recorded metric timestamps and observed paths before attributing causation.</p></>}
 </section>
 return <section><h3>Incidents</h3><div className="filters"><input placeholder="Search incidents" value={search} onChange={e=>setSearch(e.target.value)}/>
 <select aria-label="Incident status" value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">All incidents</option><option value="active">Active</option><option value="resolved">Resolved</option></select></div>
 {monitor.error&&<p role="alert">{monitor.error.message}</p>}
 {rows.map(i=><article className="metric-card" key={i.id}><Button variant="link" onClick={()=>setSelected(i.id)}>{i.id}</Button>
 <p>{i.status} · Severity {i.payload.severity.toFixed(2)} · {i.namespace}</p><p>Probable cause · {rootName(i)}</p>
 <p>Affected · {Object.values(i.payload.workloads).join(', ')}</p><small>Detected {time(i.detected_at)} · Duration {Math.round((i.resolved_at||monitor.updatedAt/1000)-i.detected_at)} s</small></article>)}
 {!rows.length&&<p>No matching incidents.</p>}</section>
}
