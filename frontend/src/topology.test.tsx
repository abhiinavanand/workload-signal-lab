import {render, screen} from '@testing-library/react'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {afterEach, expect, test, vi} from 'vitest'
import {Topology, TracingSettings} from './topology'

afterEach(()=>vi.unstubAllGlobals())
function mount(element:React.ReactNode){
 render(<QueryClientProvider client={new QueryClient({defaultOptions:{queries:{retry:false}}})}>{element}</QueryClientProvider>)
}
test('unavailable traces show an incomplete topology state',async()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>({state:'tracing_unavailable',nodes:[],edges:[],observed_traces:0})})))
 mount(<Topology/>)
 expect(await screen.findByText(/Topology is incomplete or unavailable/)).toBeInTheDocument()
})
test('tracing settings display connection state',async()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>({state:'healthy',endpoint:'http://localhost:16686',services:[]})})))
 mount(<TracingSettings/>)
 expect(await screen.findByText(/Status · healthy/)).toBeInTheDocument()
})
