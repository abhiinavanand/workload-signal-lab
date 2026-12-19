import {apiFetch} from './lib/api'
import {useState} from 'react'
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query'
import {Button} from './components/ui/button'

type Summary = {mean:number|null; std:number|null; count:number; sufficient:boolean}
type Metric = {metric:string; unit:string; observed:number|null; status:string; z_score:number|null;
 severity:number; baseline:Summary|null; consecutive:number; persistent:boolean; timestamp:number|null}
type Evidence = {metrics:Record<string,Metric>; lifecycle:{reason:string; severity:number}[];
 severity:number; is_anomalous:boolean; telemetry_state:string; policy:{consecutive:number; z_threshold:number}}

async function call<T>(path:string, options?:RequestInit):Promise<T>{
 const r=await apiFetch('/api'+path,options)
 if(!r.ok){const b=await r.json().catch(()=>({}));throw new Error(typeof b.detail==='string'?b.detail:'Request failed')}
 return r.json()
}

const labels:Record<string,string> = {
 cpuMillicores:'CPU', memoryMb:'Memory', latencyMs:'Latency', errorRate:'Error rate',
 throughputRps:'Throughput', cpuThrottledRatio:'CPU throttling', restarts:'Restarts', availability:'Availability'
}
const format=(v:number|null|undefined)=>v==null?'—':Number(v.toPrecision(4)).toString()

export function WorkloadAnomalies({uid,namespace,readOnly=false}:{uid:string;namespace:string;readOnly?:boolean}){
 const qc=useQueryClient()
 const [confirmed,setConfirmed]=useState(false)
 const path='/workloads/'+encodeURIComponent(uid)
 const query='?namespace='+encodeURIComponent(namespace)
 const key=['anomalies',uid,namespace]
 const evidence=useQuery({queryKey:key,queryFn:()=>call<Evidence>(path+'/anomalies'+query),
 retry:false,refetchInterval:60000})
 const capture=useMutation({mutationFn:()=>call(path+'/baselines'+query,{method:'POST',
 headers:{'Content-Type':'application/json'},body:JSON.stringify({healthy_window_confirmed:confirmed,range_seconds:3600})}),
 onSuccess:()=>{setConfirmed(false);qc.invalidateQueries({queryKey:key})}})
 const data=evidence.data
 return <section><h3>Statistical anomalies</h3>
 <p>Prometheus observations and Kubernetes lifecycle evidence · Baselines are workload-specific.</p>
 {evidence.isPending&&<p>Loading anomaly evidence…</p>}
 {evidence.error&&<p role="alert">{evidence.error.message}</p>}
 {data&&<>
 <p role="status">{data.is_anomalous?'Anomaly detected':'No persistent anomaly detected'} · Severity {format(data.severity)} · Telemetry {data.telemetry_state}</p>
 {data.lifecycle.map(e=><p key={e.reason}>Kubernetes failure · {e.reason}</p>)}
 <p>Threshold Z {data.policy.z_threshold} · {data.policy.consecutive} consecutive observations required for numeric alerts.</p>
 <div className="metric-grid">{Object.entries(data.metrics).map(([name,m])=><article className="metric-card" key={name}>
 <strong>{labels[name]||name}</strong><p>{m.status}{m.persistent?' · Persistent':''}</p>
 <p>Observed {format(m.observed)} {m.unit}</p>
 <small>Baseline {format(m.baseline?.mean)} ± {format(m.baseline?.std)} · {m.baseline?.count??0} samples</small>
 <p>Z {format(m.z_score)} · Streak {m.consecutive}</p>
 {m.timestamp!=null&&<small>Updated {new Date(m.timestamp*1000).toLocaleString()}</small>}
 </article>)}</div>
 {!readOnly&&<><label><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/> I confirm the entire past hour was healthy</label>
 <p><Button disabled={!confirmed||capture.isPending} onClick={()=>capture.mutate()}>Capture healthy baseline</Button></p></>}
 {capture.error&&<p role="alert">{capture.error.message}</p>}
 {capture.isSuccess&&<p>Baseline saved.</p>}
 </>}
 </section>
}
