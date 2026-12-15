// 浮层基元： portal 渲染的居中模态框与锚定菜单，避免被栏容器的 overflow / z-index 裁剪
import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Modal as ArcoModal, Space, Typography } from '@arco-design/web-react';
import { cls } from '../util';

export function Modal({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  wide,
  xl,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
  wide?: boolean;
  xl?: boolean;
}) {
  return (
    <ArcoModal
      visible={open}
      title={title}
      onCancel={onClose}
      className="app-modal-arco"
      style={{
        width: xl ? 'min(1080px, calc(100vw - 48px))' : wide ? 'min(620px, 100%)' : 'min(440px, 100%)',
        maxHeight: xl ? 'min(92vh, 1000px)' : 'calc(100vh - 40px)',
      }}
      footer={footer ?? null}
    >
      <Space direction="vertical" size={12} style={{ width: '100%' }}>
        {description ? (
          <Typography.Paragraph type="secondary" style={{ margin: 0 }}>
            {description}
          </Typography.Paragraph>
        ) : null}
        {children}
      </Space>
    </ArcoModal>
  );
}

export function ConfirmDialog({
  open,
  onClose,
  title,
  description,
  confirmText = '确认删除',
  busy,
  onConfirm,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description: string;
  confirmText?: string;
  busy?: boolean;
  onConfirm: () => void;
}) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      footer={
        <>
          <button className="btn neutral" type="button" onClick={onClose}>取消</button>
          <button className="btn danger" type="button" disabled={busy} onClick={onConfirm}>{confirmText}</button>
        </>
      }
    >
      <p className="confirm-text">{description}</p>
    </Modal>
  );
}

export function Popover({
  open,
  anchor,
  label,
  onClose,
  children,
}: {
  open: boolean;
  anchor: React.RefObject<HTMLElement>;
  label: string;
  onClose: () => void;
  children: React.ReactNode;
}) {
  const menuRef = useRef<HTMLDivElement | null>(null);
  const [style, setStyle] = useState<React.CSSProperties>({ visibility: 'hidden', left: 0, top: 0 });

  useLayoutEffect(() => {
    if (!open || !anchor.current) return;
    const rect = anchor.current.getBoundingClientRect();
    const menu = menuRef.current;
    const width = menu?.offsetWidth || 224;
    const height = menu?.offsetHeight || 180;
    const left = Math.min(Math.max(12, rect.right - width), Math.max(12, window.innerWidth - width - 12));
    let top = rect.bottom + 8;
    if (top + height > window.innerHeight - 12) top = Math.max(12, rect.top - height - 8);
    setStyle({ position: 'fixed', left, top, width, minWidth: Math.min(rect.width, width) });
  }, [open, anchor, children]);

  useEffect(() => {
    if (!open) return;
    const onDown = (event: PointerEvent) => {
      const target = event.target as Node;
      if (anchor.current?.contains(target) || menuRef.current?.contains(target)) return;
      onClose();
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    document.addEventListener('pointerdown', onDown, true);
    document.addEventListener('keydown', onKey, true);
    return () => {
      document.removeEventListener('pointerdown', onDown, true);
      document.removeEventListener('keydown', onKey, true);
    };
  }, [open, anchor, onClose]);

  if (!open) return null;
  return createPortal(
    <div className="pop-menu" ref={menuRef} style={style} role="menu" aria-label={label}>
      {children}
    </div>,
    document.body,
  );
}
