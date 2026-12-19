import {apiFetch} from './lib/api'
import {useState} from 'react'
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query'
import {Button} from './components/ui/button'

type Health = {endpoint:string|null; state:string; series:Record<string,boolean>}
type Point = {timestamp:number; value:number}
type Metric = {unit:string; points:Point[]; last_updated:number|null; state:string}
type History = {source:string; state:string; metrics:Record<string,Metric>}

async function call<T>(path:string, options?:RequestInit):Promise<T>{
 const r=await apiFetch('/api'+path, options)
 if(!r.ok){const body=await r.json().catch(()=>({}));throw new Error(typeof body.detail==='string'?body.detail:'Request failed')}
 return r.json()
}

export function PrometheusSettings(){
 const qc=useQueryClient()
 const [endpoint,setEndpoint]=useState('')
 const health=useQuery({queryKey:['prometheus'],queryFn:()=>call<Health>('/prometheus'),retry:false})
 const save=useMutation({mutationFn:()=>call<Health>('/prometheus',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({endpoint})}),
 onSuccess:data=>{qc.setQueryData(['prometheus'],data);qc.invalidateQueries({queryKey:['history']})}})
 const disconnect=useMutation({mutationFn:()=>call<Health>('/prometheus',{method:'DELETE'}),onSuccess:()=>{setEndpoint('');qc.invalidateQueries({queryKey:['prometheus']});qc.invalidateQueries({queryKey:['history']})}})
 return <section><h3>Prometheus connection</h3>
 <p>Status · {health.isPending?'Checking…':health.data?.state||'Unavailable'}{health.data?.endpoint&&' · '+health.data.endpoint}</p>
 <form onSubmit={e=>{e.preventDefault();save.mutate()}} className="filters">
 <input aria-label="Prometheus endpoint" placeholder="http://localhost:9090" value={endpoint} onChange={e=>setEndpoint(e.target.value)}/>
 <Button type="submit" disabled={!endpoint||save.isPending}>Validate and save</Button>
 {health.data?.endpoint&&<Button type="button" onClick={()=>disconnect.mutate()}>Disconnect</Button>}</form>
 {(save.error||health.error||disconnect.error)&&<p role="alert">{(save.error||health.error||disconnect.error)?.message}</p>}
 {health.data?.state==='healthy'&&<p>Mapped series · {Object.entries(health.data.series).map(([k,v])=>k+': '+(v?'available':'unavailable')).join(' · ')}</p>}
 <p>Use an administrator-approved HTTP(S) origin. Configure allowed hosts on the backend.</p></section>
}

const titles:Record<string,string>={cpu:'CPU usage',memory:'Memory usage',throughput:'Request throughput',error_rate:'Error rate',latency:'Mean request latency'}
function Plot({metric}:{metric:Metric}){
 const points=metric.points
 if(!points.length)return null
 const x0=points[0].timestamp, x1=points[points.length-1].timestamp
 const min=Math.min(0,...points.map(p=>p.value)), max=Math.max(...points.map(p=>p.value),min+1e-9)
 const coords=points.map(p=>[8+284*(p.timestamp-x0)/(x1-x0||1),72-64*(p.value-min)/(max-min)])
 return <svg role="img" aria-label={'Historical values in '+metric.unit} viewBox="0 0 300 80" className="metric-plot">
 <path d="M8 72H292" stroke="#39423c" fill="none"/>
 {coords.map(([x,y],i)=>{if(i===0)return <circle key={i} cx={x} cy={y} r="2" fill="#91c9a5"/>
 const gap=points[i].timestamp-points[i-1].timestamp
 const typical=(x1-x0)/Math.max(points.length-1,1)
 return gap>typical*1.8?<circle key={i} cx={x} cy={y} r="2" fill="#91c9a5"/>:
 <line key={i} x1={coords[i-1][0]} y1={coords[i-1][1]} x2={x} y2={y} stroke="#91c9a5" strokeWidth="2"/>})}
 </svg>
}
export function WorkloadHistory({uid,namespace}:{uid:string;namespace:string}){
 const [range,setRange]=useState(3600)
 const history=useQuery({queryKey:['history',uid,namespace,range],queryFn:()=>call<History>('/workloads/'+encodeURIComponent(uid)+'/history?namespace='+encodeURIComponent(namespace)+'&range_seconds='+range),retry:false,refetchInterval:60000})
 return <section><div className="filters"><h3>Historical metrics</h3>
 <select aria-label="Chart time range" value={range} onChange={e=>setRange(Number(e.target.value))}>
 {[[900,'15 minutes'],[3600,'1 hour'],[21600,'6 hours'],[86400,'24 hours']].map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></div>
 {history.isPending&&<p>Loading Prometheus observations…</p>}
 {history.error&&<p role="alert">Prometheus query failed · {history.error.message}</p>}
 {history.data?.state==='not_configured'&&<p>Configure Prometheus in Settings to view historical metrics. Current resource samples remain available from Kubernetes.</p>}
 {history.data&&history.data.state!=='not_configured'&&<div className="metric-grid">
 {Object.entries(titles).map(([key,title])=>{const m=history.data?.metrics[key];return <article className="metric-card" key={key}>
 <strong>{title}</strong><small>Prometheus · {m?.unit||'—'}</small>
 {m?.points.length?<><Plot metric={m}/><p>{m.points[m.points.length-1].value.toPrecision(4)} {m.unit}</p>
 <small>Last updated {new Date(m.last_updated!*1000).toLocaleString()}</small></>:<p>{m?.state==='error'?'Query unavailable':'No matching fresh series'}</p>}
 </article>})}</div>}
 </section>
}

type Supplemental = {state:string;value:number|null|unknown[];unit?:string;source:string;evaluated_at?:number}
export function WorkloadTelemetry({uid,namespace}:{uid:string;namespace:string}){
 const q=useQuery({queryKey:['supplemental',uid,namespace],queryFn:()=>call<{metrics:Record<string,Supplemental>}>(
  '/workloads/'+encodeURIComponent(uid)+'/telemetry?namespace='+encodeURIComponent(namespace)),
  retry:false,staleTime:60000,refetchInterval:60000})
 return <section><h3>Supplemental telemetry</h3><p>Read-only evidence · excluded from RCA scoring</p>
 {q.isPending&&<p>Loading telemetry…</p>}{q.error&&<p role="alert">{q.error.message}</p>}
 {q.data&&<div className="metric-grid">{Object.entries(q.data.metrics).map(([name,m])=><article className="metric-card" key={name}>
 <strong>{name.replaceAll('_',' ')}</strong><small>{m.source}</small>
 <p>{m.state==='available'?(typeof m.value==='number'?m.value.toPrecision(4)+' '+(m.unit||''):Array.isArray(m.value)?m.value.length+' records':'Unavailable'):m.state==='error'?'Query failed':'Unavailable'}</p>
 {Array.isArray(m.value)&&m.value.length>0&&<details><summary>View records</summary><pre>{JSON.stringify(m.value,null,2)}</pre></details>}
 {m.evaluated_at!=null&&<small>Query evaluated {new Date(m.evaluated_at*1000).toLocaleString()}</small>}
 </article>)}</div>}</section>
}
