import {render, screen, waitFor} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {afterEach, expect, test, vi} from 'vitest'
import {PrometheusSettings, WorkloadHistory} from './prometheus'

afterEach(()=>vi.unstubAllGlobals())
function mount(component:React.ReactNode){
 render(<QueryClientProvider client={new QueryClient({defaultOptions:{queries:{retry:false}}})}>{component}</QueryClientProvider>)
}

test('shows unconfigured history and requests selected range',async()=>{
 const fetchMock=vi.fn(async()=>({ok:true,json:async()=>({source:'prometheus',state:'not_configured',metrics:{}})}))
 vi.stubGlobal('fetch',fetchMock)
 mount(<WorkloadHistory uid="123" namespace="demo"/>)
 expect(await screen.findByText(/Configure Prometheus in Settings/)).toBeInTheDocument()
 await userEvent.setup().selectOptions(screen.getByLabelText('Chart time range'),'900')
 await waitFor(()=>expect(fetchMock).toHaveBeenCalledWith('/api/workloads/123/history?namespace=demo&range_seconds=900',undefined))
})

test('validates and saves endpoint',async()=>{
 const fetchMock=vi.fn(async(_path:string, options?:RequestInit)=>({ok:true,json:async()=>options?.method==='PUT'
 ?{state:'healthy',endpoint:'http://localhost:9090',series:{cpu:true}}
 :{state:'not_configured',endpoint:null,series:{}}}))
 vi.stubGlobal('fetch',fetchMock)
 mount(<PrometheusSettings/>)
 const user=userEvent.setup()
 await user.type(screen.getByLabelText('Prometheus endpoint'),'http://localhost:9090')
 await user.click(screen.getByRole('button',{name:'Validate and save'}))
 await waitFor(()=>expect(fetchMock).toHaveBeenCalledWith('/api/prometheus',expect.objectContaining({method:'PUT'})))
 expect(await screen.findByText(/cpu: available/)).toBeInTheDocument()
})
