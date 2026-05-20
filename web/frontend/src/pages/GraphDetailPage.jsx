// pages/GraphDetailPage.jsx
import { useState, useEffect, useRef, useCallback } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useTheme } from '../context/ThemeContext';
import { graphFetch } from '../utils/api';
import { convertTextToHTML } from '../utils/textFormat';
import styles from './GraphDetailPage.module.css';

/* ── vis-network loader ─────────────────────────────────────── */
async function loadVis() {
  if (window.vis) return window.vis;
  return new Promise((resolve, reject) => {
    if (document.getElementById('vis-script')) {
      const poll = setInterval(() => { if (window.vis) { clearInterval(poll); resolve(window.vis); } }, 100);
      return;
    }
    const s = document.createElement('script');
    s.id  = 'vis-script';
    s.src = 'https://unpkg.com/vis-network/standalone/umd/vis-network.min.js';
    s.onload = () => resolve(window.vis);
    s.onerror = reject;
    document.head.appendChild(s);
  });
}

/* ── deep-thinking parser ───────────────────────────────────────
 * The backend produces a string with known `# Header` markers:
 *   # 问题分析  → user-visible
 *   # 概念解析  → user-visible
 *   # 理论关联  → user-visible
 *   # 学习建议  → user-visible
 *   # metadata  → debug only (hidden from user)
 *   (anything else after 学习建议) → debug only
 *
 * Returns { userSections: [{title, content}], debugRaw: string }
 */
const USER_SECTION_NAMES = ['问题分析', '概念解析', '理论关联', '学习建议'];

function parseDeepThinking(raw) {
  if (!raw) return { userSections: [], debugRaw: '' };

  const userSections = [];
  let debugRaw = '';

  // Split on lines starting with 1-3 # symbols followed by a space.
  // Handles # Title, ## Title, ### Title — all formats the backend may use.
  const parts = raw.split(/^#{1,3}\s+/m);
  // parts[0] is everything before the first header (usually empty preamble)

  for (const part of parts) {
    if (!part.trim()) continue;
    const newlineIdx = part.indexOf('\n');
    const rawTitle = newlineIdx === -1 ? part.trim() : part.slice(0, newlineIdx).trim();
    const content  = newlineIdx === -1 ? '' : part.slice(newlineIdx + 1).trim();

    // Strip any trailing punctuation or extra symbols from title
    const title = rawTitle.replace(/[：:*_]+$/, '').trim();

    if (USER_SECTION_NAMES.includes(title)) {
      userSections.push({ title, content });
    } else {
      debugRaw += `# ${title}\n${content}\n\n`;
    }
  }

  // If nothing matched (format unknown), dump everything as one debug block
  if (userSections.length === 0 && raw.trim()) {
    console.warn('[parseDeepThinking] No known sections found. Raw preview:',
      raw.slice(0, 200));
  }

  return { userSections, debugRaw: debugRaw.trim() };
}
/* ── MarkdownContent ─────────────────────────────────────────────
 * Parses markdown line-by-line into structured blocks, then renders.
 * Supported syntax:
 *   ### / ## / #  headings
 *   **bold**  *italic*  `code`
 *   - / * bullet lists
 *   1. numbered lists
 *   blank lines → paragraph breaks
 */
function MarkdownContent({ text }) {
  if (!text) return null;

  // Tokenise into typed line objects
  const rawLines = text.split('\n');
  const tokens = rawLines.map(raw => {
    const l = raw.trimEnd();
    const t = l.trim();
    if (!t) return { type: 'blank' };
    const hm = t.match(/^(#{1,6})\s+(.+)/);
    if (hm) return { type: 'heading', level: hm[1].length, text: hm[2] };
    if (/^[-*]\s/.test(t)) return { type: 'bullet', text: t.replace(/^[-*]\s+/, '') };
    if (/^\d+[.)\s]/.test(t)) return { type: 'ordered', text: t.replace(/^\d+[.)\s]+/, '') };
    return { type: 'text', text: t };
  });

  // Group consecutive same-type tokens into blocks
  const blocks = [];
  let i = 0;
  while (i < tokens.length) {
    const tok = tokens[i];
    if (tok.type === 'blank') { i++; continue; }
    if (tok.type === 'heading') {
      blocks.push(tok);
      i++;
      continue;
    }
    if (tok.type === 'bullet') {
      const items = [];
      while (i < tokens.length && tokens[i].type === 'bullet') { items.push(tokens[i].text); i++; }
      blocks.push({ type: 'ul', items });
      continue;
    }
    if (tok.type === 'ordered') {
      const items = [];
      while (i < tokens.length && tokens[i].type === 'ordered') { items.push(tokens[i].text); i++; }
      blocks.push({ type: 'ol', items });
      continue;
    }
    // Collect consecutive text lines into one paragraph
    const lines = [];
    while (i < tokens.length && tokens[i].type === 'text') { lines.push(tokens[i].text); i++; }
    blocks.push({ type: 'para', text: lines.join(' ') });
  }

  return (
    <div className={styles.mdBody}>
      {blocks.map((b, bi) => {
        if (b.type === 'heading') {
          const Tag = b.level <= 2 ? 'h3' : b.level === 3 ? 'h4' : 'h5';
          const cls = b.level <= 2 ? styles.mdH2 : b.level === 3 ? styles.mdH3 : styles.mdH4;
          return <Tag key={bi} className={cls}><MdInline text={b.text} /></Tag>;
        }
        if (b.type === 'ul') return (
          <ul key={bi} className={styles.mdList}>
            {b.items.map((it, j) => (
              <li key={j} className={styles.mdListItem}><MdInline text={it} /></li>
            ))}
          </ul>
        );
        if (b.type === 'ol') return (
          <ol key={bi} className={styles.mdOList}>
            {b.items.map((it, j) => (
              <li key={j} className={styles.mdListItem}><MdInline text={it} /></li>
            ))}
          </ol>
        );
        return (
          <p key={bi} className={styles.mdPara}><MdInline text={b.text} /></p>
        );
      })}
    </div>
  );
}

/* ── MdInline — renders **bold**, *italic*, `code` ─────────────── */
function MdInline({ text }) {
  if (!text) return null;
  const parts = [];
  const re = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*)/g;
  let last = 0, m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parts.push({ type: 'text', val: text.slice(last, m.index) });
    const raw = m[0];
    if (raw.startsWith('**'))     parts.push({ type: 'bold',   val: raw.slice(2, -2) });
    else if (raw.startsWith('`')) parts.push({ type: 'code',   val: raw.slice(1, -1) });
    else                          parts.push({ type: 'italic', val: raw.slice(1, -1) });
    last = m.index + raw.length;
  }
  if (last < text.length) parts.push({ type: 'text', val: text.slice(last) });
  return (
    <>
      {parts.map((p, i) => {
        if (p.type === 'bold')   return <strong key={i} className={styles.mdBold}>{p.val}</strong>;
        if (p.type === 'italic') return <em     key={i} className={styles.mdItalic}>{p.val}</em>;
        if (p.type === 'code')   return <code   key={i} className={styles.mdCode}>{p.val}</code>;
        return <span key={i}>{p.val}</span>;
      })}
    </>
  );
}


/* ── entry component ────────────────────────────────────────── */
export default function GraphDetailPage() {
  const [searchParams] = useSearchParams();
  const { theme, toggle } = useTheme();

  const [payload, setPayload]   = useState(null);
  const [notFound, setNotFound] = useState(false);

  // Extract params as stable strings to avoid re-running on every render
  const idParam       = searchParams.get('id')       || '';
  const conceptsParam = searchParams.get('concepts') || '';

  useEffect(() => {
    if (!idParam) { setNotFound(true); return; }

    const raw = localStorage.getItem(`graph-detail:${idParam}`);
    if (raw) {
      try {
        const parsed = JSON.parse(raw);
        if (parsed && (parsed.userQuery || parsed.botResponse || parsed.concepts?.length)) {
          setPayload(parsed);
          return;
        }
      } catch {}
    }
    // Fallback: concepts-only (localStorage cleared or expired)
    const concepts = conceptsParam.split(',').map(s => s.trim()).filter(Boolean);
    if (concepts.length) {
      setPayload({ concepts, userQuery: '', botResponse: '', meta: {} });
    } else {
      setNotFound(true);
    }
  }, [idParam, conceptsParam]);

  if (notFound) return <NotFoundScreen />;
  if (!payload)  return <LoadingScreen />;
  return <DetailView payload={payload} theme={theme} toggleTheme={toggle} />;
}

/* ── screens ────────────────────────────────────────────────── */
function LoadingScreen() {
  return (
    <div style={{ display:'flex', alignItems:'center', justifyContent:'center', height:'100vh' }}>
      <div style={{ textAlign:'center', color:'var(--text-muted)' }}>
        <div className={styles.spinner} style={{ margin: '0 auto 12px' }} />
        加载中…
      </div>
    </div>
  );
}

function NotFoundScreen() {
  return (
    <div style={{ display:'flex', flexDirection:'column', alignItems:'center', justifyContent:'center', height:'100vh', gap:16, color:'var(--text-muted)' }}>
      <span style={{ fontSize:'3rem' }}>🌿</span>
      <p>找不到图谱详情数据。请从对话页面重新点击链接。</p>
      <Link to="/chat" style={{ color:'var(--herb-green)', fontWeight:700 }}>← 返回对话</Link>
    </div>
  );
}

/* ── main detail view ───────────────────────────────────────── */
function DetailView({ payload, theme, toggleTheme }) {
  const { concepts = [], userQuery = '', botResponse = '', meta = {} } = payload;

  const { userSections, debugRaw } = parseDeepThinking(meta?.deep_thinking || '');
  const relevanceScore   = meta?.relevance_score ?? null;
  const wordRagContext   = meta?.word_rag_context || '';

  const [activeConcept, setActiveConcept] = useState(concepts[0] || '');
  const [depth, setDepth]                 = useState('1');
  const [graphLoading, setGraphLoading]   = useState(false);
  const [graphError, setGraphError]       = useState('');
  const [currentNode, setCurrentNode]     = useState(null);
  const [neighbors, setNeighbors]         = useState([]);
  const [debugOpen, setDebugOpen]         = useState(false);
  const [wordRagOpen, setWordRagOpen]     = useState(false);

  const graphRef    = useRef(null);
  const networkRef  = useRef(null);
  const allNodesRef = useRef([]);
  const allEdgesRef = useRef([]);

  const getGraphOptions = useCallback(() => {
    const isDark = document.documentElement.getAttribute('data-theme') === 'dark';
    return {
      nodes: {
        shape: 'dot', size: 18,
        color: { background: '#ffffff', border: '#16884d', highlight: { background: '#16884d', border: '#ffffff' } },
        font: { size: 12, color: isDark ? '#e8f5ee' : '#333', weight: '600' },
        shadow: { enabled: true, size: 2, blur: 5, color: 'rgba(0,102,58,0.1)' },
      },
      edges: {
        arrows: 'to',
        color: { color: isDark ? '#3d8b6d' : '#888', highlight: '#16884d' },
        width: 2,
        font: { size: 10, color: isDark ? '#7ecba0' : '#666' },
        smooth: { enabled: true, type: 'cubicBezier' },
      },
      physics: {
        barnesHut: { gravitationalConstant: -2200, centralGravity: 0.3, springLength: 110, springConstant: 0.03, damping: 0.1, avoidOverlap: 0.1 },
      },
      interaction: { hover: true, tooltipDelay: 300, zoomView: true, dragView: true },
      layout: { randomSeed: 42 },
    };
  }, []);

  const loadConceptGraph = useCallback(async (concept, graphDepth) => {
    if (!graphRef.current || !concept) return;
    setGraphLoading(true);
    setGraphError('');
    setCurrentNode(null);
    setNeighbors([]);

    try {
      const vis = await loadVis();
      const res = await graphFetch(`/api/graph?concepts=${encodeURIComponent(concept)}&depth=${graphDepth}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();

      allNodesRef.current = data.nodes || [];
      allEdgesRef.current = data.edges || [];

      if (!allNodesRef.current.length) {
        setGraphError('未找到与该概念相关的知识图谱数据');
        setGraphLoading(false);
        return;
      }

      if (networkRef.current) { networkRef.current.destroy(); networkRef.current = null; }

      const net = new vis.Network(
        graphRef.current,
        { nodes: new vis.DataSet(allNodesRef.current), edges: new vis.DataSet(allEdgesRef.current) },
        getGraphOptions()
      );
      networkRef.current = net;

      net.on('selectNode', params => {
        if (!params.nodes.length) return;
        const nodeId = params.nodes[0];
        const node   = allNodesRef.current.find(n => n.id === nodeId);
        const nedges = allEdgesRef.current.filter(e => e.from === nodeId || e.to === nodeId);
        const nids   = [...new Set(nedges.map(e => e.from === nodeId ? e.to : e.from))];
        const nnodes = allNodesRef.current.filter(n => nids.includes(n.id)).map(n => {
          const e = nedges.find(e => (e.from===nodeId&&e.to===n.id)||(e.from===n.id&&e.to===nodeId));
          return { ...n, relation: e?.label || '关联' };
        });
        setCurrentNode(node || null);
        setNeighbors(nnodes);
      });
      net.on('deselectNode', () => { setCurrentNode(null); setNeighbors([]); });

    } catch (err) {
      setGraphError(`图谱加载失败：${err.message}`);
    } finally {
      setGraphLoading(false);
    }
  }, [getGraphOptions]);

  useEffect(() => {
    if (activeConcept) loadConceptGraph(activeConcept, depth);
  }, [activeConcept, depth, loadConceptGraph]);

  useEffect(() => {
    if (networkRef.current) networkRef.current.setOptions(getGraphOptions());
  }, [theme, getGraphOptions]);

  const TOC = [
    ...(userQuery || botResponse   ? [{ id: 'section-query',    label: '对话内容' }] : []),
    ...(userSections.length        ? [{ id: 'section-thinking', label: '深度思考' }] : []),
    { id: 'section-graph', label: '知识图谱' },
  ];

  return (
    <div className={styles.root}>
      {/* ── Nav ── */}
      <nav className={styles.nav}>
        <div className={styles.navBar}>
          <Link to="/chat" className={styles.backBtn}>
            <i className="fas fa-arrow-left" /> 返回对话
          </Link>
          <span className={styles.navTitle}>知识图谱详情</span>
          <button className={styles.themeBtn} onClick={toggleTheme}>
            {theme === 'dark' ? '☀️' : '🌙'}
          </button>
        </div>
      </nav>

      <div className={styles.mainContainer}>

        {/* ── TOC sidebar ── */}
        <aside className={styles.sidebar}>
          <div className={styles.sidebarTitle}>目录</div>
          <ul className={styles.tocList}>
            {TOC.map(item => (
              <li key={item.id} className={styles.tocItem}>
                <a href={`#${item.id}`} className={styles.tocLink}
                  onClick={e => { e.preventDefault(); document.getElementById(item.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' }); }}
                >{item.label}</a>
              </li>
            ))}
            {userSections.length > 0 && (
              <>
                <li className={styles.tocSectionLabel}>思考章节</li>
                {userSections.map(s => (
                  <li key={s.title} className={styles.tocItem}>
                    <a href={`#thinking-${s.title}`} className={styles.tocLink}
                      onClick={e => { e.preventDefault(); document.getElementById(`thinking-${s.title}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' }); }}
                    >{s.title}</a>
                  </li>
                ))}
              </>
            )}
            {concepts.length > 0 && (
              <>
                <li className={styles.tocSectionLabel}>概念</li>
                {concepts.map(c => (
                  <li key={c} className={styles.tocItem}>
                    <button className={`${styles.tocLink} ${activeConcept === c ? styles.tocLinkActive : ''}`}
                      onClick={() => setActiveConcept(c)}>{c}</button>
                  </li>
                ))}
              </>
            )}
          </ul>
        </aside>

        {/* ── Main content ── */}
        <div className={styles.container}>
          <div className={styles.graphWrapper}>

            {/* Query info banner */}
            {(userQuery || relevanceScore != null) && (
              <div className={styles.queryInfo}>
                {userQuery && <><strong>查询：</strong>{userQuery}</>}
                {relevanceScore != null && (
                  <span className={styles.scoreTag}>相关度 {(relevanceScore * 100).toFixed(1)}%</span>
                )}
              </div>
            )}

            {/* ── Conversation section ── */}
            {(userQuery || botResponse) && (
              <section id="section-query" className={styles.section}>
                <div className={styles.sectionTitle}>对话内容</div>
                <div className={styles.conversationContent}>
                  <div className={styles.messageContainer}>
                    {userQuery && (
                      <div className={`${styles.message} ${styles.messageUser}`}>
                        <div className={styles.sender}>用户</div>
                        <div className={styles.content}>{userQuery}</div>
                      </div>
                    )}
                    {botResponse && (
                      <div className={`${styles.message} ${styles.messageBot}`}>
                        <div className={`${styles.sender} ${styles.senderBot}`}>助手</div>
                        <div className={styles.content}
                          dangerouslySetInnerHTML={{ __html: convertTextToHTML(botResponse) }} />
                      </div>
                    )}
                  </div>
                </div>
              </section>
            )}

            {/* ── Deep thinking — user-visible sections only ── */}
            {userSections.length > 0 && (
              <section id="section-thinking" className={styles.section}>
                <div className={styles.sectionTitle}>深度思考</div>
                <div className={styles.deepThinkingContainer}>
                  {userSections.map(sec => (
                    <div key={sec.title} id={`thinking-${sec.title}`} className={styles.thinkingSection}>
                      <div className={styles.sectionHeader}>
                        <h4>{sec.title}</h4>
                      </div>
                      <div className={styles.sectionBody}>
                        <MarkdownContent text={sec.content} />
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            )}

            {/* ── Debug panels — always shown when data exists, independent of deep thinking ── */}
            {
              <section id="section-debug" className={styles.section}>
                {
                  <div className={styles.debugPanel}>
                    <button
                      className={styles.debugToggle}
                      onClick={() => setDebugOpen(o => !o)}
                    >
                      <i className={`fas fa-chevron-${debugOpen ? 'up' : 'down'}`} />
                      <span>深度思考 Debug 数据</span>
                      <span className={styles.debugBadge}>仅开发可见</span>
                    </button>
                    {debugOpen && (
                      <pre className={styles.debugContent}>{debugRaw || 'None'}</pre>
                    )}
                  </div>
                }
                {
                  <div className={styles.debugPanel}>
                    <button
                      className={styles.debugToggle}
                      onClick={() => setWordRagOpen(o => !o)}
                    >
                      <i className={`fas fa-chevron-${wordRagOpen ? 'up' : 'down'}`} />
                      <span>原典检索结果</span>
                      <span className={styles.debugBadge}>仅开发可见</span>
                    </button>
                    {wordRagOpen && (
                      <pre className={styles.debugContent}>{wordRagContext || 'None'}</pre>
                    )}
                  </div>
                }
              </section>
            }

            {/* ── Graph section ── */}
            <section id="section-graph" className={styles.section}>
              <div className={styles.sectionTitle}>知识图谱</div>

              {concepts.length > 0 && (
                <div className={styles.conceptButtons}>
                  {concepts.map(c => (
                    <button key={c}
                      className={`${styles.conceptBtn} ${activeConcept === c ? styles.conceptBtnActive : ''}`}
                      onClick={() => setActiveConcept(c)}
                    >
                      <i className="fas fa-chevron-down" /> {c}
                    </button>
                  ))}
                </div>
              )}

              <div className={styles.depthSelector}>
                <label>图谱深度：</label>
                <div className={styles.depthOptions}>
                  {['1','2','3','4'].map(d => (
                    <button key={d}
                      className={`${styles.depthOption} ${depth === d ? styles.depthActive : ''}`}
                      onClick={() => setDepth(d)}
                    >{d} 层</button>
                  ))}
                </div>
              </div>

              <div className={styles.graphContainer}>
                <div className={styles.nodeInfoPanel}>
                  <div className={styles.sidebarCard}>
                    <h3>当前节点信息</h3>
                    <div className={styles.nodeInfoContent}>
                      {currentNode
                        ? <>
                            <p className={styles.nodeInfoRow}><strong>名称：</strong>{currentNode.label}</p>
                            <p className={styles.nodeInfoRow}><strong>类型：</strong>{currentNode.semantic_type || '未分类'}</p>
                            {currentNode.desc && <p className={styles.nodeInfoRow}><strong>描述：</strong>{currentNode.desc}</p>}
                          </>
                        : <div className={styles.infoEmpty}>请选中一个节点</div>
                      }
                    </div>
                  </div>
                  <div className={styles.sidebarCard}>
                    <h3>邻近节点信息</h3>
                    <div className={styles.nodeInfoContent}>
                      {neighbors.length
                        ? neighbors.map(n => (
                            <div key={n.id} className={styles.neighborItem}>
                              <span>{n.label}</span>
                              <span className={styles.neighborRelation}>{n.relation}</span>
                            </div>
                          ))
                        : <div className={styles.infoEmpty}>请先选中一个节点</div>
                      }
                    </div>
                  </div>
                </div>

                <div className={styles.graphViewContainer}>
                  {graphLoading && (
                    <div className={styles.graphPlaceholder}>
                      <div className={styles.spinner} />
                      <span>知识图谱加载中…</span>
                    </div>
                  )}
                  {graphError && !graphLoading && (
                    <div className={styles.graphPlaceholder}>
                      <span style={{ color: '#e53935' }}>{graphError}</span>
                    </div>
                  )}
                  <div ref={graphRef} className={styles.graphView} />
                </div>
              </div>
            </section>

          </div>
        </div>
      </div>
    </div>
  );
}
