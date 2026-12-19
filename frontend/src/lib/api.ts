export function csrfToken(){
 const cookie=document.cookie.split('; ').find(c=>c.startsWith('tm_csrf='))
 try{return cookie?decodeURIComponent(cookie.slice('tm_csrf='.length)):''}catch{return ''}
}
export async function apiFetch(input:RequestInfo|URL,options?:RequestInit){
 const token=csrfToken()
 const method=(options?.method||'GET').toUpperCase()
 let init=options
 if(token&&!['GET','HEAD','OPTIONS'].includes(method)){
  const headers=new Headers(options?.headers)
  headers.set('X-CSRF-Token',token)
  init={...options,headers}
 }
 const response=await fetch(input,init)
 if(response.status===401&&!String(input).match(/\/auth\/(login|setup)$/))window.dispatchEvent(new Event('session-expired'))
 return response
}
