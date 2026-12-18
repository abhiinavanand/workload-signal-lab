import {render, screen, waitFor} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import {afterEach, expect, test, vi} from 'vitest'
import {errorMessage, IntegrationStatus} from './integrations'

afterEach(()=>vi.unstubAllGlobals())

test('independent health states and retry preserve actionable diagnostics',async()=>{
 const fetchMock=vi.fn(async()=>({ok:true,json:async()=>({context:'dev',integrations:{
  kubernetes:{state:'unavailable',message:'Kubernetes API timed out.',action:'Check Docker.',last_success:100},
  prometheus:{state:'healthy',message:'Endpoint is reachable.',last_success:100},
  jaeger:{state:'not_configured',message:'Configure this integration in Settings.',last_success:null}
 }})}))
 vi.stubGlobal('fetch',fetchMock)
 render(<QueryClientProvider client={new QueryClient()}><IntegrationStatus/></QueryClientProvider>)
 expect(await screen.findByText('Kubernetes API timed out. Check Docker.')).toBeInTheDocument()
 expect(screen.getByText('Configure this integration in Settings.')).toBeInTheDocument()
 await userEvent.setup().click(screen.getByRole('button',{name:'Retry connections'}))
 await waitFor(()=>expect(fetchMock.mock.calls.length).toBeGreaterThan(1))
})

test('formats structured Kubernetes errors',()=>{
 expect(errorMessage({message:'Permission denied.',action:'Check RBAC.'})).toBe('Permission denied. Check RBAC.')
})
