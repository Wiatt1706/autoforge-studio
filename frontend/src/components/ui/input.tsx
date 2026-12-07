import * as React from 'react'
import { cn } from '../../lib/utils'

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, type, ...props }, ref) => (
    <input
      type={type}
      className={cn(
        'flex h-8.5 w-full rounded-lg border border-[#e4e4e7] bg-white px-3 py-1.5 text-[13px] text-[#18181b] shadow-[0_1px_2px_rgba(0,0,0,0.02)] transition-colors placeholder:text-[#a1a1aa] hover:border-[#d4d4d8] focus:border-[#1a73e8] focus:outline-none focus:ring-2 focus:ring-[#1a73e8]/15 disabled:cursor-not-allowed disabled:opacity-50',
        className
      )}
      ref={ref}
      {...props}
    />
  )
)
Input.displayName = 'Input'

export const Textarea = React.forwardRef<HTMLTextAreaElement, React.TextareaHTMLAttributes<HTMLTextAreaElement>>(
  ({ className, ...props }, ref) => (
    <textarea
      className={cn(
        'flex min-h-[72px] w-full rounded-lg border border-[#e4e4e7] bg-white px-3 py-2 text-[13px] text-[#18181b] shadow-[0_1px_2px_rgba(0,0,0,0.02)] transition-colors placeholder:text-[#a1a1aa] hover:border-[#d4d4d8] focus:border-[#1a73e8] focus:outline-none focus:ring-2 focus:ring-[#1a73e8]/15 disabled:cursor-not-allowed disabled:opacity-50',
        className
      )}
      ref={ref}
      {...props}
    />
  )
)
Textarea.displayName = 'Textarea'
