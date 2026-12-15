// 统一输入框：基于 Arco Design Input，保持原生 onChange 事件签名供现有表单复用。
import * as React from 'react';
import { Input as ArcoInput } from '@arco-design/web-react';
import { cn } from '../../lib/cn';

const CompatInput = ArcoInput as unknown as React.ComponentType<Record<string, unknown>>;

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, onChange, value, ...props }, ref) => (
    <CompatInput
      ref={ref}
      className={cn('kb-arco-input', className)}
      value={value as string}
      onChange={(next: string, event?: { target?: unknown }) => {
        const base = (event || {}) as Record<string, unknown>;
        const original = (event?.target || {}) as Record<string, unknown>;
        onChange?.({
          ...base,
          target: { ...original, value: next },
          currentTarget: { ...original, value: next },
        } as unknown as React.ChangeEvent<HTMLInputElement>);
      }}
      {...props}
    />
  ),
);
Input.displayName = 'Input';
