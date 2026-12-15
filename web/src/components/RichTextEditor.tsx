// 轻量富文本编辑器，用于职位 JD 内容填写。
import React, { useEffect, useRef } from 'react';
import { cls } from '../util';

export default function RichTextEditor({
  value,
  onChange,
  placeholder,
  minHeight = 120,
}: {
  value: string;
  onChange: (html: string) => void;
  placeholder?: string;
  minHeight?: number;
}) {
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const node = ref.current;
    if (node && document.activeElement !== node && node.innerHTML !== value) {
      node.innerHTML = value || '';
    }
  }, [value]);

  const exec = (command: string, arg?: string) => {
    ref.current?.focus();
    document.execCommand(command, false, arg);
    onChange(ref.current?.innerHTML || '');
  };

  return (
    <div className="rich-editor">
      <div className="rich-editor-toolbar">
        <button type="button" title="加粗" onClick={() => exec('bold')}><b>B</b></button>
        <button type="button" title="斜体" onClick={() => exec('italic')}><i>I</i></button>
        <button type="button" title="无序列表" onClick={() => exec('insertUnorderedList')}>列表</button>
        <button type="button" title="有序列表" onClick={() => exec('insertOrderedList')}>编号</button>
        <button type="button" title="标题" onClick={() => exec('formatBlock', 'h3')}>标题</button>
        <button type="button" title="清除格式" onClick={() => exec('removeFormat')}>清除</button>
      </div>
      <div
        ref={ref}
        className={cls('rich-editor-area')}
        style={{ minHeight }}
        contentEditable
        suppressContentEditableWarning
        data-placeholder={placeholder || '输入内容…'}
        onInput={(event) => onChange(event.currentTarget.innerHTML)}
      />
    </div>
  );
}
