// shadcn/ui 风格 Badge。
import * as React from 'react';
import { cva, type VariantProps } from 'class-variance-authority';
import { cn } from '../../lib/cn';

const badgeVariants = cva('inline-flex items-center rounded-md px-[9px] text-[12px] font-medium leading-[22px]', {
  variants: {
    variant: {
      blue: 'bg-brand-50 text-brand-700',
      green: 'bg-[#ecfdf5] text-[#047857]',
      amber: 'bg-[#fffbeb] text-[#b45309]',
      gray: 'bg-[#f1f5f9] text-ink-500',
      soft: 'bg-brand-50 text-brand-700 border border-brand-100',
    },
  },
  defaultVariants: { variant: 'gray' },
});

export function Badge({ className, variant, ...props }: React.HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
