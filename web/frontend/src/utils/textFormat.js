// utils/textFormat.js — markdown-lite formatter used in chat messages

export function convertTextToHTML(text) {
  if (!text) return '';
  const normalized = text.replace(/\r\n/g, '\n').replace(/\n{2,}/g, '\n\n');
  const paragraphs = normalized.split(/\n\n/);

  function inlineFormat(s) {
    s = s.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^*])\*(?!\*)(.+?)\*(?=[^*]|$)/g, (_, lead, body) => `${lead}<em>${body}</em>`);
    return s;
  }

  return paragraphs.map(paragraph => {
    const clean = paragraph.trim();
    if (!clean) return '';
    const lines = clean.split('\n').map(l => l.trim()).filter(Boolean);

    if (lines[0]?.startsWith('**') && lines[0]?.endsWith('**')) {
      const title = lines[0].replace(/^\*\*|\*\*$/g, '');
      const content = lines.slice(1).join('<br>');
      return `<div class="paragraph with-title"><div class="title">${inlineFormat(title)}</div><div class="content">${inlineFormat(content)}</div></div>`;
    }
    if (lines.length > 1 && lines[0].length > 0 && lines[0].length < 30 &&
        !lines[0].endsWith('。') && !lines[0].endsWith('，') && !lines[0].endsWith('.')) {
      const title = lines[0];
      const content = lines.slice(1).join('<br>');
      return `<div class="paragraph with-title"><div class="title">${inlineFormat(title)}</div><div class="content">${inlineFormat(content)}</div></div>`;
    }
    return `<div class="paragraph">${inlineFormat(lines.join('<br>'))}</div>`;
  }).join('');
}
