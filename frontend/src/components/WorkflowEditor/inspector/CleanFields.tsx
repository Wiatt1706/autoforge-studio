import { Switch } from '../../ui/switch'
import { SimpleSelect } from '../../ui/select'
import type { StepFields } from './useStepFields'

export function CleanFields({ p, updateParam, clipboard }: Pick<StepFields, 'p' | 'updateParam'> & { clipboard?: boolean }) {
  return (
    <>
      <div>
        <label className="af-label">结果清洗规则</label>
        <SimpleSelect
          className="text-xs"
          value={p.clean_mode || 'trim'}
          onValueChange={(v) => updateParam('clean_mode', v)}
          options={[
            { value: 'trim', label: '去除首尾空格（推荐）' },
            { value: 'single_line', label: '合并换行为单行' },
            { value: 'digits', label: '仅提取数字/金额' },
            { value: 'alnum', label: '仅提取编号/字母数字' },
            { value: 'raw', label: '保留原始内容' },
          ]}
        />
      </div>
      {clipboard && (
        <label className="flex items-center justify-between gap-2 p-2.5 rounded-xl bg-[#fafafa] border border-[#e4e4e7] text-xs text-[#27272a]">
          <span>提取后同步复制到剪贴板</span>
          <Switch checked={!!p.copy_to_clipboard} onCheckedChange={(v) => updateParam('copy_to_clipboard', v)} />
        </label>
      )}
    </>
  )
}
