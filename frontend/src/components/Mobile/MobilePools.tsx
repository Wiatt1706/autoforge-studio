import { useState } from 'react'
import { ChevronRight, Database, Plus, RotateCcw } from 'lucide-react'
import { api } from '../../api/client'
import { t } from '../../locale'
import type { DevicePage, DeviceState } from './useMobileSync'
import type { DeviceActions } from './useDeviceActions'

interface Props {
  page: DevicePage
  device: DeviceState
  navigate: (page: DevicePage) => void
  actions: DeviceActions
}

export function MobilePools({page, device, navigate, actions}: Props) {
  const [text, setText] = useState('')
  const {pools, pool} = device
  const {enabled, sending, submit, toast} = actions
  const busy = sending.has('pool')
  if (!page.poolId) return <section>
    <div className="mc-heading"><h2>{t('数据池','Data pools')}</h2></div>
    <div className="mc-card mc-list">
      {pools?.map(item => <button className="mc-row" key={item.id}
        onClick={() => navigate({...page, poolId:item.id, poolPage:1})}>
        <span className="mc-tile"><Database/></span>
        <span className="mc-copy">
          <strong>{item.name}</strong>
          <small>{item.mode === 'consume_once' ? t('用完即消','Single use') : item.mode === 'cycle' ? t('循环','Cycle') : t('随机','Random')}
            {' · '}{t('可用 ', 'Available ')}{item.available_count} / {item.total_count}</small>
          <progress value={item.available_count} max={item.total_count || 1}/>
        </span>
        <ChevronRight className="mc-next"/>
      </button>)}
      {!pools?.length && <div className="mc-empty"><Database/>
        {pools ? t('这台电脑还没有数据池','No data pools on this PC') : t('等待同步','Waiting for sync')}
      </div>}
    </div>
  </section>

  if (!pool || pool.id !== page.poolId) return <div className="mc-card mc-empty">
    {pool === null ? t('找不到这个数据池','Pool not found') : t('正在加载条目…','Loading items…')}
  </div>
  const current = pool.page ?? 1
  const pages = pool.pages ?? 1
  const change = (poolPage: number) => navigate({...page, poolPage})
  return <section>
    <div className="mc-heading mc-detail">
      <h2>{pool.name}</h2>
      <button className="mc-link" disabled={!enabled || busy || !pool.consumed_count} onClick={() => {
        if (!window.confirm(t('将已用条目全部恢复为可用？','Restore all used items?'))) return
        void submit('pool',async signal => {
          await api.resetPool(pool.id, {summary:true, signal})
          toast(t('已复原全部条目为可用','All items restored'))
        })
      }}><RotateCcw size={15}/>{t('复原已用','Reset used')}</button>
    </div>
    <div className="mc-card p-3 space-y-3">
      <textarea className="af-input" rows={3} value={text} disabled={busy}
        onChange={event => setText(event.target.value)}
        placeholder={t('粘贴新条目，每行一条或一个 JSON 对象','One item or JSON object per line')}/>
      <button className="af-btn-primary w-full min-h-11" disabled={!enabled || busy || !text.trim()} onClick={() =>
        submit('pool',async signal => {
          const result = await api.pushPoolItems(pool.id,{bulk_text:text,parse_json_lines:true},{summary:true,signal})
          setText('')
          toast(t('已追加 ', 'Added ') + result.added + t(' 条配置',' items'))
        })}>
        <Plus size={16}/>{t('补充入池','Add items')}
      </button>
    </div>
    <div className="mc-heading">
      <span>{t('可用 ', 'Available ')}{pool.available_count} / {pool.total_count}</span>
      {pages > 1 && <div className="flex items-center gap-2">
        <button className="mc-link" disabled={!enabled || current <= 1} onClick={() => change(current-1)}>{t('上一页','Previous')}</button>
        <span>{current} / {pages}</span>
        <button className="mc-link" disabled={!enabled || current >= pages} onClick={() => change(current+1)}>{t('下一页','Next')}</button>
      </div>}
    </div>
    <div className="mc-card mc-list">
      {pool.items?.map(item => <div className="mc-row mc-item" key={item.id}>
        <code className="min-w-0 flex-1 select-text">{item.raw_text}</code>
        <span className={'mc-label' + (item.status === 'available' ? ' is-green' : '')}>
          {item.status === 'available' ? t('待用','Ready') : t('已用','Used')}
        </span>
      </div>)}
      {!pool.items?.length && <div className="mc-empty">{t('暂无条目','No items')}</div>}
    </div>
  </section>
}
