import {apiFetch} from './lib/api'
import {useState} from 'react'
import {useMutation, useQuery} from '@tanstack/react-query'
import {Background, Controls, MarkerType, ReactFlow, type Edge, type Node} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import {Button} from './components/ui/button'

type Algorithm = {id:string; weights:Record<string,number>}
type Point = {timestamp:number; value:number}
type Candidate = {uid:string; name:string; namespace:string; rank:number; score:number;
 anomaly_score:number; raw_anomaly_score:number; propagation_score:number; temporal_score:number;
 role:string; affected:string[]; paths:string[][]; charts?:Record<string,Point[]>;
 evidence?:{metrics:Record<string,{baseline:{mean:number|null}|null; unit:string; status:string}>};
 events?:{reason:string; message:string}[]}
type Investigation = {id:string; algorithm:string; requested_algorithm:string; status:string;
 suspected_root:string|null; suspected_roots:string[]; candidates:Candidate[];
 nodes:{uid:string; name:string; namespace:string}[]; limitations:string[];
 topology_state:string; analysis_timestamp:number; window_seconds:number;
 coverage:{observed_workloads:number; discovered_workloads:number; verified_edges:number}}

async function call<T>(path:string, options?:RequestInit):Promise<T>{
 const r=await apiFetch('/api'+path,options)
 if(!r.ok){const b=await r.json().catch(()=>({}));throw new Error(typeof b.detail==='string'?b.detail:'Request failed')}
 return r.json()
}
const labels:Record<string,string> = {cpuMillicores:'CPU', memoryMb:'Memory', latencyMs:'Latency',
 errorRate:'Error rate', throughputRps:'Throughput', cpuThrottledRatio:'CPU throttling',
 restarts:'Restarts', availability:'Availability'}
const score=(v:number)=>v.toFixed(3)

function Chart({points,baseline,unit}:{points:Point[]; baseline:number|null; unit:string}){
 if(!points.length)return <p>No observations</p>
 const values=points.map(p=>p.value)
 if(baseline!=null)values.push(baseline)
 const lo=Math.min(...values), hi=Math.max(...values), first=points[0].timestamp, last=points.at(-1)!.timestamp
 const y=(v:number)=>72-64*(v-lo)/(hi-lo||1)
 const coords=points.map(p=>[8+284*(p.timestamp-first)/(last-first||1),y(p.value)])
 return <svg className="metric-plot" role="img" aria-label={'Observed values in '+unit} viewBox="0 0 300 80">
 {baseline!=null&&<line x1="8" x2="292" y1={y(baseline)} y2={y(baseline)} stroke="#b4a174" strokeDasharray="4 3"/>}
 {coords.map(([x,y],i)=>i===0?<circle key={i} cx={x} cy={y} r="2" fill="#91c9a5"/>:
 <line key={i} x1={coords[i-1][0]} y1={coords[i-1][1]} x2={x} y2={y} stroke="#91c9a5" strokeWidth="2"/>)}
 </svg>
}

export function InvestigationPage(){
 const algorithms=useQuery({queryKey:['rca-algorithms'],queryFn:()=>call<{default:string;algorithms:Algorithm[]}>('/rca/algorithms'),retry:false})
 const [algorithm,setAlgorithm]=useState('anomaly_topology'), [namespace,setNamespace]=useState('')
 const [selected,setSelected]=useState<string|null>(null)
 const run=useMutation({mutationFn:()=>call<Investigation>('/rca/investigations',{method:'POST',
 headers:{'Content-Type':'application/json'},body:JSON.stringify({algorithm,namespace:namespace.trim()||null})}),
 onSuccess:d=>setSelected(d.suspected_root)})
 const data=run.data
 const evidence=useQuery({queryKey:['rca-evidence',data?.id,selected],enabled:!!data?.id&&!!selected,
 queryFn:()=>call<Candidate>('/rca/investigations/'+data!.id+'/candidates/'+selected),retry:false})
 const name=(uid:string)=>{const n=data?.nodes.find(n=>n.uid===uid);return n?n.namespace+'/'+n.name:uid}
 const candidate=evidence.data
 const paths=candidate?.paths||[]
 const ids=[...new Set(paths.flat())]
 const nodes:Node[]=ids.map((uid,i)=>({id:uid,position:{x:i*210,y:0},data:{label:name(uid)},
 style:{background:'#202923',color:'#e5e9e6',border:'1px solid #86b998',width:175}}))
 const pairs=[...new Map(paths.flatMap(p=>p.slice(1).map((v,i)=>[p[i],v] as const))
 .map(([a,b])=>[a+'-'+b,{id:a+'-'+b,source:a,target:b,markerEnd:{type:MarkerType.ArrowClosed},
 style:{stroke:'#86b998'}} as Edge])).values()]
 return <><section><h3>RCA investigation</h3>
 <p>Run a read-only analysis over the same 15-minute observation window for every algorithm.</p>
 <form className="filters" onSubmit={e=>{e.preventDefault();run.mutate()}}>
 <select aria-label="RCA algorithm" value={algorithm} onChange={e=>setAlgorithm(e.target.value)}>
 {(algorithms.data?.algorithms||[]).map(a=><option key={a.id} value={a.id}>{a.id}{a.id===algorithms.data?.default?' (default)':''}</option>)}</select>
 <input aria-label="Investigation namespace" placeholder="All namespaces" value={namespace} onChange={e=>setNamespace(e.target.value)}/>
 <Button type="submit" disabled={run.isPending||!algorithms.data}>{run.isPending?'Analyzing…':'Run investigation'}</Button></form>
 {(algorithms.error||run.error)&&<p role="alert">{(algorithms.error||run.error)?.message}</p>}
 {data&&<><p role="status">{{localized:'Suspected causes identified',no_anomalies:'No anomalies detected',
 insufficient_baseline:'Insufficient baseline data',insufficient_evidence:'Insufficient evidence'}[data.status]||data.status}</p>
 <p>Algorithm · {data.algorithm} · {new Date(data.analysis_timestamp*1000).toLocaleString()}</p>
 {data.topology_state!=='available'&&<p>Missing topology · {data.topology_state}. Anomaly-only fallback applies.</p>}
 <p>Coverage · {data.coverage.observed_workloads}/{data.coverage.discovered_workloads} workloads · {data.coverage.verified_edges} verified edges</p>
 <h3>Suspected root causes</h3>
 {data.suspected_roots.length?data.suspected_roots.map(uid=><p key={uid}>{name(uid)}</p>):<p>No root cause identified.</p>}
 <h3>Ranked candidates</h3>
 {data.candidates.map(c=><p key={c.uid}><Button variant="link" onClick={()=>setSelected(c.uid)}>{c.rank}. {c.namespace}/{c.name}</Button>
 {' · '}Score {score(c.score)} · A {score(c.anomaly_score)} / P {score(c.propagation_score)} / T {score(c.temporal_score)} · {c.role}</p>)}
 <h3>Limitations</h3>{data.limitations.map(l=><p key={l}>{l}</p>)}</>}
 </section>
 {selected&&<section><h3>Candidate evidence · {name(selected)}</h3>
 {evidence.isPending&&<p>Loading evidence…</p>}{evidence.error&&<p role="alert">{evidence.error.message}</p>}
 {candidate&&<><h3>Supporting metrics</h3><div className="metric-grid">
 {Object.entries(candidate.charts||{}).map(([key,points])=>{const m=candidate.evidence?.metrics[key]
 return <article className="metric-card" key={key}><strong>{labels[key]||key}</strong>
 <small>{m?.status} · {m?.unit}</small><Chart points={points} baseline={m?.baseline?.mean??null} unit={m?.unit||''}/>
 <p>Baseline {m?.baseline?.mean??'Unavailable'}</p></article>})}</div>
 <h3>Kubernetes events</h3>{candidate.events?.length?candidate.events.map((e,i)=><p key={i}>{e.reason} · {e.message}</p>):<p>No matching events.</p>}
 <h3>Affected workloads</h3>{candidate.affected.length?candidate.affected.map(uid=><p key={uid}>{name(uid)}</p>):<p>No corroborated affected workloads.</p>}
 <h3>Observed dependency paths</h3>
 {nodes.length?<div className="flow"><ReactFlow nodes={nodes} edges={pairs} fitView nodesDraggable={false}><Background color="#354039"/><Controls showInteractive={false}/></ReactFlow></div>:<p>No supported path.</p>}
 <p>Paths show observed calls. Causation remains a hypothesis.</p></>}
 </section>}
 </>
}
