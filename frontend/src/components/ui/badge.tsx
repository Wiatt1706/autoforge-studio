import * as React from 'react'
import { cva, type VariantProps } from 'class-variance-authority'
import { cn } from '../../lib/utils'

const badgeVariants = cva(
  'inline-flex items-center gap-1 whitespace-nowrap shrink-0 rounded-md border px-1.5 py-0.5 text-[11px] font-medium leading-none transition-colors select-none',
  {
    variants: {
      variant: {
        default: 'border-[#e4e4e7] bg-[#f4f4f5] text-[#3f3f46]',
        outline: 'border-[#e4e4e7] bg-white text-[#52525b]',
        blue: 'border-[#bfdbfe] bg-[#eff6ff] text-[#1d4ed8]',
        emerald: 'border-[#bbf7d0] bg-[#f0fdf4] text-[#15803d]',
        amber: 'border-[#fde68a] bg-[#fffbeb] text-[#b45309]',
        rose: 'border-[#fecaca] bg-[#fef2f2] text-[#dc2626]',
        violet: 'border-[#ddd6fe] bg-[#f5f3ff] text-[#6d28d9]',
        cyan: 'border-[#a5f3fc] bg-[#ecfeff] text-[#0e7490]',
      },
    },
    defaultVariants: {
      variant: 'default',
    },
  }
)

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement>, VariantProps<typeof badgeVariants> {}

export const Badge: React.FC<BadgeProps> = ({ className, variant, ...props }) => (
  <span className={cn(badgeVariants({ variant }), className)} {...props} />
)
