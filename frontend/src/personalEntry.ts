if(window.isSecureContext && 'serviceWorker' in navigator){
  navigator.serviceWorker.register('/api/v1/today/offline.js',{scope:'/feature-02'})
    .catch(()=>{ /* Private browsing may disable service workers. The online view still works. */ })
}
