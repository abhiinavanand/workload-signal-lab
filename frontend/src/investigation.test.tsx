import {render, screen, waitFor} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {afterEach, expect, test, vi} from 'vitest'
import {InvestigationPage} from './investigation'

afterEach(()=>vi.unstubAllGlobals())

test('runs an explicit investigation and opens candidate evidence',async()=>{
 const candidate={uid:'a',name:'orders',namespace:'demo',rank:1,score:0.8,anomaly_score:0.8,
 raw_anomaly_score:0.8,propagation_score:0,temporal_score:1,role:'intrinsic_fault_candidate',
 affected:[],paths:[]}
 const fetchMock=vi.fn(async(path:string, options?:RequestInit)=>{
  let body:unknown
  if(path==='/api/rca/algorithms')body={default:'anomaly_topology',algorithms:[
   {id:'anomaly_topology',weights:{}},{id:'evidence_topology_aware',weights:{}}]}
  else if(options?.method==='POST')body={id:'run',algorithm:'evidence_topology_aware',
   requested_algorithm:'evidence_topology_aware',status:'localized',suspected_root:'a',
   suspected_roots:['a'],candidates:[candidate],nodes:[{uid:'a',name:'orders',namespace:'demo'}],
   limitations:['Scores are heuristics, not probabilities'],topology_state:'available',
   analysis_timestamp:100,window_seconds:900,coverage:{observed_workloads:1,discovered_workloads:1,verified_edges:1}}
  else body={...candidate,charts:{cpuMillicores:[{timestamp:100,value:150}]},
   evidence:{metrics:{cpuMillicores:{status:'anomalous',unit:'mCPU',baseline:{mean:30}}}},
   events:[{reason:'OOMKilled',message:'Container terminated'}]}
  return {ok:true,json:async()=>body}
 })
 vi.stubGlobal('fetch',fetchMock)
 render(<QueryClientProvider client={new QueryClient()}><InvestigationPage/></QueryClientProvider>)
 const user=userEvent.setup()
 await screen.findByRole('option',{name:'evidence_topology_aware'})
 await user.selectOptions(screen.getByLabelText('RCA algorithm'),'evidence_topology_aware')
 await user.type(screen.getByLabelText('Investigation namespace'),'demo')
 await user.click(screen.getByRole('button',{name:'Run investigation'}))
 expect(await screen.findByText('Suspected causes identified')).toBeInTheDocument()
 await waitFor(()=>expect(fetchMock).toHaveBeenCalledWith('/api/rca/investigations',
  expect.objectContaining({method:'POST',body:JSON.stringify({algorithm:'evidence_topology_aware',namespace:'demo'})})))
 expect(await screen.findByText('OOMKilled · Container terminated')).toBeInTheDocument()
 expect(screen.getByRole('img',{name:'Observed values in mCPU'})).toBeInTheDocument()
})

test('shows insufficient baseline and missing topology',async()=>{
 vi.stubGlobal('fetch',vi.fn(async(_path:string,options?:RequestInit)=>({ok:true,json:async()=>options?.method==='POST'
 ?{id:'r',algorithm:'anomaly_only',requested_algorithm:'anomaly_topology',status:'insufficient_baseline',
 suspected_root:null,suspected_roots:[],candidates:[],nodes:[],limitations:[],topology_state:'unavailable',
 analysis_timestamp:100,window_seconds:900,coverage:{observed_workloads:1,discovered_workloads:1,verified_edges:0}}
 :{default:'anomaly_topology',algorithms:[{id:'anomaly_topology',weights:{}}]}})))
 render(<QueryClientProvider client={new QueryClient()}><InvestigationPage/></QueryClientProvider>)
 await screen.findByRole('option',{name:/anomaly_topology/})
 await userEvent.setup().click(screen.getByRole('button',{name:'Run investigation'}))
 expect(await screen.findByText('Insufficient baseline data')).toBeInTheDocument()
 expect(screen.getByText(/Missing topology/)).toBeInTheDocument()
})
