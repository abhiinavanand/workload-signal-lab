import {forwardRef, type ButtonHTMLAttributes} from 'react'
import {cva, type VariantProps} from 'class-variance-authority'
import {cn} from '../../lib/utils'

const buttonVariants=cva('inline-flex items-center justify-center rounded-md text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-emerald-400 disabled:opacity-50', {
 variants:{variant:{default:'bg-emerald-900/40 text-emerald-100 hover:bg-emerald-900/70',ghost:'bg-transparent hover:bg-white/5',link:'bg-transparent text-emerald-300 hover:underline'}},
 defaultVariants:{variant:'default'}
})
export const Button=forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement>&VariantProps<typeof buttonVariants>>(
 ({className,variant,...props},ref)=><button ref={ref} className={cn(buttonVariants({variant}),className)} {...props}/>
)
Button.displayName='Button'
