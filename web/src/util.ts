// 格式化工具：时间、数字、耗时、掩码
export function fmtNum(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '--';
  if (Math.abs(value) >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (Math.abs(value) >= 1_000) return `${(value / 1_000).toFixed(1)}k`;
  return String(Math.round(value));
}

export function fmtMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '--';
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

export function relTime(iso: string | null | undefined): string {
  if (!iso) return '--';
  const time = new Date(iso).getTime();
  if (Number.isNaN(time)) return iso;
  const diff = Date.now() - time;
  if (diff < 60_000) return '刚刚';
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`;
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`;
  if (diff < 30 * 86_400_000) return `${Math.floor(diff / 86_400_000)} 天前`;
  return new Date(time).toLocaleDateString('zh-CN');
}

export function fmtMoney(value: number | null | undefined): string {
  if (value === null || value === undefined) return '--';
  return `¥${Number(value).toFixed(4)}`;
}

export function prettyJSON(raw: string): string {
  try {
    return JSON.stringify(JSON.parse(raw), null, 2);
  } catch {
    return raw;
  }
}

export function truncate(text: string, limit: number): string {
  if (!text) return '';
  return text.length > limit ? `${text.slice(0, limit)}…` : text;
}

export function initials(name: string): string {
  const trimmed = (name || '').trim();
  if (!trimmed) return '--';
  if (/^[\u4e00-\u9fff]/.test(trimmed)) return trimmed.slice(-2);
  return trimmed.slice(0, 2).toUpperCase();
}

export function statusLabel(status: string): string {
  return ({ idle: '空闲', awaiting_approval: '待审批', error: '错误' } as Record<string, string>)[status] || status || '未知';
}

export function ruleText(rule: { ruleContent: string | null }): string {
  return rule.ruleContent ? rule.ruleContent : '全部';
}

// 简易 Markdown：先转义，再替换少量语法（与后端输出的表格/代码块兼容）
export function renderMarkdown(source: string): string {
  const escaped = source
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
  const blocks: string[] = [];
  let text = escaped.replace(/```([\s\S]*?)```/g, (_match, code) => {
    blocks.push(`<pre class="md-pre"><code>${code.replace(/^\n/, '')}</code></pre>`);
    return `\u0000BLOCK${blocks.length - 1}\u0000`;
  });
  text = text
    .replace(/`([^`]+)`/g, '<code class="md-code">$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/^### (.+)$/gm, '<h3 class="md-h3">$1</h3>')
    .replace(/^## (.+)$/gm, '<h2 class="md-h2">$1</h2>')
    .replace(/^# (.+)$/gm, '<h1 class="md-h1">$1</h1>')
    .replace(/^\- (\[[ x]\] )?(.+)$/gm, (_m, mark, body) => `<div class="md-li">${mark ? `<span class="md-check">${mark.includes('x') ? '✓' : '○'}</span>` : '·'} ${body}</div>`)
    .replace(/^(\d+)\. (.+)$/gm, '<div class="md-li"><span class="md-num">$1.</span> $2</div>');
  const lines = text.split('\n');
  const out: string[] = [];
  let inTable = false;
  for (const line of lines) {
    const isTableRow = /^\s*\|.*\|\s*$/.test(line);
    if (isTableRow) {
      if (!inTable) {
        out.push('<div class="md-table-wrap"><table class="md-table">');
        inTable = true;
      }
      if (/^\s*\|[\s\-:|]+\|\s*$/.test(line)) continue;
      const cells = line.replace(/^\s*\|/, '').replace(/\|\s*$/, '').split('|');
      out.push('<tr>' + cells.map((cell) => `<td>${cell.trim()}</td>`).join('') + '</tr>');
      continue;
    }
    if (inTable) {
      out.push('</table></div>');
      inTable = false;
    }
    out.push(line);
  }
  if (inTable) out.push('</table></div>');
  let html = out.join('\n').replace(/\n{2,}/g, '</p><p>');
  html = `<p>${html}</p>`;
  blocks.forEach((block, index) => {
    html = html.replace(new RegExp(`<p>\\s*\\u0000BLOCK${index}\\u0000\\s*</p>`, 'g'), block);
    html = html.replace(new RegExp(`\\u0000BLOCK${index}\\u0000`, 'g'), block);
  });
  return html.replace(/<p><\/p>/g, '');
}

export function cls(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(' ');
}