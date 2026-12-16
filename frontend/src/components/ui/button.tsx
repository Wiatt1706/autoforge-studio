import * as React from 'react'
import { Slot } from '@radix-ui/react-slot'
import { cva, type VariantProps } from 'class-variance-authority'
import { cn } from '../../lib/utils'

const buttonVariants = cva(
  'inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg text-[13px] font-medium leading-none transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30 focus-visible:ring-offset-1 disabled:pointer-events-none disabled:opacity-45 active:scale-[0.985] select-none',
  {
    variants: {
      variant: {
        default: 'bg-[var(--rf-ink)] text-white af-on-color shadow-sm hover:bg-[#27272a]',
        brand: 'bg-[var(--rf-accent)] text-white af-on-color shadow-[0_1px_3px_rgba(54,92,229,0.28)] hover:bg-[var(--rf-hover)]',
        record: 'bg-[#dc2626] text-white af-on-color shadow-[0_1px_3px_rgba(220,38,38,0.3)] hover:bg-[#b91c1c]',
        recordSoft: 'bg-[#fef2f2] text-[#dc2626] border border-[#fecaca] hover:bg-[#fee2e2]',
        secondary: 'bg-[var(--rf-canvas)] text-[color:var(--rf-ink)] hover:bg-[#e4e4e7]',
        outline: 'bg-white text-[color:var(--rf-ink)] border border-[color:var(--rf-edge)] shadow-[0_1px_2px_rgba(0,0,0,0.03)] hover:bg-[#fafafa] hover:border-[#d4d4d8]',
        ghost: 'text-[color:var(--rf-muted)] hover:bg-[var(--rf-canvas)] hover:text-[color:var(--rf-ink)]',
        destructive: 'bg-[#fef2f2] text-[#dc2626] border border-[#fecaca] hover:bg-[#fee2e2]',
        tonalBlue: 'bg-[var(--rf-tint)] text-[color:var(--rf-hover)] border border-[#c2d3ff] hover:bg-[#deeaff]',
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
