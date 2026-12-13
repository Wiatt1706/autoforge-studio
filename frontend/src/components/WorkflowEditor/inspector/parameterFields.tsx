import type { InputHTMLAttributes, ReactElement } from 'react'
import { SimpleSelect, type SimpleSelectOption } from '../../ui/select'

type InputProps = Pick<InputHTMLAttributes<HTMLInputElement>, 'className' | 'placeholder' | 'step' | 'min' | 'max'>

function labeled(label: string | null, control: ReactElement) {
  return label === null ? control : <div><label className="af-label">{label}</label>{control}</div>
}

/** Bind a single parameter. Fields with coupled updates keep their own handlers. */
export function parameterFields(params: Record<string, any>, update: (key: string, value: any) => void) {
  return {
    text(key: string, label: string | null, fallback = '', props?: InputProps) {
      return labeled(label, <input className="af-input font-mono text-xs" {...props}
        value={params[key] ?? fallback} onChange={e => update(key, e.target.value)} />)
    },
    number(key: string, label: string | null, fallback: number | string, props?: InputProps) {
      return labeled(label, <input type="number" className="af-input font-mono text-xs" {...props}
        value={params[key] ?? fallback} onChange={e => update(key, Number(e.target.value))} />)
    },
    checkbox(key: string, defaultOn = false) {
      return <input type="checkbox" checked={defaultOn ? params[key] !== false : !!params[key]}
        onChange={e => update(key, e.target.checked)} />
    },
    select(key: string, label: string | null, fallback: string, options: SimpleSelectOption[]) {
      return labeled(label, <SimpleSelect className="text-xs" value={params[key] || fallback}
        onValueChange={value => update(key, value)} options={options} />)
    },
  }
}
