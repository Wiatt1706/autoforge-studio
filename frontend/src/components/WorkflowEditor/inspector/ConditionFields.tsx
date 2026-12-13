import { Crop } from 'lucide-react'
import { SimpleSelect } from '../../ui/select'
import type { StepFields } from './useStepFields'

export function ConditionFields({ p, form, updateParam, handleCropTemplate, templates, busyTool }: StepFields) {
  const condType = (p.cond_type || 'expr') as 'var_check' | 'screen_text' | 'screen_image' | 'web_element' | 'expr'
  return (
    <div className="space-y-3 p-3.5 rounded-2xl bg-[#f8fafd] border border-[#e4e4e7]">
      <div className="flex items-center justify-between">
        <div className="text-xs font-semibold text-[#18181b]">分支规则</div>
        <label className="flex items-center gap-1.5 text-[11px] text-[#52525b] cursor-pointer">
          {form.checkbox('negate')}
          结果取反 (NOT)
        </label>
      </div>
      <div className="text-[11px] text-[#52525b] leading-relaxed">
        条件成立时执行「满足」，否则执行「否则」。
      </div>

      <div>
        <label className="af-label">判断依据</label>
        <SimpleSelect
          className="text-xs"
          value={condType}
          onValueChange={(v) => updateParam('cond_type', v)}
          options={[
            { value: 'var_check', label: '变量 / 当前卡片文字（如 card_text 包含/不包含）' },
            { value: 'screen_text', label: '屏幕或当前卡片内是否出现文字（实时 OCR）' },
            { value: 'screen_image', label: '屏幕或当前卡片内是否出现图标/图片' },
            { value: 'web_element', label: '网页元素是否存在 / 文本包含（CDP）' },
            { value: 'expr', label: '自定义 Python 条件表达式（高级）' },
          ]}
        />
      </div>

      {condType === 'var_check' && (
        <div className="space-y-2.5">
          <div className="grid grid-cols-2 gap-2">
            {form.text('var_name', '变量名（支持点路径）', 'card_text', { placeholder: "card_text / row.status" })}
            {form.select('op', '比较方式', 'contains', [
              { value: 'contains', label: '包含' },
              { value: 'not_contains', label: '不包含' },
              { value: 'contains_any', label: '包含任一词 (逗号隔开)' },
              { value: 'not_contains_any', label: '均不包含 (逗号隔开)' },
              { value: 'equals', label: '完全等于' },
              { value: 'not_equals', label: '不等于' },
              { value: 'not_empty', label: '非空' },
              { value: 'is_empty', label: '为空' },
              { value: 'gt', label: '数值 >' },
              { value: 'gte', label: '数值 ≥' },
              { value: 'lt', label: '数值 <' },
              { value: 'lte', label: '数值 ≤' },
              { value: 'regex', label: '正则匹配' },
            ])}
          </div>
          {!['not_empty', 'is_empty'].includes(p.op || 'contains') && (
            <div>
              <label className="af-label">目标内容（支持 {'{{变量}}'}）</label>
              {form.text('target', null, '', { className: "af-input text-xs", placeholder: "例如：在线, 活跃 或 已沟通" })}
            </div>
          )}
        </div>
      )}

      {condType === 'screen_text' && (
        <div className="space-y-2.5">
          {form.text('query', '检测关键词（逗号隔开，命中任一即成立）', '', { className: "af-input text-xs", placeholder: "例如：已沟通, 立即沟通, 验证码" })}
          <div className="grid grid-cols-2 gap-2">
            {form.select('match_mode', '判断条件', 'exists', [
              { value: 'exists', label: '出现该文字' },
              { value: 'not_exists', label: '未出现该文字' },
            ])}
            <div className="flex items-end pb-1.5">
              <label className="flex items-center gap-1.5 text-xs text-[#15803d] font-medium cursor-pointer">
                <input
                  type="checkbox"
                  checked={!!p.use_current_card_region}
                  onChange={(e) => updateParam('use_current_card_region', e.target.checked)}
                />
                仅查当前循环卡片内
              </label>
            </div>
          </div>
        </div>
      )}

      {condType === 'screen_image' && (
        <div className="space-y-2.5">
          <div className="flex items-center gap-2">
            <button type="button" onClick={() => handleCropTemplate(true)} disabled={!!busyTool} className="af-btn-primary py-1.5 px-3 text-xs">
              <Crop className="w-3.5 h-3.5" /> 框选判断模板
            </button>
            <label className="flex items-center gap-1.5 text-xs text-[#15803d] font-medium cursor-pointer">
              <input
                type="checkbox"
                checked={!!p.use_current_card_region}
                onChange={(e) => updateParam('use_current_card_region', e.target.checked)}
              />
              仅查当前卡片内
            </label>
          </div>
          {form.select('template', '图标/图片模板', '', [
            { value: '', label: '-- 选择或框选模板 --' },
            ...templates.map((t) => ({ value: t.filename, label: `${t.name} (${t.width}×${t.height})` })),
          ])}
          <div className="grid grid-cols-2 gap-2">
            {form.select('match_mode', null, 'exists', [
              { value: 'exists', label: '画面出现该图' },
              { value: 'not_exists', label: '画面未出现该图' },
            ])}
            {form.number('confidence', null, 0.82, { step: "0.02", min: 0.5, max: 0.98 })}
          </div>
        </div>
      )}

      {condType === 'web_element' && (
        <div className="space-y-2.5">
          {form.text('selector', '网页元素选择器 (CSS / XPath)', '', { placeholder: ".badge-online 或 button.chat" })}
          <div className="grid grid-cols-2 gap-2">
            {form.select('match_mode', null, 'exists', [
              { value: 'exists', label: '元素存在' },
              { value: 'not_exists', label: '元素不存在' },
              { value: 'text_contains', label: '元素文字包含' },
              { value: 'text_not_contains', label: '元素文字不含' },
            ])}
            <label className="flex items-center gap-1.5 text-xs text-[#15803d] font-medium cursor-pointer">
              <input
                type="checkbox"
                checked={!!p.within_current_card}
                onChange={(e) => updateParam('within_current_card', e.target.checked)}
              />
              限定当前卡片内
            </label>
          </div>
          {(p.match_mode === 'text_contains' || p.match_mode === 'text_not_contains') && (
            form.text('target', null, '', { className: "af-input text-xs", placeholder: "匹配文字内容" })
          )}
        </div>
      )}

      {condType === 'expr' && (
        form.text('expression', 'Python 条件表达式', '', { placeholder: "any(k in str(vars.get('card_text', '')) for k in ['在线'])" })
      )}
    </div>
  )
}
