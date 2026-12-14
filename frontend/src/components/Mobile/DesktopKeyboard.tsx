import { useEffect, useRef, useState, type RefObject } from 'react'
import { Bookmark, ChevronDown, ClipboardCopy, ClipboardPaste, CornerDownLeft, Delete, FileUp, Grid2X2, SendHorizontal, X } from 'lucide-react'
import { QuickPhrasesPanel } from './RemotePanels'
import type { useDesktopText } from './useDesktopText'

const modifiers=['Ctrl','Shift','Alt','Win']
const shortcutsRow=[
  ['复制','Ctrl','C'],['粘贴','Ctrl','V'],['全选','Ctrl','A'],
  ['撤销','Ctrl','Z'],['剪切','Ctrl','X'],['切换','Alt','Tab'],
]
const special=[
  ['left','←'],['up','↑'],['down','↓'],['right','→'],['delete','Del'],['space','空格'],
  ['home','Home'],['end','End'],['pageup','PgUp'],['pagedown','PgDn'],['insert','Ins'],['enter','回车'],
  ...Array.from({length:12},(_,i)=>['f'+(i+1),'F'+(i+1)]),
]
const rows=['1234567890','QWERTYUIOP','ASDFGHJKL','ZXCVBNM']
const physical:Record<string,string>={
  Escape:'esc',ArrowLeft:'left',ArrowRight:'right',ArrowUp:'up',ArrowDown:'down',' ':'space',
}
const basic=['esc','tab','backspace','enter']
const symbols="-=[]\\;',./`"
const printable=(key:string)=>/^[a-z0-9]$/i.test(key)||(key.length===1&&symbols.includes(key))
type Props={
  field:RefObject<HTMLInputElement>
  shortcuts:boolean
  batchText:boolean
  clipboardAllowed:boolean
  fileTransfer:boolean
  pcPreview:string
  text:ReturnType<typeof useDesktopText>
  ready:boolean
  close:()=>void
  send:(op:string,extra:object)=>boolean
  onCopied:()=>void
  onPullClipboard:()=>void
  onPastePhone:()=>Promise<boolean>
  onFastPaste:(value:string)=>Promise<boolean>
  onPickFiles:()=>void
}

// Only complete chords enter the reliable channel. The PC releases each key
// in reverse order, even when the mobile keyboard closes during a shortcut.
export function DesktopKeyboard({
  field,shortcuts,batchText,clipboardAllowed,fileTransfer,pcPreview,
  text,ready,close,send,onCopied,onPullClipboard,onPastePhone,onFastPaste,onPickFiles,
}:Props) {
  const {draft,composing,sending,mode,realtime}=text
  const [mods,setMods]=useState<string[]>([])
  const [more,setMore]=useState(false)
  const [phrases,setPhrases]=useState(false)
  const [warning,setWarning]=useState('')
  const [feedback,setFeedback]=useState('')
  const [selecting,setSelecting]=useState(false)
  const timer=useRef(0)
  useEffect(()=>()=>clearTimeout(timer.current),[])
  const armed=mods.length>0
  const focus=()=>field.current?.focus({preventScroll:true})
  useEffect(()=>{
    if(!ready||armed||selecting||sending||!draft||!realtime)return
    const timer=window.setTimeout(()=>text.submit(batchText),220)
    return ()=>clearTimeout(timer)
  },[ready,armed,selecting,sending,draft,realtime,batchText,mode])
  function stroke(key:string,selected=mods){
    if(text.busy()){setWarning('请等待电脑确认文字');return}
    if(composing.current){setWarning('请先完成输入法选词');return}
    const ok=!selected.length&&basic.includes(key)
      ? send('key',{key})
      : shortcuts&&send('chord',{modifiers:selected,key})
    if(ok&&selected.length===1&&selected[0]==='ctrl'&&(key==='c'||key==='x')){
      onCopied()
    }
    setMods([])
    setWarning(ok?'':'画面未就绪，按键未发送')
    clearTimeout(timer.current)
    setFeedback(ok&&selected.length?[...selected,key].map(k=>k[0].toUpperCase()+k.slice(1)).join(' + '):'')
    timer.current=window.setTimeout(()=>setFeedback(''),900)
    focus()
  }
  function submit(){
    if(composing.current)return
    if(armed||!draft){stroke('enter');return}
    setWarning('')
    text.submit(batchText, shortcuts&&fileTransfer?onFastPaste:undefined)
    focus()
  }
  function arm(mod:string){
    if(composing.current){setWarning('请先完成输入法选词');return}
    setWarning('')
    setFeedback('')
    setMods(list=>list.includes(mod)?list.filter(k=>k!==mod):[...list,mod])
    focus()
  }

  return <section className="rf-typing" aria-label="电脑键盘">
    {(clipboardAllowed||shortcuts)&&<div className="rf-transfer-strip" onMouseDown={e=>e.preventDefault()}>
      {shortcuts&&<button type="button" className="rf-transfer-primary" disabled={!ready||sending}
        title="将手机剪贴板内容直接粘贴到电脑当前位置"
        onClick={()=>{setWarning('');void onPastePhone().finally(focus)}}>
        <ClipboardPaste size={14}/><span>粘贴手机</span>
      </button>}
      {clipboardAllowed&&<button type="button" disabled={!ready}
        title={pcPreview?`电脑剪贴板：${pcPreview}`:'读取电脑当前复制的内容到手机'}
        onClick={()=>{setWarning('');onPullClipboard();focus()}}>
        <ClipboardCopy size={14}/><span>{pcPreview?'复制：'+pcPreview:'取电脑复制'}</span>
      </button>}
      {fileTransfer&&<button type="button" disabled={!ready}
        title="选择手机图片或文件传到电脑并加入剪贴板"
        onClick={()=>{setWarning('');onPickFiles()}}>
        <FileUp size={14}/><span>传文件</span>
      </button>}
      {shortcuts&&fileTransfer&&<button type="button" aria-pressed={phrases}
        title="仅保存在本机的常用短语，点一下直接粘贴"
        onClick={()=>{setPhrases(v=>!v);setMore(false);focus()}}>
        <Bookmark size={14}/><span>短语</span>
      </button>}
    </div>}
    {text.confirmed&&<div className="rf-text-modes" onMouseDown={e=>e.preventDefault()}>
      <div role="group" aria-label="文字输入方式">
        {(['auto','keys','paste'] as const).map(method=>
          <button key={method} type="button" disabled={sending||selecting||(method==='paste'&&!shortcuts)}
            aria-pressed={mode===method} onClick={()=>{
              text.setRealtime(false)
              text.setMode(method)
              setWarning('')
              focus()
            }}>{{auto:'自动',keys:'远程按键',paste:'远程粘贴'}[method]}</button>)}
      </div>
      <button type="button" aria-pressed={realtime} disabled={mode==='paste'||selecting}
        onClick={()=>{text.setRealtime(!realtime);focus()}}>实时输入</button>
    </div>}
    {shortcuts&&<div className="rf-key-panel" onMouseDown={e=>e.preventDefault()}>
      {phrases?<QuickPhrasesPanel disabled={!ready||sending} onSend={snippet=>{
        setWarning('')
        void onFastPaste(snippet).finally(focus)
      }}/>:more?<div className="rf-key-grid">
        {special.map(([key,label])=><button key={key} onClick={()=>stroke(key)}>{label}</button>)}
        {armed&&Array.from(symbols,key=><button key={key} onClick={()=>stroke(key)}>{key}</button>)}
      </div>:armed?<div className="rf-letters">
        {rows.map(row=><div key={row}>{Array.from(row,key=>
          <button key={key} onClick={()=>stroke(key.toLowerCase())}>{key}</button>)}</div>)}
      </div>:<div className="rf-key-grid rf-quick-keys">
        {shortcutsRow.map(([label,mod,key])=>
          <button key={key} aria-label={label+' '+mod+'+'+key}
            onClick={()=>stroke(key.toLowerCase(),[mod.toLowerCase()])}>
            <strong>{label}</strong><span>{mod}+{key}</span>
          </button>)}
      </div>}
    </div>}
    <div className="rf-key-strip" onMouseDown={e=>e.preventDefault()}>
      {shortcuts&&modifiers.map(label=>{
        const mod=label.toLowerCase()
        return <button key={mod} aria-pressed={mods.includes(mod)} onClick={()=>arm(mod)}>{label}</button>
      })}
      <button onClick={()=>stroke('esc')}>Esc</button>
      <button onClick={()=>stroke('tab')}>Tab</button>
      <button aria-label="退格" onClick={()=>stroke('backspace')}><Delete size={17}/></button>
      {shortcuts?<button aria-label="更多按键" aria-pressed={more} onClick={()=>{setMore(!more);setPhrases(false);focus()}}><Grid2X2 size={17}/></button>:
        <button aria-label="回车" onClick={()=>stroke('enter')}><CornerDownLeft size={17}/></button>}
    </div>
    <form onSubmit={e=>{e.preventDefault();submit()}}>
      <input ref={field} className="rf-type-input" autoComplete="off" autoCapitalize="off" autoCorrect="off"
        spellCheck={false} enterKeyHint="send" aria-label="电脑输入"
        placeholder={armed?mods.map(s=>s[0].toUpperCase()+s.slice(1)).join(' + ')+' + …':'在电脑当前焦点输入'}
        value={armed?'':draft}
        onPaste={e=>{
          if(armed||!shortcuts||!fileTransfer)return
          const clip=e.clipboardData?.getData('text/plain')||''
          if(clip&&(/[\r\n]/.test(clip)||Array.from(clip).length>128)){
            e.preventDefault()
            setWarning('')
            void onFastPaste(clip).finally(focus)
          }
        }}
        onCompositionStart={()=>{composing.current=true;setSelecting(true)}}
        onCompositionEnd={e=>{
          setSelecting(false)
          composing.current=false
          if(!armed)text.compositionEnd(e.currentTarget.value)
          if(armed && e.data && printable(e.data))stroke(e.data.toLowerCase())
        }}
        onKeyDown={e=>{
          if(e.nativeEvent.isComposing||composing.current||e.keyCode===229)return
          const held=shortcuts?[e.ctrlKey&&'ctrl',e.shiftKey&&'shift',e.altKey&&'alt',e.metaKey&&'win'].filter(Boolean) as string[]:[]
          const selected=[...new Set([...mods,...held])]
          const key=physical[e.key]||e.key.toLowerCase()
          const combo=armed||e.ctrlKey||e.altKey||e.metaKey||
            (e.shiftKey&&(basic.includes(key)||special.some(([k])=>key===k&&key!=='space')))
          if(shortcuts&&combo&&(printable(key)||basic.includes(key)||special.some(([k])=>key===k))){
            e.preventDefault()
            if(!e.repeat)stroke(key,selected)
          }else if(!draft&&!combo&&(basic.includes(key)||(shortcuts&&special.some(([k])=>key===k&&key!=='space')))){
            e.preventDefault()
            stroke(key)
          }
        }}
        onChange={e=>{
          const value=e.target.value
          setWarning('')
          if(!armed)text.change(value)
          else if(!composing.current&&printable(value))stroke(value.toLowerCase())
          else if(value&&!composing.current)setWarning('请点上方字母键完成组合')
        }}/>
      {armed?<button type="button" aria-label="取消组合键" onMouseDown={e=>e.preventDefault()} onClick={()=>{setMods([]);setWarning('');focus()}}><X size={18}/></button>:
        <button className="rf-type-send" type="submit" aria-label="输入" disabled={sending||!ready} onMouseDown={e=>e.preventDefault()}>
          {draft?<SendHorizontal size={19}/>:<CornerDownLeft size={19}/>}
        </button>}
      <button type="button" aria-label="收起键盘" onClick={close}><ChevronDown size={20}/></button>
    </form>
    {mode==='paste'&&<p>将覆盖电脑剪贴板，支持长文本与多行内容直接粘贴</p>}
    {sending?<output className="rf-key-feedback">等待电脑确认…</output>:
      warning||text.warning?<p role="alert">{warning||text.warning}</p>:armed&&mods.length===1&&mods[0]==='win'?
      <button className="rf-win-only" onMouseDown={e=>e.preventDefault()} onClick={()=>stroke('win',[])}>单按 Win 打开开始菜单</button>:
      !shortcuts?<p>当前仅授权基础按键，可在电脑「连接手机」中开启组合键</p>:null}
    {feedback&&<output className="rf-key-feedback">{feedback}</output>}
  </section>
}
