import {render, screen, waitFor} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {afterEach, expect, test, vi} from 'vitest'
import {WorkloadAnomalies} from './anomalies'

afterEach(()=>vi.unstubAllGlobals())

test('shows evidence and requires healthy-window confirmation before capture',async()=>{
 const fetchMock=vi.fn(async(_path:string, options?:RequestInit)=>({ok:true,json:async()=>options?.method==='POST'
 ?{baselines:{}}:{metrics:{cpuMillicores:{metric:'cpuMillicores',unit:'mCPU',observed:150,status:'anomalous',
 z_score:8,severity:1,baseline:{mean:30,std:15,count:5},consecutive:3,persistent:true,timestamp:100}},
 lifecycle:[],severity:1,is_anomalous:true,telemetry_state:'available',policy:{consecutive:3,z_threshold:3}}}))
 vi.stubGlobal('fetch',fetchMock)
 render(<QueryClientProvider client={new QueryClient({defaultOptions:{queries:{retry:false}}})}>
 <WorkloadAnomalies uid="uid" namespace="demo"/></QueryClientProvider>)
 expect(await screen.findByText('Anomaly detected · Severity 1 · Telemetry available')).toBeInTheDocument()
 expect(screen.getByText('Observed 150 mCPU')).toBeInTheDocument()
 const button=screen.getByRole('button',{name:'Capture healthy baseline'})
 expect(button).toBeDisabled()
 await userEvent.setup().click(screen.getByRole('checkbox'))
 await userEvent.setup().click(button)
 await waitFor(()=>expect(fetchMock).toHaveBeenCalledWith('/api/workloads/uid/baselines?namespace=demo',
 expect.objectContaining({method:'POST',body:JSON.stringify({healthy_window_confirmed:true,range_seconds:3600})})))
 expect(await screen.findByText('Baseline saved.')).toBeInTheDocument()
})

test('renders missing telemetry without showing a zero measurement',async()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>({metrics:{memoryMb:{metric:'memoryMb',unit:'MiB',
 observed:null,status:'missing',z_score:null,severity:0,baseline:null,consecutive:0,persistent:false,timestamp:null}},
 lifecycle:[{reason:'OOMKilled',severity:0.95}],severity:0.95,is_anomalous:true,telemetry_state:'unavailable',
 policy:{consecutive:3,z_threshold:3}})})))
 render(<QueryClientProvider client={new QueryClient()}><WorkloadAnomalies uid="uid" namespace="demo"/></QueryClientProvider>)
 expect(await screen.findByText('Kubernetes failure · OOMKilled')).toBeInTheDocument()
 expect(screen.getByText('Observed — MiB')).toBeInTheDocument()
})
