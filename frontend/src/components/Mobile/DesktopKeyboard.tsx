import { useRef, useState, type RefObject } from 'react'
import { Check, ChevronDown, CornerDownLeft, Delete, SendHorizontal } from 'lucide-react'

const modifiers = ['Win','Ctrl','Shift','Alt']
const basic = [['esc','Esc'],['tab','Tab'],['backspace','退格'],['enter','回车']]
const extended = [['left','←'],['up','↑'],['down','↓'],['right','→'],['delete','Del'],['space','空格'],
  ['home','Home'],['end','End'],['pageup','PgUp'],['pagedown','PgDn'],['insert','Ins'],
  ...Array.from({length:12},(_,i)=>['f'+(i+1),'F'+(i+1)])]
type Props = {
  field:RefObject<HTMLInputElement>
  shortcuts:boolean
  close:()=>void
  send:(op:string,extra:object)=>boolean
}

// Compose text locally, including IME candidates. A modifier only arms the next
// shortcut here. Individual key-downs never cross the network.
export function DesktopKeyboard({field,shortcuts,close,send}:Props) {
  const [draft,setDraft]=useState('')
  const [mods,setMods]=useState<string[]>([])
  const [warning,setWarning]=useState('')
  const composing=useRef(false)
  const armed=mods.length>0
  const focus=()=>field.current?.focus({preventScroll:true})
  function stroke(key:string,selected=mods){
    const ok=selected.length||!basic.some(([k])=>k===key)
      ? shortcuts && send('chord',{modifiers:selected,key})
      : send('key',{key})
    setMods([])
    setWarning(ok?'':'画面未就绪，按键未发送')
    focus()
  }
  function submit(){
    if(armed)return
    if(!draft){stroke('enter');return}
    let left=draft
    for(const key of draft){
      if(!send('key',{key}))break
      left=left.slice(key.length)
    }
    setWarning(left?'连接不稳定，剩余文字未发送':'')
    setDraft(left)
    focus()
  }
  function arm(mod:string){
    if(composing.current)return
    setWarning('')
    setMods(list=>list.includes(mod)?list.filter(k=>k!==mod):[...list,mod])
    focus()
  }
  return <section className="rf-typing" aria-label="电脑键盘">
    <div className="rf-key-strip" onMouseDown={e=>e.preventDefault()}>
      {shortcuts&&modifiers.map(label=>{
        const mod=label.toLowerCase()
        return <button key={mod} aria-pressed={mods.includes(mod)} onClick={()=>arm(mod)}>{label}</button>
      })}
      {(shortcuts?[...basic,...extended]:basic).map(([key,label])=>
        <button key={key} aria-label={label} onClick={()=>stroke(key)}>
          {key==='backspace'?<Delete size={18}/>:key==='enter'?<CornerDownLeft size={18}/>:label}
        </button>)}
      {shortcuts&&<button onClick={()=>stroke('win',[])}>开始菜单</button>}
    </div>
    <form onSubmit={e=>{e.preventDefault();if(!composing.current)submit()}}>
      <input ref={field} className="rf-type-input" autoComplete="off" autoCapitalize="off" autoCorrect="off"
        spellCheck={false} enterKeyHint="send" maxLength={64} aria-label="电脑输入"
        placeholder={armed?'按字母、数字或上方按键':'在电脑当前焦点输入'}
        value={armed?'':draft}
        onCompositionStart={()=>{composing.current=true}}
        onCompositionEnd={()=>{composing.current=false}}
        onKeyDown={e=>{
          if(e.nativeEvent.isComposing||composing.current||e.keyCode===229)return
          if(armed&&/^[a-z0-9]$/i.test(e.key)){
            e.preventDefault()
            stroke(e.key.toLowerCase())
          }else if(e.key==='Backspace'&&(armed||!draft)){
            e.preventDefault()
            stroke('backspace')
          }else if(e.key==='Enter'&&armed){
            e.preventDefault()
            stroke('enter')
          }
        }}
        onChange={e=>{
          const value=e.target.value
          setWarning('')
          if(!armed)setDraft(value)
          else if(composing.current)setWarning('请先切换到英文键盘，再输入组合键')
          else if(/^[a-z0-9]$/i.test(value))stroke(value.toLowerCase())
          else if(value)setWarning('请切换到英文键盘，或选择上方按键')
        }}/>
      {armed?<button type="button" aria-label="取消组合键" onMouseDown={e=>e.preventDefault()} onClick={()=>{setMods([]);setWarning('');focus()}}>取消</button>:
        <button className="rf-type-send" type="submit" aria-label="输入" onMouseDown={e=>e.preventDefault()}>
          {draft?<SendHorizontal size={19}/>:<CornerDownLeft size={19}/>}
        </button>}
      <button type="button" aria-label="收起键盘" onClick={close}><ChevronDown size={20}/></button>
    </form>
    {warning?<p role="alert">{warning}</p>:armed&&mods.length===1&&mods[0]==='win'?
      <button className="rf-win-only" onMouseDown={e=>e.preventDefault()} onClick={()=>stroke('win',[])}><Check size={14}/>单按 Win 打开开始菜单</button>:
      !shortcuts?<p>当前仅授权基础按键，重新配对可开启组合键</p>:null}
  </section>
}
