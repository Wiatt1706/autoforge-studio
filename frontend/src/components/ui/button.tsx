import * as React from 'react'
import { Slot } from '@radix-ui/react-slot'
import { cva, type VariantProps } from 'class-variance-authority'
import { cn } from '../../lib/utils'

const buttonVariants = cva(
  'inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg text-[13px] font-medium leading-none transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1a73e8]/30 focus-visible:ring-offset-1 disabled:pointer-events-none disabled:opacity-45 active:scale-[0.985] select-none',
  {
    variants: {
      variant: {
        default: 'bg-[#18181b] text-white af-on-color shadow-sm hover:bg-[#27272a]',
        brand: 'bg-[#1a73e8] text-white af-on-color shadow-[0_1px_3px_rgba(26,115,232,0.28)] hover:bg-[#1557b0]',
        record: 'bg-[#dc2626] text-white af-on-color shadow-[0_1px_3px_rgba(220,38,38,0.3)] hover:bg-[#b91c1c]',
        recordSoft: 'bg-[#fef2f2] text-[#dc2626] border border-[#fecaca] hover:bg-[#fee2e2]',
        secondary: 'bg-[#f4f4f5] text-[#18181b] hover:bg-[#e4e4e7]',
        outline: 'bg-white text-[#27272a] border border-[#e4e4e7] shadow-[0_1px_2px_rgba(0,0,0,0.03)] hover:bg-[#fafafa] hover:border-[#d4d4d8]',
        ghost: 'text-[#52525b] hover:bg-[#f4f4f5] hover:text-[#18181b]',
        destructive: 'bg-[#fef2f2] text-[#dc2626] border border-[#fecaca] hover:bg-[#fee2e2]',
        tonalBlue: 'bg-[#eff6ff] text-[#1d4ed8] border border-[#bfdbfe] hover:bg-[#dbeafe]',
      },
      size: {
        default: 'h-9 px-4 py-2',
        sm: 'h-8 px-3 py-1.5 text-xs',
        xs: 'h-7 px-2.5 py-1 text-[11.5px] rounded-md',
        lg: 'h-10 px-5 py-2.5 text-sm rounded-xl',
        icon: 'h-8 w-8 p-0',
        iconSm: 'h-7 w-7 p-0 rounded-md',
      },
    },
    defaultVariants: {
      variant: 'outline',
      size: 'default',
    },
  }
)

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : 'button'
    return <Comp className={cn(buttonVariants({ variant, size, className }))} ref={ref} {...props} />
  }
)
Button.displayName = 'Button'

export { buttonVariants }
