// Keep the current editor intact when invoking quick capture from another page.
window.addEventListener('keydown',event=>{
  if(event.defaultPrevented||event.repeat||event.isComposing||!event.altKey||event.ctrlKey||event.metaKey||event.shiftKey||event.code!=='KeyN')return
  event.preventDefault()
  window.open('/feature-02?quick=1','_blank','noopener')
})
if(window.isSecureContext && 'serviceWorker' in navigator){
  navigator.serviceWorker.register('/api/v1/today/offline.js',{scope:'/feature-02'})
    .catch(()=>{ /* Private browsing may disable service workers. The online view still works. */ })
}
