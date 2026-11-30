(() => {
  if ('serviceWorker' in navigator && window.isSecureContext) {
    navigator.serviceWorker.register('/sw.js', {updateViaCache:'none'}).catch(error => console.warn('စွမ်းအားရှင် offline setup:', error.message));
  }
  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone;
  if (standalone || /OCDIAndroid|OCDIiOS/.test(navigator.userAgent)) return;
  const addLink = () => {
    const target = document.querySelector('.quick-links') || document.querySelector('.main-menu');
    if (!target || document.getElementById('ocdi-app-install-link')) return;
    const link = document.createElement('a'); link.id = 'ocdi-app-install-link';
    link.href = '/app/'; link.textContent = 'ဖုန်းအက်ပ် ထည့်သွင်းရန် / Install app';
    link.style.cssText = 'display:inline-block;font-size:15px;line-height:1.8;padding:8px 0;';
    if (target.tagName === 'UL') { const item = document.createElement('li'); item.append(link); target.append(item); }
    else target.append(link);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', addLink, {once:true});
  else addLink();
})();
/* News alerts are controlled from the Notifications navigation button. */
(() => {
 if (/OCDIAndroid/.test(navigator.userAgent)) return;
 const supported='serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
 let subscription=null,registration=null,busy=false,button=null,ready=null;
 const toast=message=>{let node=document.getElementById('news-push-toast');if(!node){node=document.createElement('div');node.id='news-push-toast';node.setAttribute('role','status');document.body.append(node);}node.textContent=message;clearTimeout(toast.timer);toast.timer=setTimeout(()=>node.remove(),6000);};
 const post=async(path,value)=>{const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({subscription:value}),credentials:'same-origin'});if(!response.ok)throw new Error('save_failed');};
 const render=()=>{if(!button)return;const enabled=!!subscription;button.disabled=busy;button.setAttribute('aria-checked',String(enabled));button.dataset.enabled=String(enabled);button.querySelector('.news-push-state').textContent=busy?'…':enabled?'ON':'OFF';button.title=enabled?'အသိပေးချက် ပိတ်ရန်':'အသိပေးချက် ဖွင့်ရန်';button.setAttribute('aria-label','သတင်းနှင့် သတင်းစာ အသိပေးချက် '+(enabled?'ON — ပိတ်ရန်':'OFF — ဖွင့်ရန်'));};
 const initialize=async()=>{if(!supported)return;registration=await Promise.race([navigator.serviceWorker.ready,new Promise((_,reject)=>setTimeout(()=>reject(new Error('worker_timeout')),12000))]);subscription=await registration.pushManager.getSubscription();render();if(subscription)post('/api/push/subscribe',subscription.toJSON()).catch(()=>{});};
 const toggle=async()=>{
  if(busy)return;
  if(!supported){toast('iPhone တွင် Home Screen အက်ပ်မှ ဖွင့်ပြီး အသိပေးချက်ကို အသုံးပြုပါ။');return;}
  // Ask only in the click handler, before awaiting service-worker readiness.
  const permission=Notification.permission==='default'?Notification.requestPermission():Promise.resolve(Notification.permission);
  busy=true;render();
  try{
   const granted=await permission;if(granted!=='granted'){toast('ဖုန်း သို့မဟုတ် Browser Settings တွင် အသိပေးချက်ကို Allow လုပ်ပေးပါ။');return;}
   await ready;
   subscription=await registration.pushManager.getSubscription();
   if(subscription){const current=subscription;await post('/api/push/unsubscribe',current.toJSON());const removed=await current.unsubscribe();if(!removed)throw new Error('unsubscribe_failed');subscription=null;toast('အသိပေးချက် OFF ဖြစ်ပါပြီ။');}
   else{const response=await fetch('/api/push/config',{cache:'no-store'});const config=await response.json();if(!response.ok||!config.enabled)throw new Error('not_ready');const raw=config.publicKey.replace(/-/g,'+').replace(/_/g,'/');const key=Uint8Array.from(atob(raw+'='.repeat((4-raw.length%4)%4)),c=>c.charCodeAt(0));const created=await registration.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:key});try{await post('/api/push/subscribe',created.toJSON());}catch(error){await created.unsubscribe();throw error;}subscription=created;toast('အသိပေးချက် ON ဖြစ်ပါပြီ။');}
  }catch(error){if(registration)try{subscription=await registration.pushManager.getSubscription();}catch{}toast('ချိတ်ဆက်မှုကို စစ်ပြီး ပြန်ကြိုးစားပါ။');}
  finally{busy=false;render();}
 };
 const attach=()=>{const item=document.getElementById('social-notification-item');if(!item)return false;if(document.getElementById('news-notification-toggle'))return true;item.hidden=false;item.classList.add('news-notification-group');button=document.createElement('button');button.id='news-notification-toggle';button.type='button';button.className='social-nav-button news-notification-toggle';button.setAttribute('role','switch');button.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M9 21h6"/><path class="news-bell-off" d="M4 4l16 16"/></svg><span>Notifications</span><span class="news-push-state">OFF</span>';button.addEventListener('click',toggle);item.prepend(button);const homeList=item.parentElement;const nav=document.querySelector('.nav-inner');if(nav){let slot=document.getElementById('news-mobile-notification-slot');if(!slot){slot=document.createElement('ul');slot.id='news-mobile-notification-slot';slot.className='news-mobile-notification-slot';nav.insertBefore(slot,nav.querySelector('.search-toggle'));}const media=matchMedia('(max-width:767px)');const profile=document.getElementById('social-profile-nav-item');const place=()=>{if(media.matches){if(profile)slot.append(profile);slot.append(item);}else{if(profile)homeList.append(profile);homeList.append(item);}};place();media.addEventListener?media.addEventListener('change',place):media.addListener(place);}const inbox=document.getElementById('social-notification-button');if(inbox){inbox.title='Comment / Reply အသိပေးချက်စာရင်း';inbox.setAttribute('aria-label','လူမှုအသိပေးချက်စာရင်း');}render();return true;};
 const start=()=>{document.getElementById('ocdi-push-settings')?.remove();window.SwanNewsPush={toggle};ready=initialize();ready.catch(()=>{});if(!attach()){const observer=new MutationObserver(()=>{if(attach())observer.disconnect();});observer.observe(document.body,{childList:true,subtree:true});}document.addEventListener('visibilitychange',()=>{if(!document.hidden&&registration)registration.pushManager.getSubscription().then(value=>{subscription=value;render();}).catch(()=>{});});};
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});else start();
})();
