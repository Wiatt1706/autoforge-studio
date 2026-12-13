import { Crosshair, Crop, Globe, Smartphone, Database } from 'lucide-react'
import { Switch } from '../../ui/switch'
import { SimpleSelect } from '../../ui/select'
import type { StepFields } from './useStepFields'

export function AssistanceFields({
  step, p, form, updateParam, updateParams, busyTool, handlePickPoint, handleCropTemplate,
  handlePickWebElement, renderWindowPicker, loadAuxData, pools, breadcrumb,
}: StepFields) {
  return (
    <>
      {/* ---- Remote Human Assistance / Screenshot Feedback Inspector ---- */}
      {step.type === 'human_approval' && (
        <div className="space-y-3 p-3.5 rounded-xl bg-[#fafafa] border border-[#eceef2]">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-[#6d28d9]">
            <Smartphone className="w-4 h-4" /> 远程人工协助 / 区域截图反馈
          </div>
          {form.text('title', '通知标题', '', { className: "af-input", placeholder: "如：请查看截图并回复核对值 / 验证码 / 审批意见" })}
          <div>
            <label className="af-label">回复提示</label>
            <textarea rows={2} className="af-input text-xs" value={p.prompt ?? ''} onChange={(e) => updateParam('prompt', e.target.value)} />
          </div>
          <div className="grid grid-cols-2 gap-2.5">
            {form.select('approval_type', '回复方式', 'text_input', [
              { value: 'text_input', label: '文本回复并反写输入框' },
              { value: 'click_point', label: '手机直接点图回传坐标' },
              { value: 'confirm', label: '确认批准 / 拒绝' },
              { value: 'choice', label: '自定义按钮多选' },
            ])}
            {form.text('save_to', '反馈存入变量名', 'client_feedback')}
          </div>
          {p.approval_type === 'choice' && (
            <div>
              <label className="af-label">可选按钮（逗号分隔）</label>
              <input className="af-input text-xs" value={Array.isArray(p.options) ? p.options.join(', ') : p.options || ''} onChange={(e) => updateParam('options', e.target.value)} placeholder="继续提交, 跳过此单, 重新处理" />
            </div>
          )}
          {form.select('capture_mode', '发给手机端的截图范围', 'region', [
            { value: 'region', label: '框选区域' },
            { value: 'full_screen', label: '整个桌面屏幕' },
            { value: 'web_selector', label: '网页元素选择器（CDP 浏览器专用）' },
            { value: 'window', label: '指定桌面窗口' },
            { value: 'none', label: '不附带截图' },
          ])}
          {p.capture_mode === 'web_selector' && (
            <div className="space-y-1.5">
              <button onClick={() => handlePickWebElement('web_selector')} disabled={!!busyTool} className="af-btn-secondary w-full text-xs">
                <Globe className="w-3.5 h-3.5 text-[#4f46e5]" /> 从浏览器拾取目标截图元素
              </button>
              {form.text('web_selector', null, '', { placeholder: "例如 img.captcha-img 或 .verify-box" })}
            </div>
          )}
          {p.capture_mode === 'region' && (
            <div className="space-y-1.5">
              <button onClick={() => handleCropTemplate(false)} disabled={!!busyTool} className="af-btn-secondary w-full text-xs">
                <Crop className="w-3.5 h-3.5 text-[#d97706]" /> ✂ 框选发给手机的屏幕区域
              </button>
              {p.region && (
                <div className="text-[11px] font-mono text-[#0e7490]">
                  已框选：({p.region.left}, {p.region.top}) {p.region.width}×{p.region.height}
                </div>
              )}
            </div>
          )}
          {p.capture_mode === 'window' && renderWindowPicker('window_title', '截图窗口标题')}

          {p.approval_type === 'text_input' && (
            <div className="space-y-2.5 pt-3 border-t border-[#eceef2]">
              <div className="text-[11px] text-[#52525b]">
                回复存入 <code className="px-1 py-0.5 rounded bg-[#f5f3ff] text-[#6d28d9]">{`{{${p.save_to || 'client_feedback'}}}`}</code>
              </div>
              <div className="flex flex-wrap gap-3 text-xs text-[#27272a]">
                <label className="flex items-center gap-1.5">
                  {form.checkbox('auto_type_desktop')}
                  自动反写进桌面输入框
                </label>
                <label className="flex items-center gap-1.5">
                  {form.checkbox('clear_before')}
                  写入前清空(Ctrl+A)
                </label>
                <label className="flex items-center gap-1.5">
                  {form.checkbox('press_enter')}
                  写入后回车
                </label>
              </div>
              {p.auto_type_desktop && (
                <div className="p-2.5 rounded-xl bg-white border border-[#eceef2] space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] text-[#1d4ed8] font-medium">回填位置</span>
                    {p.target_x != null && p.target_y != null && (
                      <button
                        type="button"
                        onClick={() => updateParams({ target_x: null, target_y: null })}
                        className="text-[10.5px] text-[#71717a] hover:text-[#dc2626]"
                      >
                        清除定点
                      </button>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={() => handlePickPoint('approval_target')}
                    disabled={!!busyTool}
                    className="af-btn-secondary w-full text-xs"
                  >
                    <Crosshair className="w-3.5 h-3.5 text-[#0891b2]" />
                    {p.target_x != null && p.target_y != null
                      ? `重选目标输入分段 (${p.target_x}, ${p.target_y})`
                      : '拾取目标输入框位置（留空则在当前焦点写入）'}
                  </button>
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      type="number"
                      className="af-input font-mono text-xs"
                      placeholder="目标 X"
                      value={p.target_x ?? ''}
                      onChange={(e) => updateParam('target_x', e.target.value === '' ? null : Number(e.target.value))}
                    />
                    <input
                      type="number"
                      className="af-input font-mono text-xs"
                      placeholder="目标 Y"
                      value={p.target_y ?? ''}
                      onChange={(e) => updateParam('target_y', e.target.value === '' ? null : Number(e.target.value))}
                    />
                  </div>
                </div>
              )}
              {form.text('auto_input_selector', null, '', { placeholder: "可选：若为网页也可填 CSS 选择器自动反写" })}
            </div>
          )}

          {p.approval_type === 'click_point' && (
            <label className="flex items-center gap-1.5 text-xs text-[#3f3f46]">
              <input type="checkbox" checked={p.auto_click_point !== false} onChange={(e) => updateParam('auto_click_point', e.target.checked)} />
              收到手机端标点后，自动在桌面对应物理像素位置拟真点击！
            </label>
          )}

          <div className="grid grid-cols-2 gap-2">
            {form.number('timeout_sec', '等待超时(秒)', 300)}
            {form.select('on_reject', '拒绝时策略', 'fail', [
              { value: 'fail', label: '终止报错' },
              { value: 'skip_remaining', label: '结束本轮' },
              { value: 'continue', label: '继续执行' },
            ])}
          </div>
        </div>
      )}

      {/* ---- Consumable Data Pool Inspector ---- */}
      {(step.type === 'pool_pop' || step.type === 'pool_push') && (
        <div className="space-y-3 p-3.5 rounded-xl bg-[#fafafa] border border-[#eceef2]">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-xs font-semibold text-[#1d4ed8]">
              <Database className="w-4 h-4" /> 数据池
            </span>
            <button type="button" onClick={loadAuxData} className="text-[11px] text-[#2563eb] hover:underline">刷新</button>
          </div>
          <div>
            <label className="af-label">选择数据池</label>
            <SimpleSelect
              className="text-xs"
              value={p.pool_name || ''}
              onValueChange={(v) => updateParam('pool_name', v)}
              options={[
                { value: '', label: '-- 请选择配置数据池 --' },
                ...pools.map((pl) => ({
                  value: pl.name,
                  label: `${pl.name} [${pl.mode === 'consume_once' ? '用完即消' : pl.mode === 'cycle' ? '循环' : '随机'} · 余 ${pl.available_count} 条]`,
                })),
              ]}
            />
          </div>
          {step.type === 'pool_pop' ? (
            <>
              {breadcrumb?.some(({step: parent}) => ['loop', 'loop_list'].includes(parent.type)) &&
                pools.some(pl => [pl.name, pl.id].includes(p.pool_name) && pl.mode === 'consume_once') && (
                <label className="flex items-center justify-between gap-2 rounded-xl bg-blue-50 px-3 py-2 text-xs text-blue-800">
                  {p.fresh ? '额外消耗一条' : '同一轮复用同一条'}
                  <Switch checked={!p.fresh} onCheckedChange={v => updateParam('fresh', !v)} />
                </label>
              )}
              <div className="grid grid-cols-2 gap-2.5">
                {form.text('save_to', '存入变量', 'pool_item')}
                {form.select('on_empty', '池空时动作', 'skip_remaining', [
                  { value: 'skip_remaining', label: '优雅结束流程' },
                  { value: 'continue', label: '置空继续' },
                  { value: 'fail', label: '报错终止' },
                ])}
              </div>
              <div className="text-[11px] text-[#52525b] bg-white p-2.5 rounded-lg border border-[#eceef2] leading-relaxed">
                引用结果 <code>{'{{' + (p.save_to || 'pool_item') + '}}'}</code>
              </div>
            </>
          ) : (
            <div>
              <label className="af-label">要写入的值（文本或 JSON，支持 {'{{变量}}'}）</label>
              <textarea rows={3} className="af-input font-mono text-xs" value={p.value ?? ''} onChange={(e) => updateParam('value', e.target.value)} />
            </div>
          )}
        </div>
      )}
    </>
  )
}
