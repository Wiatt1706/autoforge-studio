(() => {
'use strict'
const $ = s => document.querySelector(s)
const stage = $('#stage'), dock = $('#dock'), orb = $('#orb'), panel = $('#panel')
const controls = $('#controls'), field = $('#prompt'), studio = $('#studio')
const cap = $('#capsule'), pointer = $('#pointer'), tip = $('#tip')
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
const paths = {
 expand:'M4 10V4h6M14 4h6v6M20 14v6h-6M10 20H4v-6',
 minus:'M5 12h14',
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

const native=window.__TAURI__?.core
if(native)document.documentElement.classList.add('native')
const side=$('#side'), title=$('#title'), tabs=$('#tabs'), picker=$('#picker')
const models=['自动','GPT-4o','DeepSeek','本地']
const storeKey='runfold.runo.preview.05'
const examples=[
 {messages:[['帮我看看今天的订单。','已核对 28 条订单。27 条已发货，还有 1 条需要补充运单号。','data'],
 ['这条订单要怎么处理？','可以运行「填写发货记录」。我会先定位订单 RF-0209，等你确认后再填入运单号。','flow']],draft:''},
 {messages:[['今天有哪些定时任务？','工作日 09:00 运行「每日订单汇总」。']],draft:''}
]
let chats=examples
try{
 const saved=JSON.parse(localStorage.getItem(storeKey))
 if(saved?.chats?.length && saved.chats[saved.current]){
  chats=saved.chats;conversation=saved.current
 }
}catch{}
const current=()=>chats[conversation]
function persist(){
 try{localStorage.setItem(storeKey,JSON.stringify({chats,current:conversation}))}
 catch{notify('当前环境不允许保存，记录仅保留到关闭页面')}
}
function useChat(i){
 conversation=i
 field.value=current().draft
 model=current().model||'自动'
 persist()
 show('chat')
}
let steps=[['读取订单','订单明细 · RF-0209'],['填写运单号','顺丰速运 · SF102457'],['保存发货记录','等待表格确认']]
let dailySteps=[['读取订单明细','订单数据池'],['按状态汇总','生成今日摘要']]
let record='待填写'
const orderFlow='填写发货记录',daily='每日订单汇总'
const isLeft=()=>anchor.x<W()/2
const duration=ms=>reduced?0:ms/rate
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms))
function animate(el,frames,ms,easing='cubic-bezier(.2,.8,.23,1)'){
 if(!reduced)el.animate(frames,{duration:duration(ms),easing})
}
function notify(text){
 clearTimeout(statusTimer)
 $('#status').textContent=text;$('#status').hidden=false
 statusTimer=setTimeout(()=>$('#status').hidden=true,2400)
}
function resetIdle(){
 clearTimeout(idle)
 if(opened&&!view&&!running&&!listening&&!field.value&&!drag&&document.activeElement!==field)
  idle=setTimeout(collapse,12000)
}
function stop(){
 session++
 clearTimeout(idle)
 if(listening)field.value=beforeVoice
 listening=running=false
 dock.classList.remove('boot','listening')
 field.readOnly=false
 $('#sheet').hidden=pointer.hidden=picker.hidden=$('#status').hidden=true
 document.querySelectorAll('.trail').forEach(t=>t.remove())
}
let frame, raf, windowOffset=null, expandLeft=false
const wide=()=>W()>=850
// Derive the shell, side pane and composer from a single interpolated frame.
function target(){
 const bw=width(), h=Math.min(746,H()-28), sw=Math.min(452,W()-28)
 anchor.x=clamp(anchor.x,44,W()-44);anchor.y=clamp(anchor.y,44,H()-44)
 const bLeft=clamp(anchor.x-(isLeft()?30:bw-30),14,W()-bw-14)
 if(!view)return {x:opened?bLeft:anchor.x-30,y:anchor.y-30,w:opened?bw:60,h:60,p:0,o:+opened,extra:0}
 const w=editor&&wide()?Math.min(1180,W()-28):sw
 const compact=running||view==='result'
 const height=compact?Math.min(310,Math.max(210,H()-270)):h
 const base=windowOffset||{x:bLeft+(isLeft()?0:bw-sw),y:anchor.y+30-height}
 const x=compact?(W()-w)/2:base.x-(expandLeft?w-sw:0)
 return {x:clamp(x,14,W()-w-14),y:compact?H()-height-14:clamp(base.y,14,H()-height-14),w,h:height,p:1,o:1,extra:w-sw}
}
function draw(f){
 frame=f
 const {x,y,w,h,p,o,extra}=f
 Object.assign(dock.style,{left:x+'px',top:y+'px',width:w+'px',height:h+'px'})
 dock.style.setProperty('--p',p)
 dock.style.setProperty('--open',o)
 dock.style.setProperty('--r',(30-10*p)+'px')
 Object.assign(side.style,{left:(expandLeft?extra:0)+'px',width:(w-extra)+'px'})
 Object.assign(studio.style,{left:(expandLeft?0:w-extra)+'px',width:(wide()?extra:w)+'px'})
 studio.style.opacity=wide()?Math.min(1,extra/175):1
}
function layout(ms=0){
 cancelAnimationFrame(raf)
 const from=frame,to=target(),time=duration(ms)
 const finish=()=>{
  dock.classList.remove('animating')
  dock.classList.toggle('window',!!view)
  studio.hidden=!editor
  draw(to)
  if(view==='chat')panel.scrollTop=panel.scrollHeight
 }
 if(!from||!time||Object.keys(to).every(k=>from[k]===to[k]))return finish()
 const start=performance.now()
 dock.classList.add('animating')
 if(view)dock.classList.add('window')
 if(editor)studio.hidden=false
 function tick(now){
  const t=clamp((now-start)/time,0,1)
  if(t===1)return finish()
  const ease=1-(1-t)**4*(1+3*t)
  const next={}
  for(const k in to)next[k]=from[k]+(to[k]-from[k])*ease
  draw(next)
  raf=requestAnimationFrame(tick)
 }
 raf=requestAnimationFrame(tick)
}
function sync(){
 dock.classList.toggle('open',opened)
 dock.classList.toggle('left',!expandLeft)
 dock.classList.toggle('wake',wake)
 dock.classList.toggle('ready',!!field.value.trim())
 dock.classList.toggle('compact',running||view==='result')
 dock.classList.toggle('editing',!!editor)
 controls.inert=!opened||running
 panel.inert=tabs.inert=title.inert=!view
 orb.disabled=!!view&&!field.value.trim()&&!running&&!listening
 orb.title=!opened?'展开输入框':running?'停止操作':listening?'结束收音':view||field.value?'发送指令':'收回悬浮球'
 orb.setAttribute('aria-label',orb.title)
 $('#model span').textContent=model
 $('#mic').classList.toggle('active',listening)
 field.placeholder=view?'输入消息，或用语音下达指令':'想让 Runo 做什么？'
 resetIdle()
}
function expand(focus=false){
 opened=true
 sync();layout(460)
 tip.textContent='点输入区或左侧展开图标，继续当前对话。'
 if(focus)field.focus()
}
function collapse(){
 stop()
 opened=false;view=editor=''
 field.blur()
 sync();layout(510)
 tip.textContent=wake?'唤醒已开启 · 你好'+name:'点球展开，或把它拖到桌面另一侧。'
}
const sections=[['chat','chat','对话'],['flow','flow','流程'],['data','data','数据'],['clock','clock','定时任务']]
function renderTitle(){
 $('#tools').innerHTML=tool('new','plus','新建对话')+tool('history','history','历史对话')+tool('settings','gear','设置')+tool('min','minus','收回输入框')+tool('close','close','收回悬浮球')
 $('#crumb').textContent=editor?' / 流程工作台':''
 tabs.innerHTML=sections.map(([id,k,t])=>button(id,icon(k)+t,id===view?'active':'')).join('')
}
function renderChat(){
 if(!current().messages.length)return '<div class="empty"><h2>今天想完成什么？</h2><p>告诉我任务，或选择已有流程。</p>'+button('flow',icon('flow')+'查看流程')+'</div>'
 return '<div class="divider">当前对话</div>'+current().messages.map(([q,a,k])=>{
 const card=k?'<div class="summary">'+icon(k)+'<div><b>'+(k==='flow'?orderFlow:'订单明细')+'</b><small>'+(k==='flow'?'3 个步骤':'28 条记录')+'</small></div>'+button(k,k==='flow'?'查看流程':'查看数据')+'</div>':''
 return '<div class="bubble text">'+escapeText(q)+'</div><div class="response text"><strong>Runo</strong>'+escapeText(a)+card+'</div>'
 }).join('')
}
function content(key){
 switch(key){
 case 'chat':return renderChat()
 case 'history':return '<h3>历史对话</h3>'+chats.map((chat,i)=>row('chat',escapeText(chat.messages[0]?.[0]?.slice(0,35)||'新对话'),chat.messages.length+' 轮'+(chat.draft?' · 有草稿':''),button('select'+i,i===conversation?'当前':'打开')+button('delete'+i,'删除','remove'))).join('')
 case 'flow':return '<h3>我的流程</h3>'+row('flow',orderFlow,'3 个步骤 · 发货管理',button('editFlow','编辑')+tool('run','play','运行发货流程'))+row('flow',daily,'2 个步骤 · 工作日 '+hour,button('editDaily','编辑')+tool('report','play','运行汇总'))
 case 'data':return '<h3>订单明细</h3><p class="muted">共 28 条记录，显示最近两条</p>'+records(true)+'<div class="actions">'+button('saveData','保存记录','primary')+'</div>'
 case 'clock':return '<h3>定时任务</h3>'+row('clock',daily,scheduled?'工作日 · 已启用':'已暂停',button('toggle',scheduled?'暂停':'启用'))+'<label class="row">执行时间<input type="time" class="field" id="hour" value="'+hour+'"></label><div class="actions">'+button('saveTime','保存时间','primary')+'</div>'
 case 'settings':return '<h3>模型与语音</h3>'+row('chat','当前会话模型','仅在预览中切换',button('models',model+icon('down')))+
  row('mic','语音唤醒','仅模拟，无麦克风访问','<input type="checkbox" id="wake" aria-label="语音唤醒" '+(wake?'checked':'')+'>')+
  '<label class="spaced">唤醒名称<input id="name" maxlength="10" class="field" value="'+escapeText(name)+'"></label>'+
  row('mouse','主人声纹识别','后续版本，当前未采集')+
  '<div class="actions">'+button('tryVoice','模拟唤醒')+button('apply','保存设置','primary')+'</div>'+
  (native?'<div class="actions">'+button('quit','退出桌面预览')+'</div>':'')
 case 'run':return '<h3>操作预览</h3><p>在模拟发货表的订单 RF-0209 中填写运单号 SF102457，随后保存。</p><div class="actions">'+button('chat','取消')+button('confirm','确认演示','primary')+'</div>'
 case 'progress':return '<div class="spaced"><strong id="progress">正在定位订单 RF-0209</strong>'+button('cancel','停止')+'</div>'
 case 'result':return '<div class="spaced"><strong>已保存 1 条发货记录</strong>'+button('chat','返回对话')+'</div>'
 }
}
function records(edit=false){
 return '<table><tr><th>订单编号</th><th>快递公司</th><th>运单号</th></tr><tr><td>RF-0208</td><td>顺丰速运</td><td>SF102456</td></tr><tr><td>RF-0209</td><td>顺丰速运</td><td>'+
 (edit?'<input class="field" style="width:100%" id="tracking" aria-label="运单号" maxlength="16" value="'+escapeText(record)+'">':escapeText(record))+'</td></tr></table>'
}

function show(key){
 const old=view
 if(key&&!view)expandLeft=anchor.x>=W()/2
 picker.hidden=true
 opened=true
 view=key
 if(!key)editor=''
 if(!running&&key!=='result')$('#sheet').hidden=true
 if(view){
  renderTitle()
  panel.innerHTML=content(key)
  panel.scrollTop=0
  if(old!==key)animate(panel,[{opacity:0,transform:'translateY(10px)'},{opacity:1,transform:'none'}],260)
 }
 sync();layout(old===view?350:510)
 tip.textContent=editor?'同窗编辑 · 返回流程可收起编辑区。':view?'历史按钮恢复对话，选择流程并点击编辑展开工作台。':'点输入区继续对话，点空球收回。'
}
function work(key){
 if(view!=='flow'||editor)return
 editor=key
 expandLeft=frame.x+frame.w/2>=W()/2
 const items=key==='editDaily'?dailySteps:steps
 studio.innerHTML='<div class="bar">'+tool('leave','back','返回流程')+'<strong>'+ (key==='editDaily'?daily:orderFlow)+'</strong>'+button('save','保存','primary')+'</div>'+
 '<div class="canvas"><div class="start">流程开始</div>'+items.map(([label,value],i)=>'<div class="connector"></div><label class="node">'+icon(['data','flow','check'][i])+'<span><small>0'+(i+1)+'　'+label+'</small><input aria-label="'+label+'" value="'+escapeText(value)+'"></span></label>').join('')+'<div class="connector"></div><div class="start">流程结束</div></div>'
 show('chat')
}
function leave(){
 editor=''
 show('flow')
}
function reply(q,text,k){
 current().messages.push([q,text,k])
 field.value=current().draft=''
 persist();show('chat')
}
function send(){
 const q=field.value.trim()
 if(!q)return view?undefined:collapse()
 if(/填写|填入|操作|点击|提交|excel|发货流程/i.test(q))return show('run')
 if(/定时|计划/.test(q))return reply(q,daily+' · 工作日 '+hour+'，目前'+(scheduled?'已启用。':'已暂停。'))
 if(/汇总|订单/.test(q))return reply(q,'订单明细里共有 28 条记录。最近一条 RF-0209 的运单号为「'+record+'」。','data')
 reply(q,'这是离线交互稿。可以试试「今天有哪些定时任务」或「填写发货记录」。')
}
function saveDraft(){
 current().draft=field.value;persist();sync()
}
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
 if(!opened)expand()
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
 field.readOnly=false;field.focus();saveDraft()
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
 editor='';running=true;field.readOnly=true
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
 current().messages.push([field.value,'已在模拟表格中保存发货记录 RF-0209。'])
 field.readOnly=false;field.value=current().draft='';persist()
 show('result')
 running=false
 sync()
 await wait(1650/rate)
 if(id===session){$('#sheet').hidden=true;if(view==='result')show('chat')}
}
function cancel(){
 const saved=$('#save').textContent==='已保存'
 stop();show('chat');notify(saved?'记录已保存，已结束演示':'已停止，未保存演示记录')
}
function settings(){
 name=$('#name').value.trim()||'如诺'
 wake=$('#wake').checked
}
function chooseModel(){
 if(!view)show('chat')
 picker.hidden=!picker.hidden
 picker.innerHTML=models.map((m,i)=>button('model'+i, m+(model===m?icon('check'):''),model===m?'active':'')).join('')
}
function act(action){
 if(action==='cancel')return cancel()
 if(running||listening)return
 if(action.startsWith('select'))return useChat(+action.slice(6))
 if(action.startsWith('delete')){
  const id=+action.slice(6)
  const btn=panel.querySelector('[data-action="'+action+'"]')
  if(btn.textContent==='删除'){btn.textContent='确认删除';return}
  chats.splice(id,1)
  if(!chats.length)chats.push({messages:[],draft:''})
  useChat(Math.max(0,conversation-(conversation>=id?1:0)))
  return show('history')
 }
 if(/^model[0-3]$/.test(action)){
  model=current().model=models[+action.at(-1)];persist();picker.hidden=true;sync()
  if(view==='settings')show('settings')
  return
 }
 switch(action){
  case 'quit':return native?.invoke('quit')
  case 'min':return show('')
  case 'close':return collapse()
  case 'new':chats.unshift({messages:[],draft:''});useChat(0);field.focus();return
  case 'editFlow':case 'editDaily':return work(action)
  case 'leave':return leave()
  case 'save':{
   const list=editor==='editDaily'?dailySteps:steps
   studio.querySelectorAll('.node input').forEach((input,i)=>list[i][1]=input.value)
   notify('已保存当前预览');return leave()
  }
  case 'saveData':record=$('#tracking').value.trim()||'待填写';return notify('已更新当前预览')
  case 'saveTime':hour=$('#hour').value||hour;return notify('已更新执行时间')
  case 'toggle':scheduled=!scheduled;return show('clock')
  case 'report':return reply('运行每日订单汇总','已汇总 28 条订单记录。','data')
  case 'confirm':return operate()
  case 'models':return chooseModel()
  case 'apply':settings();show('chat');return notify('已更新本页设置')
  case 'tryVoice':settings();return voice(true)
  default:return show(action)
 }
}
function startDrag(e){
 moved=false
 if(running||listening||e.button!==0||!e.target.closest('#grip,#orb,[data-grip]')||e.target.closest('[data-action]')||(view&&e.target.closest('#orb')))return
 drag={x:e.clientX,y:e.clientY,left:frame.x,top:frame.y,id:e.pointerId}
 clearTimeout(idle)
}
dock.addEventListener('pointerdown',startDrag)
window.addEventListener('pointermove',e=>{
 if(!drag||drag.id!==e.pointerId)return
 const dx=e.clientX-drag.x,dy=e.clientY-drag.y
 if(!moved&&Math.hypot(dx,dy)<4)return
 if(!moved)dock.setPointerCapture(e.pointerId)
 moved=true
 const w=frame.w,x=clamp(drag.left+dx,14,W()-w-14),y=clamp(drag.top+dy,14,H()-frame.h-14)
 if(view){
  windowOffset={x:x+(expandLeft?frame.extra:0),y}
  if(!editor)anchor={x:x+(x+w/2<W()/2?30:w-30),y:y+frame.h-30}
 }else{
  windowOffset=null
  anchor={x:x+(x+w/2<W()/2?30:w-30),y:y+30}
 }
 layout()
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
$('#more').onclick=()=>{if(!running&&!listening)show('chat')}
$('#model').onclick=()=>{if(!running&&!listening)chooseModel()}
$('#mic').onclick=()=>{if(!running)listening?finishVoice():voice()}
field.oninput=saveDraft
field.onclick=()=>{if(!view&&!listening)show('chat')}
field.onblur=field.onfocus=resetIdle
field.onkeydown=e=>{
 if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&!running&&!listening){e.preventDefault();send()}
}
stage.addEventListener('click',e=>{
 if(!e.target.closest('#model,#picker,[data-action="models"]'))picker.hidden=true
 const el=e.target.closest('[data-action]')
 if(el)return act(el.dataset.action)
})
window.addEventListener('keydown',e=>{
 if(e.key!=='Escape'||e.isComposing)return
 if(!picker.hidden){picker.hidden=true;return}
 if(running)return cancel()
 if(listening)return finishVoice()
 if(editor)return leave()
 if(view&&view!=='chat')return show('chat')
 if(view)return show('')
 collapse()
})
async function playScene(next){
 stop()
 const id=session
 scene=next;windowOffset=null
 document.querySelectorAll('nav button').forEach(b=>{
  b.classList.toggle('active',b.dataset.scene===scene)
  b.setAttribute('aria-pressed',String(b.dataset.scene===scene))
 })
 view=editor='';opened=false
 studio.hidden=true
 anchor={x:next==='left'?W()*.12:next==='right'?W()*.88:W()/2+width()/2-30,y:next==='home'?H()*.75:H()*.71}
 field.value=current().draft;model=current().model||'自动'
 sync();layout()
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
  if(session===id&&!view&&!drag)show('chat')
 }else tip.textContent=next==='left'?'左端固定，输入框把球推到右端。点击空球原路收回。':'球停在右端，输入框向左伸展。点击空球收回。'
}
document.querySelector('nav').onclick=e=>{if(e.target.dataset.scene)playScene(e.target.dataset.scene)}
$('#replay').onclick=()=>playScene(scene)
$('#speed').onclick=()=>{
 rate=rate===1?.5:1
 $('#speed').textContent=rate+'×'
 playScene(scene)
}
window.addEventListener('resize',()=>{if(running)cancel();layout()})
playScene(native?'boot':'home')


// No additional WebView for the editor. Coalesce region changes if IPC lags.
if(native){
 let previous='',pending=false
 async function applyRegion(){
  const shapes=[dock,$('#sheet'),pointer,$('#status')].filter(el=>!el.hidden).map(el=>{
   const r=el.getBoundingClientRect(), pad=el===dock?12:5
   const diameter=el===dock?(frame.p?42:64):16
   return [r.left-pad,r.top-pad,r.right+pad,r.bottom+pad,diameter].map(v=>Math.round(v*devicePixelRatio))
  })
  const key=JSON.stringify(shapes)
  if(key!==previous&&!pending){
   pending=true
   try{await native.invoke('clip',{rects:shapes});previous=key}
   catch(e){console.error(e);await native.invoke('quit');return}
   finally{pending=false}
  }
  requestAnimationFrame(applyRegion)
 }
 applyRegion()
}

})()


