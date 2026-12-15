// shadcn/ui 风格 Button：基于 CVA 的变体与 Radix Slot。
import * as React from 'react';
import { Slot } from '@radix-ui/react-slot';
import { cva, type VariantProps } from 'class-variance-authority';
import { cn } from '../../lib/cn';

const buttonVariants = cva(
  'inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-[9px] text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-200 disabled:pointer-events-none disabled:opacity-50',
  {
    variants: {
      variant: {
        default: 'bg-brand-600 text-white shadow-[0_4px_12px_-4px_rgba(37,99,235,.6)] hover:bg-brand-700',
        outline: 'border border-[#e6ebf2] bg-white text-ink-700 hover:bg-[#f8fbff] hover:border-brand-200 hover:text-brand-700',
        ghost: 'text-ink-500 hover:bg-brand-50 hover:text-brand-700',
        soft: 'bg-brand-50 text-brand-700 border border-brand-100 hover:bg-brand-600 hover:text-white',
      },
      size: {
        default: 'h-[34px] px-[14px]',
        sm: 'h-[30px] px-3 text-[12.5px]',
        icon: 'h-9 w-9',
      },
    },
    defaultVariants: { variant: 'outline', size: 'default' },
  },
);

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement>, VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : 'button';
    return <Comp className={cn(buttonVariants({ variant, size, className }))} ref={ref} {...props} />;
  },
);
Button.displayName = 'Button';
