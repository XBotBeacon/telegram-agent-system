/* All server-provided text is rendered with textContent. */
const controlStyle=document.createElement('style');
controlStyle.textContent=`.control-heading{display:flex;align-items:center;justify-content:space-between;gap:20px}.control-heading p{max-width:750px;margin-top:5px}.levers{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:20px}.lever-card{background:#131d2b;border:1px solid #304055;border-radius:12px;padding:17px;display:flex;flex-direction:column;gap:9px}.lever-title{display:flex;justify-content:space-between;align-items:center;gap:12px}.lever-title h3{font-size:15px;margin:0}.lever-card p{font-size:13px;margin:0;min-height:40px}.lever-state{font-size:12px;color:#93a5bb}.lever-switch{padding:0;width:48px;min-width:48px;height:28px;border-radius:18px;background:#3a4555;position:relative;transition:background .15s}.lever-switch[aria-checked=true]{background:#aee5c6}.lever-switch:after{content:'';position:absolute;left:4px;top:4px;width:20px;height:20px;border-radius:50%;background:#f5f8fb;box-shadow:0 1px 4px #0005;transition:transform .15s}.lever-switch[aria-checked=true]:after{transform:translateX(20px);background:#173525}.lever-switch:focus-visible{outline:3px solid #88bcff;outline-offset:4px}.lever-switch:disabled{opacity:.5}.remote-panel{margin-top:30px;padding:0 22px 18px;background:#132239;border:1px solid #36587e;border-radius:12px}.remote-panel code{color:#c4e5ff;overflow-wrap:anywhere}.remote-entry{padding:10px 0;border-top:1px solid #30425d;font-size:13px}.remote-entry small{color:#9eb4ce;display:block}.relay-ok{color:#b9e7cf}.relay-warn{color:#ffd597}@media(max-width:900px){.levers{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:550px){.levers{grid-template-columns:1fr}.control-heading{display:block}}`;
document.head.append(controlStyle);
const presets=[
 ['College checklist','@anderdingus Audit my college application tasks against recent source emails. Separate confirmed requirements, conditional opportunities, resolved items and things that need a portal check. Give me the three most useful actions for this week with source links.'],
 ['Scholarship shortlist','@anderdingus Review recent scholarship emails and make a short eligibility and deadline table. Keep fee waivers separate. Flag any eligibility facts you need from me and avoid generic webinars.'],
 ['Roblox bug packet','@anderdingus Inspect the connected Roblox Studio state and console without changing the game. Make a bug investigation packet with likely causes, evidence to collect and a test plan. I will add a description of the bug here: '],
 ['UNLV project handoff','@anderdingus Turn the UNLV project notes I provide into a progress update, open questions and a next-session checklist. Keep unsupported claims out. My notes: '],
 ['Study plan','@anderdingus Use the class materials I provide and recent school emails to make a realistic study plan and practice questions. Confirm assessment dates from sources. My subject and available time: '],
 ['Prepare follow-up','@anderdingus Review my open follow-ups and draft the single most useful message for me to review. Do not send it. Explain the context and what information I still need.']
];
for(const [title,text] of presets){const b=document.createElement('button');b.type='button';b.className='secondary';b.textContent=title;b.onclick=()=>{document.querySelector('#request').value=text;document.querySelector('#request').focus();document.querySelector('#request').scrollIntoView({behavior:'smooth',block:'center'});};document.querySelector('#useful-presets').append(b);}
const localTools=document.createElement('section');
localTools.append(node('h2','Everyday tools · no AI'),node('p','Search saved records, collect source material, and manage follow-ups directly on this PC. Edit search words before queuing.','small'));
const localActions=node('div',null,'actions');
for(const [label,text] of [['Open checklist','/checklist'],['Search records','/find '],['Source packet','/pack '],['Local AI usage','/usage']]){
 const button=node('button',label,'secondary');button.type='button';button.onclick=()=>{document.querySelector('#request').value=text;document.querySelector('#request').focus();};localActions.append(button);
}
localTools.append(localActions);const usageText=node('p','Local usage counters start after this update.','small');usageText.id='python-usage';localTools.append(usageText);
document.querySelector('#command').before(localTools);
function node(tag,text,cls){const n=document.createElement(tag);if(text)n.textContent=text;if(cls)n.className=cls;return n;}
let controlBusy=false;
function stateText(f,s){
 if(!f.enabled)return 'OFF · paused';
 const key=f.key,health=f.health||{};
 if(health.state==='needs attention')return 'ON · needs attention'+(health.error?' ('+health.error+')':'');
 if(['voice','documents','roblox'].includes(key))return 'ON · ready when requested';
 if(key==='morning')return 'ON · daily at '+s.morning+' Pacific';
 if(key==='followup')return 'ON · daily at '+s.followups+' Pacific';
 if(key==='reminders')return 'ON · daytime reminders';
 if(key==='chat_relay')return 'ON · local Qwen answers · Codex '+(Date.now()/1000-(s.remote?.heartbeat||0)<900?'available for handoffs':'not running');
 if(key==='email_relay')return 'ON · '+(Date.now()/1000-(s.remote?.email_checked||0)<300?'Gmail relay connected':'waiting for Gmail check');
 if(key==='personal_mail')return 'ON · '+(s.local_gmail?.state==='connected'&&Date.now()/1000-s.local_gmail.at<600?'local Python Gmail · every 2 min':Date.now()/1000-(s.personal_bridge?.received||0)<7200?'Codex transport fallback · local Python parsing':'local Gmail sign-in needed');
 if(key==='mail_review')return 'ON · Python rules · no AI parsing';
 if(key==='calendar')return 'ON · '+(s.calendar_local?'local calendar connected':s.calendar_bridge?.connected?'connected through Codex · every 30 min':'waiting for calendar connection');
 if(key==='school_mail')return 'ON · '+(s.accounts.find(a=>a.label==='School')?.ok?'connected · every 10 min':'checking school connection');
 if(key==='news')return 'ON · hourly RSS checks';
 if(key==='notifications')return 'ON · delivering queued updates';
 return 'ON · '+(health.state||'listening');
}
async function refreshControls(){
 if(controlBusy)return;
 try{
  const response=await fetch('/api/state');if(!response.ok)throw Error('Worker unavailable');
  const {status:s}=await response.json();const rows=s.features||[];
  const usage=s.local_model_usage?.outcomes||{};
  document.querySelector('#python-usage').textContent='Local Ollama, last 30 days: '+(usage.generated?.count||0)+' generated · '+(usage.cache_hit?.count||0)+' reused drafts · '+(usage.generated?.input_tokens||0)+' input / '+(usage.generated?.output_tokens||0)+' output tokens. Codex account usage is separate.';
  document.querySelector('#enabled-count').textContent=rows.filter(x=>x.enabled).length+' / '+rows.length+' enabled';
  const cards=rows.map(f=>{
   const card=node('article',null,'lever-card'),head=node('div',null,'lever-title'),toggle=node('button',null,'lever-switch');
   toggle.type='button';toggle.setAttribute('role','switch');toggle.setAttribute('aria-checked',String(f.enabled));toggle.setAttribute('aria-label',f.title);
   toggle.onclick=async()=>{controlBusy=true;toggle.disabled=true;try{await post('/api/feature',{key:f.key,enabled:!f.enabled});f.enabled=!f.enabled;toggle.setAttribute('aria-checked',String(f.enabled));card.lastElementChild.textContent=stateText(f,s);document.querySelector('#notice').textContent=f.title+(f.enabled?' enabled.':' paused.');}catch(e){document.querySelector('#notice').textContent=e.message;}finally{toggle.disabled=false;controlBusy=false;refreshControls();}};
   head.append(node('h3',f.title),toggle);card.append(head,node('p',f.description),node('div',stateText(f,s),'lever-state'));return card;
  });
  // Avoid replacing a focused switch during the periodic refresh.
  if(!document.activeElement?.classList.contains('lever-switch'))document.querySelector('#levers').replaceChildren(...cards);
  const remote=s.remote||{},counts=remote.counts||{};const fresh=Date.now()/1000-(remote.heartbeat||0)<180;
  const health=document.querySelector('#relay-health');health.className=fresh?'small relay-ok':'small relay-warn';
  health.textContent=(fresh?'Codex heartbeat connected':'Waiting for Codex heartbeat')+' · '+(counts.pending||0)+' queued · '+(counts.processing||0)+' in progress · conversation mode '+(remote.chat_mode?'on':'off');
  document.querySelector('#remote-requests').replaceChildren(...(remote.recent||[]).map(r=>{
   const entry=node('div',null,'remote-entry');entry.append(node('small',r.id.slice(0,8)+' · '+r.channel+' · '+r.status),node('div',r.preview));if(r.reply)entry.append(node('small',r.reply));return entry;
  }));
 }catch(e){document.querySelector('#relay-health').textContent=e.message;}
}
refreshControls();setInterval(refreshControls,10000);
