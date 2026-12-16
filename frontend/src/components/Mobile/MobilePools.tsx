import { useState } from 'react'
import { ChevronRight, Database, Plus, RotateCcw } from 'lucide-react'
import { api } from '../../api/client'
import { t } from '../../locale'
import { hasLockedPoolRows, poolStates, reviewActions } from '../../utils/poolRows'
import { PageSkeleton } from './MobileShell'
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
  const [formCells, setFormCells] = useState<Record<string, string>>({})
  const [formMode, setFormMode] = useState(false)
  const {pools, pool} = device
  const {enabled, sending, submit, toast} = actions
  const busy = sending.has('pool')
  if (!page.poolId) return <section>
    <div className="mc-heading"><h2>{t('数据池','Data pools')} <span>{pools?.length}</span></h2></div>
    <div className="mc-card mc-list">
      {pools?.map(item => <button className="mc-row" key={item.id}
        onClick={() => navigate({...page, poolId:item.id, poolPage:1})}>
        <span className="mc-tile"><Database/></span>
        <span className="mc-copy">
          <strong>{item.name}</strong>
          <small>{item.mode === 'consume_once' ? t('用完即消','Single use') : item.mode === 'cycle' ? t('循环','Cycle') : t('随机','Random')}
            {(item.fields?.length || 0) > 0 ? ` · ${item.fields!.length}${t('列',' cols')}` : ''}
            {' · '}{t('可用 ', 'Available ')}{item.available_count} / {item.total_count}</small>
          <progress value={item.available_count} max={item.total_count || 1}/>
        </span>
        {!!item.review_count && <span className="mc-label is-amber">{poolStates.review} {item.review_count}</span>}
        <ChevronRight className="mc-next"/>
      </button>)}
      {!pools?.length && <div className="mc-empty"><Database/>
        {t('这台电脑还没有数据池','No data pools on this PC')}
      </div>}
    </div>
  </section>

  if (pool === null) return <div className="mc-card mc-empty">{t('找不到这个数据池','Pool not found')}</div>
  if (!pool || pool.id !== page.poolId) return <PageSkeleton label={t('正在加载条目…','Loading items…')}/>
  const current = pool.page ?? 1
  const pages = pool.pages ?? 1
  const editableFields = (pool.fields || []).filter(f => !['lookup', 'rollup', 'link'].includes(f.field_type))
  const change = (poolPage: number) => navigate({...page, poolPage})
  return <section>
    <div className="mc-heading mc-detail">
      <h2>{pool.name}</h2>
      <button className="mc-link" disabled={!enabled || busy || !pool.consumed_count || hasLockedPoolRows(pool)} onClick={() => {
        if (!window.confirm(t('将已用条目全部恢复为可用？','Restore all used items?'))) return
        void submit('pool',async signal => {
          await api.resetPool(pool.id, {summary:true, signal})
          toast(t('已复原全部条目为可用','All items restored'))
        })
      }}><RotateCcw size={15}/>{t('复原已用','Reset used')}</button>
    </div>
    <div className="mc-card p-3 space-y-3">
      {editableFields.length > 0 && (
        <div className="flex items-center justify-between text-xs text-slate-500">
          <span>{formMode ? t('按字段填写新行','Fill fields') : t('批量粘贴文本或 JSON','Bulk paste')}</span>
          <button type="button" className="mc-link" onClick={() => setFormMode(v => !v)}>
            {formMode ? t('切换批量粘贴','Switch to paste') : t('按列填表','Fill by column')}
          </button>
        </div>
      )}
      {formMode && editableFields.length > 0 ? (
        <div className="space-y-2">
          {editableFields.map(f => (
            <label key={f.id} className="block text-xs text-slate-600 space-y-1">
              <span>{f.name}</span>
              <input className="af-input" value={formCells[f.field_key] || ''} disabled={busy}
                onChange={e => setFormCells({...formCells, [f.field_key]: e.target.value})}
                placeholder={f.name} />
            </label>
          ))}
          <button className="af-btn-primary w-full min-h-11" disabled={!enabled || busy || !Object.values(formCells).some(v => v.trim())}
            onClick={() => submit('pool', async () => {
              await api.createPoolRow(pool.id, formCells)
              setFormCells({})
              toast(t('已新增一行','Row added'))
            })}>
            <Plus size={16}/>{t('新增一行','Add row')}
          </button>
        </div>
      ) : (
        <>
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
        </>
      )}
    </div>
    <div className="mc-heading">
      <span>{t('可用 ', 'Available ')}{pool.available_count} / {pool.total_count}
        {!!pool.review_count && <span className="mc-label is-amber ml-1">{poolStates.review} {pool.review_count}</span>}
      </span>
      {pages > 1 && <div className="flex items-center gap-2">
        <button className="mc-link" disabled={!enabled || current <= 1} onClick={() => change(current-1)}>{t('上一页','Previous')}</button>
        <span>{current} / {pages}</span>
        <button className="mc-link" disabled={!enabled || current >= pages} onClick={() => change(current+1)}>{t('下一页','Next')}</button>
      </div>}
    </div>
    <div className="mc-card mc-list">
      {pool.items?.map(item => item.status === 'review' ? (
        <div className="mc-item px-3 space-y-1.5" key={item.review_id || item.id}>
          <span className="mc-label is-amber">{poolStates.review} #{item.seq}</span>
          {item.summary_fields?.length ? (
            <div className="break-all select-text">
              {item.summary_fields.map(field => <div key={field.key}>{field.name} · {field.text || '—'}</div>)}
            </div>
          ) : <code className="block break-all select-text whitespace-pre-wrap">{item.raw_text}</code>}
          <div className="text-slate-500 break-all">
            {item.claim_run_id && <div>{t('运行 ID', 'Run ID')} · {item.claim_run_id}</div>}
            {item.claim_step_id && <div>{t('步骤 ID', 'Step ID')} · {item.claim_step_id}</div>}
            {item.last_error && <div>{item.last_error}</div>}
          </div>
          <div>{t('本轮未确认完成，请先检查实际操作结果。', 'Completion was not confirmed. Check the actual result first.')}</div>
          <div className="flex flex-wrap items-center gap-x-4 justify-end">
            {(['release', 'complete'] as const).map(decision => {
              const action = reviewActions[decision]
              return <button type="button" key={decision} disabled={!enabled || busy || !item.review_id}
                className={decision === 'complete' ? 'af-btn-primary min-h-11' : 'mc-link'}
                onClick={() => {
                  const reviewId = item.review_id
                  if (!reviewId || !window.confirm(`${action.label} · ${pool.name} #${item.seq}\n${action.warning}`)) return
                  void submit('pool', async signal => {
                    await api.resolvePoolRow(pool.id, item.id, reviewId, decision, signal)
                    toast(action.success)
                  })
                }}>{action.label}</button>
            })}
          </div>
        </div>
      ) : <div className="mc-row mc-item" key={item.id}>
        {item.summary_fields?.length ? (
          <div className="min-w-0 flex-1 space-y-1">
            <strong className="block text-sm truncate">{item.summary_fields[0].text || `#${item.seq}`}</strong>
            <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-slate-500">
              {item.summary_fields.slice(1).map(sf => (
                <span key={sf.key} className="truncate">{sf.name}: {sf.text || '—'}</span>
              ))}
            </div>
          </div>
        ) : (
          <code className="min-w-0 flex-1 select-text">{item.raw_text}</code>
        )}
        {item.status === 'claimed' ? <span className="mc-label">{poolStates.claimed}</span> : <button type="button" disabled={!enabled || busy}
          onClick={() => submit('pool', async () => {
            await api.patchPoolRow(pool.id, item.id, { status: item.status === 'available' ? 'consumed' : 'available' })
          })}
          className={'mc-label' + (item.status === 'available' ? ' is-green' : '')}>
          {item.status === 'available' ? t('待用','Ready') : t('已用','Used')}
        </button>}
      </div>)}
      {!pool.items?.length && <div className="mc-empty">{t('暂无条目','No items')}</div>}
    </div>
  </section>
}
