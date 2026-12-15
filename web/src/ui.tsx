// 通用小组件：Toast、字段、徽标、分区标题、空态
import React from 'react';
import { Switch as ArcoSwitch } from '@arco-design/web-react';
import { useApp } from './state';
import { cls } from './util';

export function ToastHost() {
  const { toasts, dismissToast } = useApp();
  if (!toasts.length) return null;
  return (
    <div className="toasts" role="status" aria-live="polite">
      {toasts.map((item) => (
        <div key={item.id} className={cls('toast', item.kind)} role="alert">
          <span>{item.text}</span>
          <button type="button" className="toast-close" onClick={() => dismissToast(item.id)} aria-label="关闭提示">
            ×
          </button>
        </div>
      ))}
    </div>
  );
}

export function Field({
  label,
  hint,
  children,
  htmlFor,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
  htmlFor?: string;
}) {
  return (
    <div className="field">
      <label className="lab" htmlFor={htmlFor}>
        {label}
      </label>
      {children}
      {hint ? <p className="form-msg">{hint}</p> : null}
    </div>
  );
}

export function Badge({ kind = 'neutral', children, title }: { kind?: string; children: React.ReactNode; title?: string }) {
  return (
    <span className={cls('mc-badge', kind)} title={title}>
      {children}
    </span>
  );
}

export function SectionHead({ title, note }: { title: string; note?: React.ReactNode }) {
  return (
    <div className="sec-head">
      <h2 className="sec-t">{title}</h2>
      {note ? <span className="sec-note mono">{note}</span> : null}
    </div>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <div className="pane-empty">{children}</div>;
}

export function ErrorBox({ children }: { children: React.ReactNode }) {
  return <div className="pane-err" role="alert">{children}</div>;
}

export function Loading({ text = '加载中…' }: { text?: string }) {
  return <div className="pane-loading">{text}</div>;
}

export function Switch({
  checked,
  onChange,
  label,
  disabled,
  title,
  id,
  hideLabel,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
  disabled?: boolean;
  title?: string;
  id?: string;
  hideLabel?: boolean;
}) {
  return (
    <label className={cls('switch', disabled && 'is-disabled', hideLabel && 'bare')} title={title}>
      <ArcoSwitch
        id={id}
        size="small"
        checked={checked}
        disabled={disabled}
        aria-label={label}
        onChange={(next) => onChange(next)}
      />
      {hideLabel ? null : <span>{label}</span>}
    </label>
  );
}