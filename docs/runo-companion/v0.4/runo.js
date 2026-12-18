'use strict'
const $ = s => document.querySelector(s)
const stage = $('#stage'), dock = $('#dock'), orb = $('#orb'), panel = $('#panel')
const controls = $('#controls'), field = $('#prompt'), studio = $('#studio')
const cap = $('#capsule'), pointer = $('#pointer'), tip = $('#tip')
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
const paths = {
 replay:'M3 4v6h6 M3 10a9 9 0 1 1 2 8',
 mouse:'M5 9a7 7 0 0 1 14 0v6a7 7 0 0 1-14 0z M12 6v4',
 grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
 drag:'M8 5v.3M8 12v.3M8 19v.3M15 5v.3M15 12v.3M15 19v.3',
 mic:'M9 5a3 3 0 1 1 6 0v7a3 3 0 0 1-6 0zM5 10v2a7 7 0 0 0 14 0v-2M12 19v3',
 down:'m6 9 6 6 6-6', back:'M19 12H5m6-6-6 6 6 6', close:'M6 6l12 12M6 18 18 6',
 history:'M3 4v6h6M3 10a9 9 0 1 1 2 8M12 7v5l3 2',
 gear:'m10 2-.6 2.3-2 .9L5 4.5 2.5 9l1.9 1.7v2.6L2.5 15 5 19.5l2.4-.7 2 .9L10 22h4l.6-2.3 2-.9 2.4.7 2.5-4.5-1.9-1.7v-2.6L21.5 9 19 4.5l-2.4.7-2-.9L14 2zM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0',
 play:'M7 4 20 12 7 20z', external:'M14 4h6v6m0-6L10 14M10 5H4v15h15v-6',
 flow:'M3 3h7v6H3zM14 15h7v6h-7zM6 9v6q0 3 3 3h5M14 6h7m-3-3 3 3-3 3',
 data:'M3 4h18v16H3zM3 10h18M10 10v10M3 15h18',
 clock:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 7v5l4 2',
 check:'m4 12 5 5L20 6', chat:'M4 4h16v13H9l-5 4zM8 9h8M8 13h5',
 plus:'M12 5v14M5 12h14'
}
function icon(k){
 return `<i><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${k==='drag'?3:1.8}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[k]}"/></svg></i>`
}
document.querySelectorAll('[data-i]').forEach(i=>i.outerHTML=icon(i.dataset.i))
function art(k){
 const shapes = {
  flow:'<path d="M12 10v18q0 5 5 5h16M12 17h18" fill="none" stroke="#609dff" stroke-width="3"/><rect x="3" y="2" width="18" height="15" rx="5"/><rect x="27" y="10" width="14" height="13" rx="4" fill="#80c6ff"/><rect x="24" y="26" width="17" height="15" rx="5"/>',
  data:'<path d="M5 10h34v23c0 10-34 10-34 0z"/><path d="M5 21c0 10 34 10 34 0M5 30c0 10 34 10 34 0" fill="none" stroke="#d3efff" stroke-width="2"/><ellipse cx="22" cy="10" rx="17" ry="7" fill="#82c9ff" stroke="#dff7ff"/>',
  clock:'<rect x="3" y="6" width="35" height="33" rx="7"/><path d="M3 17h35v-5q0-6-7-6H10q-7 0-7 6Z" fill="#85caff"/><path d="M12 3v7m16-7v7" stroke="#2464ef" stroke-width="4" stroke-linecap="round"/><circle cx="31" cy="31" r="11" fill="#fff"/><path d="M31 24v7l4 3" fill="none" stroke="#2965ff" stroke-width="2.5" stroke-linecap="round"/>'
 }
 return `<svg viewBox="0 0 44 44" fill="url(#${k}Ink)" aria-hidden="true"><defs><linearGradient id="${k}Ink" x2=".65" y2="1"><stop stop-color="#61c3ff"/><stop offset="1" stop-color="#184aff"/></linearGradient></defs>${shapes[k]}</svg>`
}
const button = (action,text,cls='') => `<button class="${cls}" data-action="${action}">${text}</button>`
const tool = (action,key,label) => `<button class="icon" data-action="${action}" title="${label}" aria-label="${label}">${icon(key)}</button>`
const row = (key,name,sub,actions='') => `<div class="row">${icon(key)}<div><strong>${name}</strong><small>${sub}</small></div>${actions}</div>`
const escapeText = value => String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const clamp = (x,min,max) => Math.max(min,Math.min(x,max))
const W = ()=>stage.clientWidth, H = ()=>stage.clientHeight
const width = ()=>Math.min(484,W()-28)
let anchor = {x:0,y:0}, opened=false, view='', editor='', scene='home', rate=1
let session=0, idle, statusTimer, drag=null, moved=false, running=false, listening=false
let model='自动', wake=false, name='如诺', scheduled=true, hour='09:00', conversation=0
const historyList=[
 [['今天有几个定时任务？','今天有 1 个任务，工作日上午 09:00 自动汇总订单。']],
 [['上次发货处理得怎么样？','已核对 28 条发货记录，全部有运单号。']]
]
const models=['自动','GPT-4o','DeepSeek','本地']
const details=['根据任务选择已配置的模型','OpenAI · gpt-4o','DeepSeek · deepseek-chat','Ollama · qwen2.5:14b']
const isLeft = ()=>anchor.x<W()/2
const capLeft = ()=>clamp(anchor.x-(isLeft()?30:width()-30),14,W()-width()-14)
const duration = ms => reduced?0:ms/rate
function animate(el, frames, ms, ease='cubic-bezier(.2,.8,.23,1)'){
 if(!reduced) el.animate(frames,{duration:duration(ms),easing:ease})
}
function notify(text){
 const el=$('#status')
 clearTimeout(statusTimer)
 el.textContent=text; el.hidden=false
 statusTimer=setTimeout(()=>el.hidden=true,2500)
}
function resetIdle(){
 clearTimeout(idle)
 if(opened&&!view&&!running&&!listening&&!field.value&&!drag&&document.activeElement!==field){
  idle=setTimeout(()=>collapse(),12000)
 }
}
function stop(){
 session++
 document.querySelectorAll('.trail').forEach(t=>t.remove())
 if(listening) field.value=beforeVoice
 listening=false; running=false
 dock.classList.remove('listening','boot')
 field.readOnly=false
 pointer.hidden=true
 $('#sheet').hidden=true
 $('#status').hidden=true
 document.getAnimations().forEach(a=>{if(!(a instanceof CSSAnimation)) a.cancel()})
 clearTimeout(idle)
}
function position(animateMove=false){
 const old=dock.getBoundingClientRect()
 anchor.x=clamp(anchor.x,44,W()-44)
 anchor.y=clamp(anchor.y,44,H()-44)
 const w=opened?width():60
 let x=opened?capLeft():anchor.x-30
 let y=anchor.y-30
 panel.style.maxHeight=(H()-98)+'px'
 panel.classList.toggle('docked',!!editor)
 panel.style.setProperty('--room',(H()-158)+'px')
 if(editor){
  const wide=W()>=890
  x=wide?(isLeft()?14:W()-w-14):(W()-w)/2
  y=H()-74
  Object.assign(studio.style,{width:(wide?W()-w-42:w)+'px',left:(wide?(isLeft()?w+28:14):x)+'px',top:'14px',height:(wide?H()-28:H()-98)+'px'})
  panel.hidden=!wide
 }
 if(!panel.hidden) y=Math.max(y,panel.offsetHeight+24)
 if(running){x=(W()-w)/2;y=H()-76}
 Object.assign(dock.style,{left:x+'px',top:y+'px',width:w+'px'})
 if(animateMove){
  const area=stage.getBoundingClientRect()
  animate(dock,[{left:(old.left-area.left)+'px',top:(old.top-area.top)+'px',width:old.width+'px'},{left:x+'px',top:y+'px',width:w+'px'}],460,'cubic-bezier(.23,.79,.19,1)')
 }
}
function sync(){
 dock.classList.toggle('open',opened)
 dock.classList.toggle('chat',view==='chat')
 dock.classList.toggle('wake',wake)
 dock.classList.toggle('ready',!!field.value)
 $('#more').classList.toggle('active',!!view)
 $('#more').setAttribute('aria-expanded',String(!!view))
 controls.inert=!opened
 const label=!opened?'展开输入框':running?'停止操作':listening?'结束收音':field.value?'发送指令':'收回悬浮球'
 orb.title=label;orb.setAttribute('aria-label',label)
 cap.style.opacity=controls.style.opacity=opened?'1':'0'
 $('#model span').textContent=model
 $('#mic').classList.toggle('active',listening)
 resetIdle()
}
function expand(focus=false){
 if(opened)return
 opened=true
 position(true);sync()
 animate(cap,[{opacity:0},{opacity:1}],220)
 animate(controls,[{opacity:0,offset:0},{opacity:0,offset:.44},{opacity:1}],430)
 tip.textContent='拖动点阵移动组件，点击左侧四格查看工作空间。'
 if(focus)field.focus()
}
function collapse(){
 stop()
 opened=false;view=editor=''
 panel.hidden=studio.hidden=true
 field.blur()
 position(true);sync()
 animate(cap,[{opacity:1},{opacity:0}],350)
 tip.textContent=wake?'唤醒已开启 · 模拟唤醒词「你好'+name+'」':'拖动小球到任意一侧，再点一下展开。'
}
function topBar(title,content='',back='hub'){
 return `<div class="bar" data-grip>${back?tool(back,'back','返回'):'<img src="assets/Runfold.svg" alt="">'}<h2>${title}</h2>${content}${tool('hide','close','关闭卡片')}</div>`
}
const play = tool('run','play','运行发货流程')
const sections=[['flow','流程','2 个流程'],['data','数据','1 个数据池'],['clock','定时任务','1 个计划']]
const orderFlow='填写发货记录'
const daily='每日订单汇总'
function content(key){
 switch(key){
 case 'hub':return topBar('工作空间',tool('chat','chat','对话')+tool('history','history','历史对话')+tool('settings','gear','设置'),'')+
  '<div class="tiles">'+sections.map(([id,title,count])=>button(id,art(id)+'<strong>'+title+'</strong><small>'+count+'</small>')).join('')+'</div>'+
  '<div class="label">最近使用</div>'+row('flow',orderFlow,'今天 10:24 · 运行成功',play)+
  row('data','订单明细','28 条记录 · 今天 09:00 更新',button('data','查看'))+
  button('web',icon('external')+'打开网页工作台','link')
 case 'flow':return topBar('流程')+row('flow',orderFlow,'读取订单 · 填写运单号 · 保存',button('editFlow','编辑')+play)+row('flow',daily,'读取订单 · 汇总记录',button('editDaily','编辑')+tool('report','play','运行汇总'))
 case 'clock':return topBar('定时任务')+row('clock',daily,'工作日 '+hour+' · '+(scheduled?'已启用':'已暂停'),button('toggle',scheduled?'暂停':'启用')+button('editClock','编辑'))
 case 'data':return topBar('数据')+row('data','订单明细','28 条记录 · 展示最近 2 条',button('editData','编辑'))+records()
 case 'history':return topBar('历史对话',tool('new','plus','新建对话'))+historyList.map((arr,i)=>button('history'+i,icon('chat')+escapeText(arr[0]?.[0]?.slice(0,25)||'新对话'),'choice')).join('')
 case 'chat':return topBar('Runo',tool('new','plus','新建对话')+tool('history','history','历史对话'))+
  (historyList[conversation].map(([q,a])=>'<div class="bubble text">'+escapeText(q)+'</div><div class="response text"><strong><img src="assets/Runfold.svg" alt="">Runo</strong>'+escapeText(a)+'</div>').join('')||'<p>想先处理哪件事？</p>')+
  button('run','演示填写发货记录','link')
 case 'models':return topBar('本次会话模型','','hide')+models.map((m,i)=>button('model'+i,m+(model===m?icon('check'):''),'choice '+(model===m?'active':''))).join('')+button('settings',icon('gear')+'模型与语音设置','link')
 case 'settings':return topBar('模型与语音')+
  row('chat','会话模型',details[models.indexOf(model)],button('models',model+icon('down')))+
  row('mic','语音唤醒','仅模拟唤醒，不访问麦克风','<input type="checkbox" id="wake" aria-label="语音唤醒" '+(wake?'checked':'')+'>')+
  '<label class="spaced">唤醒名称<input id="name" class="field" maxlength="10" value="'+escapeText(name)+'"></label>'+
  row('mouse','主人声纹识别','后续版本 · 暂不采集声纹','<button disabled>未开放</button>')+
  '<div class="actions">'+button('tryVoice','模拟唤醒')+button('apply','保存设置','primary')+'</div>'
 case 'run':return topBar('操作预览')+'<p>将操作模拟表格，在订单 RF-0209 的运单号一栏填入 SF102457，然后保存记录。</p><div class="actions">'+button('hide','取消')+button('confirm','确认演示','primary')+'</div>'
 case 'progress':return '<div class="spaced"><strong id="progress">正在定位订单 RF-0209</strong>'+button('cancel','停止')+'</div>'
 case 'result':return '<div class="spaced"><strong>已保存 1 条发货记录</strong>'+button('hide','完成')+'</div>'
 }
}
let record='待填写'
function records(edit=false){
 return '<table><tr><th>订单编号</th><th>快递公司</th><th>运单号</th></tr><tr><td>RF-0208</td><td>顺丰速运</td><td>SF102456</td></tr><tr><td>RF-0209</td><td>顺丰速运</td><td>'+
 (edit?'<input class="field" style="width:100%" id="tracking" aria-label="运单号" maxlength="16" value="'+escapeText(record)+'">':escapeText(record))+'</td></tr></table>'
}
function show(key,move=true){
 if(!opened)expand()
 view=key
 if(key!=='chat'&&editor){editor='';studio.hidden=true}
 if(key!=='result'&&!running)$('#sheet').hidden=true
 panel.hidden=!key
 if(key){
  panel.innerHTML=content(key)
  panel.scrollTop=0
  animate(panel,[{opacity:0,transform:'translateY(13px) scale(.97)',clipPath:'inset(44% 0 0 round 24px)'},{opacity:1,transform:'none',clipPath:'inset(0 round 24px)'}],300)
 }
 position(move);sync()
 if(key==='chat')panel.scrollTop=panel.scrollHeight
 tip.textContent=key==='hub'?'选择功能卡片，或拖动标题栏移动整个组件。':key?'按 Esc 逐层返回，点击空白处收起卡片。':'输入指令，或点麦克风体验模拟转写。'
}
let steps=['读取订单 RF-0209','填入运单号 SF102457','保存记录']
function work(key){
 editor=key
 show('chat')
 studio.hidden=false
 const title=key==='editData'?'订单明细':key==='editClock'?'定时任务':key==='editDaily'?daily:orderFlow
 studio.innerHTML='<div class="bar"><img src="assets/Runfold.svg" alt=""><h2>Runfold 工作台 · 预览</h2>'+tool('leave','close','退出工作台')+'</div>'+
  '<div class="tabs">'+[['editFlow','流程'],['editData','数据'],['editClock','定时任务']].map(([id,t])=>button(id,t,id===key?'active':'')).join('')+'</div><h3>'+title+'</h3>'+
  (key==='editData'?records(true):key==='editClock'?'<label class="row">工作日汇总时间<input type="time" class="field" id="hour" value="'+hour+'"></label>':
  (key==='editDaily'?dailySteps:steps).map((s,i)=>'<label class="step"><b>0'+(i+1)+'</b><input style="width:100%" class="field" value="'+escapeText(s)+'"></label>').join(''))+
  '<div class="actions">'+button('leave','返回')+button('save','保存预览','primary')+'</div>'
 position()
 animate(studio,[{opacity:0,transform:'scaleX(.87)',transformOrigin:isLeft()?'left':'right'},{opacity:1,transform:'scaleX(1)'}],360)
 tip.textContent='工作台布局预览 · 修改仅在本页内有效。'
}
let dailySteps=['读取订单明细','按发货状态汇总']
function reply(q,text){
 historyList[conversation].push([q,text])
 field.value=''
 show('chat')
}
function send(){
 const q=field.value.trim()
 if(!q)return collapse()
 if(/填写|填入|操作|点击|提交|excel|发货流程/i.test(q))return show('run')
 if(/定时|计划/.test(q))return reply(q,daily+' · 工作日 '+hour+'，目前'+(scheduled?'已启用。':'已暂停。'))
 if(/汇总|订单/.test(q))return reply(q,'订单明细里共有 28 条记录。最近一条 RF-0209 的运单号为「'+record+'」。')
 reply(q,'这是离线交互稿。可以试试「今天有哪些定时任务」或「填写发货记录」。')
}
const wait = ms=>new Promise(resolve=>setTimeout(resolve,ms))
let beforeVoice=''
async function voice(waking=false){
 stop()
 const id=session
 beforeVoice=field.value
 if(waking){
  collapse()
  const wakeId=session
  dock.classList.add('wake')
  tip.textContent='模拟唤醒 · 你好'+name
  await wait(960/rate)
  if(wakeId!==session)return
  return voice()
 }
 show('')
 listening=true;dock.classList.add('listening');field.readOnly=true;sync()
 tip.textContent='模拟收音 · 再点麦克风停止，转写后可编辑。'
 const words='今天有哪些定时任务？'
 await wait(500/rate)
 for(let i=1;i<=words.length;i++){
  if(id!==session)return
  field.value=beforeVoice+words.slice(0,i)
  await wait(110/rate)
 }
 if(id!==session)return
 finishVoice()
}
function finishVoice(){
 session++
 listening=false;dock.classList.remove('listening')
 field.readOnly=false;field.focus();sync()
 tip.textContent='转写完成 · 可直接修改，点击 Pleat 05 发送。'
}
function center(el){
 const a=el.getBoundingClientRect(),b=stage.getBoundingClientRect()
 return [a.left+a.width/2-b.left,a.top+a.height/2-b.top]
}
async function fly(from,to,ms){
 const [x,y]=from,[u,v]=to
 const key=([a,b])=>({left:(a-6.5)+'px',top:(b+6.5)+'px'})
 const frames=Array.from({length:25},(_,i)=>{
  const p=i/24
  return key([x+(u-x)*p,y+(v-y)*p-56*Math.sin(Math.PI*p)])
 })
 Object.assign(pointer.style,key(to))
 pointer.hidden=false
 if(!reduced){
  const id=session, start=performance.now()
  let last=0
  function trail(now){
   if(id!==session||now-start>duration(ms))return
   if(now-last>24){
    const [a,b]=center(pointer), dot=document.createElement('span')
    dot.className='trail'
    Object.assign(dot.style,{left:(a-4)+'px',top:(b-4)+'px'})
    stage.appendChild(dot)
    const anim=dot.animate([{opacity:.55,scale:1},{opacity:0,scale:0}],{duration:duration(285)})
    anim.onfinish=()=>dot.remove()
    last=now
   }
   requestAnimationFrame(trail)
  }
  requestAnimationFrame(trail)
 }
 animate(pointer,frames,ms,'cubic-bezier(.36,.05,.18,1)')
 await wait(duration(ms)+20)
}
async function operate(){
 stop()
 const id=session
 running=true;field.readOnly=true
 field.value='填写发货记录'
 show('progress')
 $('#sheet').hidden=false
 $('#target').textContent=''
 $('#save').textContent='保存记录'
 tip.textContent='仅操作演示表格 · 点击停止或按 Esc 可随时中断。'
 await wait(620/rate)
 if(id!==session)return
 await fly(center(orb),center($('#target')),860)
 if(id!==session)return
 $('#progress').textContent='正在填写运单号'
 for(const c of 'SF102457'){
  if(id!==session)return
  $('#target').textContent+=c
  await wait(105/rate)
 }
 if(id!==session)return
 await fly(center($('#target')),center($('#save')),550)
 if(id!==session)return
 $('#save').textContent='已保存';record='SF102457'
 $('#progress').textContent='已保存，正在返回'
 animate($('#save'),[{scale:1},{scale:.93},{scale:1}],190)
 await wait(440/rate)
 if(id!==session)return
 await fly(center($('#save')),center(orb),820)
 if(id!==session)return
 pointer.hidden=true
 animate(orb,[{scale:1},{scale:1.13},{scale:.97},{scale:1}],380)
 field.readOnly=false;field.value=''
 show('result',false)
 running=false
 sync()
 await wait(1650/rate)
 if(id===session){$('#sheet').hidden=true;if(view==='result')show('')}
}
function cancel(){
 const saved=$('#save').textContent==='已保存'
 stop();show('');notify(saved?'记录已保存，已结束演示':'已停止，未保存演示记录')
}
function settings(){
 name=$('#name').value.trim()||'如诺'
 wake=$('#wake').checked
}
function act(action){
 if(action==='cancel')return cancel()
 if(running)return
 if(action.startsWith('history')&&action!=='history'){
  conversation=Number(action.slice(7));return show('chat')
 }
 if(/^model[0-3]$/.test(action)){
  model=models[Number(action.at(-1))];show('');return notify('本次会话 · '+model)
 }
 switch(action){
  case 'hide':return show('')
  case 'new':historyList.unshift([]);conversation=0;return show('chat')
  case 'web':case 'editFlow':case 'editData':case 'editClock':case 'editDaily':return work(action==='web'?'editFlow':action)
  case 'leave':{
   const page=editor==='editClock'?'clock':editor==='editData'?'data':'flow'
   editor='';studio.hidden=true;return show(page)
  }
  case 'save':{
   if(editor==='editData')record=$('#tracking').value.trim()||'待填写'
   else if(editor==='editClock')hour=$('#hour').value||hour
   else{
    const values=Array.from(studio.querySelectorAll('.step input'),i=>i.value)
    if(editor==='editFlow')steps=values
    else dailySteps=values
   }
   notify('已保存到当前预览');return act('leave')
  }
  case 'toggle':scheduled=!scheduled;return show('clock',false)
  case 'report':return reply('运行每日订单汇总','已汇总 28 条订单记录。')
  case 'confirm':return operate()
  case 'apply':settings();show('hub');return notify('已更新本页设置')
  case 'tryVoice':settings();return voice(true)
  default:return show(action)
 }
}
function startDrag(e){
 moved=false
 if(running||listening||editor||e.button!==0||!e.target.closest('#orb,#grip,[data-grip]')||e.target.closest('[data-action]'))return
 const box=dock.getBoundingClientRect()
 const r=stage.getBoundingClientRect()
 drag={x:e.clientX,y:e.clientY,left:box.left-r.left,top:box.top-r.top,id:e.pointerId}
 clearTimeout(idle)
}
dock.addEventListener('pointerdown',startDrag)
window.addEventListener('pointermove',e=>{
 if(!drag||drag.id!==e.pointerId)return
 const dx=e.clientX-drag.x,dy=e.clientY-drag.y
 if(!moved&&Math.hypot(dx,dy)<4)return
 if(!moved){
  dock.setPointerCapture(e.pointerId)
  dock.getAnimations().forEach(a=>a.cancel())
 }
 moved=true
 const w=opened?width():60
 const x=clamp(drag.left+dx,14,W()-w-14)
 anchor={x:x+(x+w/2<W()/2?30:w-30),y:drag.top+dy+30}
 position()
})
function endDrag(){
 if(!drag)return
 drag=null;resetIdle()
 setTimeout(()=>moved=false,0)
}
window.addEventListener('pointerup',endDrag)
window.addEventListener('pointercancel',endDrag)
orb.onclick=()=>{
 if(moved)return
 if(running)return cancel()
 if(listening)return finishVoice()
 if(!opened){stop();expand(true)}
 else send()
}
$('#more').onclick=()=>{if(!running&&!listening)show(view?'':'hub')}
$('#model').onclick=()=>{if(!running&&!listening)show(view==='models'?'':'models')}
$('#mic').onclick=()=>{if(!running)listening?finishVoice():voice()}
field.oninput=sync
field.onblur=field.onfocus=resetIdle
field.onkeydown=e=>{
 if(e.key==='Enter'&&!e.isComposing&&!running&&!listening){e.preventDefault();send()}
}
stage.addEventListener('click',e=>{
 const el=e.target.closest('[data-action]')
 if(el)return act(el.dataset.action)
 if(e.target===stage&&!running&&!listening&&view)show('')
})
window.addEventListener('keydown',e=>{
 if(e.key!=='Escape'||e.isComposing)return
 if(running)return cancel()
 if(listening)return finishVoice()
 if(editor)return act('leave')
 if(view)return show('')
 collapse()
})
async function playScene(next){
 stop()
 const id=session
 scene=next
 document.querySelectorAll('nav button').forEach(b=>{
  b.classList.toggle('active',b.dataset.scene===scene)
  b.setAttribute('aria-pressed',String(b.dataset.scene===scene))
 })
 view=editor='';opened=false
 panel.hidden=studio.hidden=true
 anchor={x:next==='left'?W()*.12:next==='right'?W()*.88:W()/2+width()/2-30,y:next==='home'?H()*.75:H()*.71}
 field.value=''
 sync();position()
 if(next==='voice')return voice(true)
 if(next==='operate'){
  expand();field.value='填写发货记录';sync()
  await wait(760/rate)
  if(session===id)return operate()
  return
 }
 tip.textContent=next==='home'?'Pleat 05 · 启动':'点击小球可手动展开'
 if(next==='home'||next==='boot'){
  dock.classList.add('boot')
  animate($('#mark'),[{opacity:0,transform:'translate(-36px,20px) scale(.65)'},{opacity:1,transform:'scale(1.6)'}],380)
  await wait(duration(540))
  if(session!==id)return
  dock.classList.remove('boot')
  animate($('#mark'),[{opacity:1,transform:'scale(1.6)'},{opacity:0,transform:'scale(.75)'}],350)
  animate(orb.querySelector('img'),[{opacity:0,scale:.6},{opacity:1,scale:1.06},{opacity:1,scale:1}],420)
 }
 await wait(duration(620))
 if(session!==id||drag)return
 expand()
 if(next==='boot'){
  tip.textContent='启动完成 · 试试文字或语音。空闲 12 秒后收回小球。'
  return
 }
 if(next==='home'){
  await wait(duration(550))
  if(session===id&&!view&&!field.value&&!drag)show('hub',false)
 }else tip.textContent=next==='left'?'左端固定，输入框把球推到右端。点击空球原路收回。':'球停在右端，输入框向左伸展。点击空球收回。'
}
document.querySelector('nav').onclick=e=>{if(e.target.dataset.scene)playScene(e.target.dataset.scene)}
$('#replay').onclick=()=>playScene(scene)
$('#speed').onclick=()=>{
 rate=rate===1?.5:1
 $('#speed').textContent=rate+'×'
 playScene(scene)
}
window.addEventListener('resize',()=>{if(running)cancel();position()})
playScene('home')
