// pages/ChatPage.jsx
import { useState, useEffect, useRef, useCallback } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import SubpageLayout from '../components/SubpageLayout';
import { useAuth } from '../context/AuthContext';
import { authFetch, graphFetch } from '../utils/api';
import { convertTextToHTML } from '../utils/textFormat';
import styles from './ChatPage.module.css';

/* ─── vis-network loader ─────────────────────────────────────── */
async function loadVis() {
  if (window.vis) return window.vis;
  return new Promise((resolve, reject) => {
    if (document.getElementById('vis-script')) {
      const poll = setInterval(() => { if (window.vis) { clearInterval(poll); resolve(window.vis); } }, 100);
      return;
    }
    const s = document.createElement('script');
    s.id = 'vis-script';
    s.src = 'https://unpkg.com/vis-network/standalone/umd/vis-network.min.js';
    s.onload = () => resolve(window.vis);
    s.onerror = reject;
    document.head.appendChild(s);
  });
}

/* ─── ID obfuscation ─────────────────────────────────────────────
 * Encode DB integer as base36 with a fixed XOR mask so the URL
 * looks like "k7b2m" instead of "42". Stable across tabs/sessions.
 * Not cryptographic — just stops casual guessing.
 */
const MASK = 0x5f3759df; // arbitrary constant
function encodeId(n)  { return (parseInt(n) ^ MASK).toString(36); }
function decodeId(s)  { return String(parseInt(s, 36) ^ MASK); }

/* ─── helpers ────────────────────────────────────────────────── */
function parseMeta(raw) {
  if (!raw) return {};
  if (typeof raw === 'object') return raw;
  try { return JSON.parse(raw); } catch { return {}; }
}

// In-memory cache: real DB message id → URL (avoids regenerating on every render)
const _detailUrlCache = new Map();

// Max graph-detail entries to keep in localStorage.
// Each entry is ~2-10KB. 50 entries = ~500KB max, well under the 5MB limit.
const MAX_DETAIL_ENTRIES = 50;

function _pruneDetailStorage() {
  // Collect all graph-detail keys with their insertion order (by key name only —
  // we can't know true insertion time, so treat them as a circular buffer).
  const keys = Object.keys(localStorage).filter(k => k.startsWith('graph-detail:'));
  if (keys.length < MAX_DETAIL_ENTRIES) return;
  // Delete oldest entries (first half when over limit)
  const toDelete = keys.slice(0, keys.length - MAX_DETAIL_ENTRIES + 1);
  toDelete.forEach(k => localStorage.removeItem(k));
}

function buildDetailUrl(msgDbId, userQuery, botContent, meta) {
  const concepts = meta?.extracted_concepts || [];
  if (!concepts.length) return null;
  if (!botContent?.trim()) return null;

  // Only cache real DB ids, not temporary 'pending-xxx' ids
  const isRealId = msgDbId &&
    !String(msgDbId).startsWith('pending-') &&
    !String(msgDbId).startsWith('bot-');

  if (isRealId && _detailUrlCache.has(msgDbId)) {
    return _detailUrlCache.get(msgDbId);
  }

  const id = (crypto.randomUUID?.()) ||
    'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
      const r = Math.random() * 16 | 0;
      return (c === 'x' ? r : (r & 0x3 | 0x8)).toString(16);
    });

  // Prune old entries before writing so we never exceed the quota
  _pruneDetailStorage();

  const payload = { concepts, userQuery: userQuery || '', botResponse: botContent || '', meta };
  try {
    localStorage.setItem(`graph-detail:${id}`, JSON.stringify(payload));
  } catch (e) {
    // Still over quota even after pruning — clear ALL detail entries and retry once
    Object.keys(localStorage)
      .filter(k => k.startsWith('graph-detail:'))
      .forEach(k => localStorage.removeItem(k));
    try { localStorage.setItem(`graph-detail:${id}`, JSON.stringify(payload)); }
    catch { /* give up — fall through to concepts-only fallback URL */ }
  }

  const url = `/graph-detail?id=${id}`;
  if (isRealId) _detailUrlCache.set(msgDbId, url);
  return url;
}

// The title the backend stores when none is set — treat as "untitled"
const BACKEND_DEFAULT_TITLE = '新对话';
const DRAFT_ID = '__draft__';

/* ── StreamingContent ───────────────────────────────────────────────
 * Renders HTML with a fade-in on each new chunk.
 * Strategy: split content into "already shown" + "new tail".
 * The tail <span> gets a new key on every update, forcing React to
 * mount a fresh DOM node — which triggers the CSS animation cleanly.
 * dangerouslySetInnerHTML + React reconciliation don't mix well for
 * animations, so we use a keyed tail instead.
 */
function StreamingContent({ html, streaming }) {
  const prevRef = useRef('');

  // During active streaming, split into stable head + animated tail
  if (streaming && html && html.length > prevRef.current.length) {
    const head = prevRef.current;
    const tail = html.slice(head.length);
    prevRef.current = html;
    return (
      <>
        <span dangerouslySetInnerHTML={{ __html: head }} />
        <span
          key={html.length}           /* new key = fresh mount = animation fires */
          className={styles.streamTail}
          dangerouslySetInnerHTML={{ __html: tail }}
        />
      </>
    );
  }

  // Not streaming (final render or on load) — show full content, no animation
  prevRef.current = html || '';
  return <span dangerouslySetInnerHTML={{ __html: html }} />;
}

/* ── TypingIndicator ─────────────────────────────────────────────
 * Shows during generation. Uses favicon.png if available, else a
 * CSS spinner. Shows "深度思考中…" label during deep think phase.
 */
function TypingIndicator({ deepthink }) {
  return (
    <div className={styles.typingIndicator}>
      <div className={styles.typingLogo}>
        <img
          src="/favicon.png"
          alt="thinking"
          className={styles.typingLogoImg}
          onError={e => { e.target.style.display = 'none'; e.target.nextSibling.style.display = 'block'; }}
        />
        <span className={styles.typingSpinnerFallback} style={{ display: 'none' }} />
      </div>
      <span className={styles.typingLabel}>
        {deepthink ? '深度思考中…' : '正在生成…'}
      </span>
      <span className={styles.typingDots}>
        <span /><span /><span />
      </span>
    </div>
  );
}

export default function ChatPage() {
  const { user }              = useAuth();
  const { convKey: urlKey }   = useParams(); // base36-encoded dbId
  const navigate              = useNavigate();

  /* conversations: dbId(string) → { title, messages }
   * messages: null  = stub (not yet fetched)
   * messages: []    = loaded but empty
   */
  const [conversations, setConversations] = useState({});
  const [dbIdOrder, setDbIdOrder]         = useState([]);   // ordered list of dbIds + DRAFT_ID
  const [currentDbId, setCurrentDbId]     = useState(null); // DRAFT_ID | '42' | null

  const [inputDrafts, setInputDrafts] = useState({});   // { [dbId|DRAFT_ID]: string }
  const [deepthink, setDeepthink]   = useState(false);
  const [isDeleteMode, setDeleteMode] = useState(false);
  const [selected, setSelected]     = useState(new Set());
  const [streamingMap, setStreamingMap] = useState({});   // { [dbId]: true }

  // Per-conversation input draft, exposed via the same inputText/setInputText
  // API the rest of the component uses.
  const draftKey  = currentDbId || DRAFT_ID;
  const inputText = inputDrafts[draftKey] || '';
  const setInputText = (v) =>
    setInputDrafts(prev => ({
      ...prev,
      [draftKey]: typeof v === 'function' ? v(prev[draftKey] || '') : v,
    }));

  const setConvStreaming = (dbId, on) =>
    setStreamingMap(prev => {
      if (on) return { ...prev, [dbId]: true };
      const { [dbId]: _drop, ...rest } = prev;
      return rest;
    });
  const isConvStreaming = (dbId) => !!streamingMap[dbId];

  const [graphVisible, setGraphVisible] = useState(false);
  const [currentNode, setCurrentNode]   = useState(null);
  const [neighbors, setNeighbors]       = useState([]);

  const messagesEndRef    = useRef(null);
  const graphContainerRef = useRef(null);
  const networkRef        = useRef(null);
  const allNodesRef       = useRef([]);
  const allEdgesRef       = useRef([]);
  const conversationsRef  = useRef({});
  const eventSourcesRef   = useRef({});   // { [dbId]: EventSource }

  useEffect(() => { conversationsRef.current = conversations; }, [conversations]);

  // Close any open SSE connection when the component unmounts
  useEffect(() => () => {
    Object.values(eventSourcesRef.current).forEach(es => es?.close());
    eventSourcesRef.current = {};
  }, []);

  /* ── URL sync ─────────────────────────────────────────────────
   * currentDbId → address bar using obfuscated base36 key.
   * Draft → /chat (no key).
   */
  useEffect(() => {
    if (!currentDbId) return;
    const target = currentDbId === DRAFT_ID
      ? '/chat'
      : `/chat/${encodeId(currentDbId)}`;
    if (window.location.pathname !== target) navigate(target, { replace: true });
  }, [currentDbId, navigate]);

  /* ── auto-scroll ─────────────────────────────────────────────── */
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [conversations, currentDbId]);

  function normaliseMessages(rawMsgs) {
    const msgs = rawMsgs.map(m => ({
      id:         m.id,
      role:       m.role === 'assistant' ? 'assistant' : 'user',
      content:    m.content,
      graph_link: m.graph_link === true || m.graph_link === 1 || m.graph_link === 'true',
      meta:       parseMeta(m.meta),
    }));
    let lastUser = '';
    msgs.forEach(m => {
      if (m.role === 'user') lastUser = m.content;
      else m._userQuery = lastUser;
    });
    return msgs;
  }

  // Derive a display title: use backend title if it's not the default,
  // otherwise fall back to the first user message text.
  function resolveTitle(apiTitle, messages) {
    if (apiTitle && apiTitle !== BACKEND_DEFAULT_TITLE) return apiTitle;
    if (messages) {
      const first = messages.find(m => m.role === 'user');
      if (first?.content) {
        const t = first.content.trim();
        return t.length > 18 ? t.slice(0, 18) + '…' : t;
      }
    }
    return '新对话';
  }

  /* ── load conversations + messages: progressive streaming UI ───
   *
   * Step 1 (instant): fetch the conversation list, render sidebar stubs.
   * Step 2 (progressive): fire one message-fetch per conversation, each
   *   one updates the sidebar title as soon as its response arrives —
   *   like streaming. No waiting for the slowest request.
   *
   * Reload recovery: if the last message in a conversation is an
   *   incomplete assistant reply (empty content), it means the user
   *   reloaded during streaming. The backend finished and saved the
   *   full reply — we just need to fetch it. We detect this and mark
   *   the conversation with `recovering: true` so the UI shows a
   *   spinner until the reload fetch completes.
   */
  const loadConversations = useCallback(async () => {
    try {
      const res = await authFetch('/api/conversations');
      if (!res.ok) return;
      const data = await res.json();
      const list = data.conversations || [];
      if (!list.length) return;

      // Decode URL key → target dbId
      const targetDbId = (() => {
        if (urlKey) {
          try { return decodeId(urlKey); } catch {}
        }
        return String(list[0].id);
      })();

      // ── Step 1: render stubs immediately ──────────────────────
      const stubMap = {};
      const order   = [];
      list.forEach(c => {
        const dbId = String(c.id);
        stubMap[dbId] = { title: c.title || '新对话', messages: null, recovering: false };
        order.push(dbId);
      });
      setConversations(stubMap);
      setDbIdOrder(order);
      setCurrentDbId(targetDbId);

      // ── Step 2: fetch each conversation's messages independently ─
      // Each completes and updates state as soon as it arrives,
      // giving a progressive "streaming" appearance in the sidebar.
      list.forEach(async c => {
        const dbId = String(c.id);
        try {
          const mr = await authFetch(`/api/conversations/${c.id}/messages`);
          if (!mr.ok) return;
          const md = await mr.json();
          const messages = normaliseMessages(md.messages || []);
          const title    = resolveTitle(c.title, messages);

          // Reload-recovery detection: last message is assistant with
          // empty content → backend was still writing when tab closed.
          // The backend saves atomically after stream ends, so by the
          // time we load the page the content is already in the DB —
          // it's just the in-memory message that got wiped by reload.
          const last = messages[messages.length - 1];
          const hasActiveTask = !!activeTasks.current[dbId];
          const recovering = hasActiveTask && (
            (last?.role === 'assistant' && !last?.content?.trim()) ||
            last?.role === 'user'
          );

          setConversations(prev => ({
            ...prev,
            [dbId]: { ...prev[dbId], messages, title, recovering },
          }));
        } catch {}
      });

    } catch (e) { console.error(e); }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);

  useEffect(() => { if (user) loadConversations(); }, [user, loadConversations]);

  /* ── draft ───────────────────────────────────────────────────── */
  const createDraft = () => {
    if (currentDbId === DRAFT_ID) return;
    const cur = conversationsRef.current[currentDbId];
    if (cur && Array.isArray(cur.messages) && cur.messages.length === 0) return;
    if (conversationsRef.current[DRAFT_ID]) { setCurrentDbId(DRAFT_ID); return; }
    setConversations(prev => ({
      [DRAFT_ID]: { title: '新对话', messages: [] },
      ...prev,
    }));
    setDbIdOrder(prev => [DRAFT_ID, ...prev.filter(id => id !== DRAFT_ID)]);
    setCurrentDbId(DRAFT_ID);
  };

  /* ── active task tracker: dbId → taskId ──────────────────────
   * Persisted in a ref so it survives across re-renders and is
   * available on page load for reload-recovery polling.
   */
  // activeTasks: dbId → taskId
  // Persisted to localStorage so task IDs survive page reloads.
  const activeTasks = useRef((() => {
    try {
      const stored = localStorage.getItem('tcm_active_tasks');
      return stored ? JSON.parse(stored) : {};
    } catch { return {}; }
  })());

  const setActiveTask = (dbId, taskId) => {
    activeTasks.current[dbId] = taskId;
    try { localStorage.setItem('tcm_active_tasks', JSON.stringify(activeTasks.current)); } catch {}
  };

  const clearActiveTask = (dbId) => {
    delete activeTasks.current[dbId];
    try { localStorage.setItem('tcm_active_tasks', JSON.stringify(activeTasks.current)); } catch {}
  };

  /* ── poll a running task ─────────────────────────────────────
   * Called after sendMessage AND on page load (for reload recovery).
   * Updates the bot bubble with partial text until status is done/error.
   */
  const streamTask = useCallback((dbId, taskId, botTmpId) => {
    const url = `/api/conversations/${dbId}/stream?task=${taskId}`;
    const evtSource = new EventSource(url, { withCredentials: true });

    eventSourcesRef.current[dbId]?.close();
    eventSourcesRef.current[dbId] = evtSource;

    evtSource.addEventListener('partial', (e) => {
      const { partial } = JSON.parse(e.data);

      // Deep thinking phase signal — show "深度思考中…" label
      if (partial === '[DEEP_THINKING_DONE]') {
        setConversations(prev => {
          const conv = prev[dbId];
          if (!conv) return prev;
          const msgs = conv.messages || [];
          const hasBot = msgs.some(m => m.id === botTmpId);
          const updated = hasBot
            ? msgs.map(m => m.id === botTmpId ? { ...m, deepthinkMode: true, typing: true } : m)
            : [...msgs, { role: 'assistant', content: '', id: botTmpId,
                typing: true, deepthinkMode: true, graph_link: false, meta: {} }];
          return { ...prev, [dbId]: { ...conv, messages: updated } };
        });
        return;
      }

      if (partial) {
        setConversations(prev => {
          const conv = prev[dbId];
          if (!conv) return prev;
          const msgs = conv.messages || [];
          const hasBot = msgs.some(m => m.id === botTmpId);
          const updated = hasBot
            ? msgs.map(m => m.id === botTmpId ? { ...m, content: partial, typing: false } : m)
            : [...msgs, { role: 'assistant', content: partial, id: botTmpId,
                typing: false, graph_link: false, meta: {} }];
          return { ...prev, [dbId]: { ...conv, messages: updated, recovering: false } };
        });
      }
    });

    evtSource.addEventListener('done', async (e) => {
      evtSource.close();
      delete eventSourcesRef.current[dbId];
      await reloadMessages(dbId, botTmpId, '');
      clearActiveTask(dbId);
      setConvStreaming(dbId, false);
    });

    evtSource.addEventListener('error', (e) => {
      // SSE fires 'error' on connection close too — only act when truly closed
      if (evtSource.readyState === EventSource.CLOSED) {
        evtSource.close();
        delete eventSourcesRef.current[dbId];
        clearActiveTask(dbId);
        setConvStreaming(dbId, false);
      }
    });
  }, []);

  /* ── reload-recovery: resume tasks that survived page reload ──
   * Uses stable botTmpId = `pending-{dbId}` so sendMessage and
   * recovery share the same bubble ID — no duplicates possible.
   */
  const recoveryDoneRef = useRef(new Set());

  useEffect(() => {
    const entries = Object.entries(activeTasks.current);
    if (!entries.length) return;

    entries.forEach(([dbId, taskId]) => {
      const conv = conversations[dbId];
      if (!conv || conv.messages === null) return;
      if (recoveryDoneRef.current.has(dbId)) return;
      recoveryDoneRef.current.add(dbId);

      const msgs = conv.messages || [];
      const lastIsCompleteAssistant =
        msgs.length > 0 &&
        msgs[msgs.length - 1].role === 'assistant' &&
        msgs[msgs.length - 1].content?.trim();

      if (lastIsCompleteAssistant) {
        clearActiveTask(dbId);
        setConversations(prev => prev[dbId]?.recovering
          ? { ...prev, [dbId]: { ...prev[dbId], recovering: false } }
          : prev);
        return;
      }

      // Stable ID — same as what sendMessage uses, so React reuses the node
      const botTmpId = `pending-${dbId}`;

      setConversations(prev => {
        const c = prev[dbId];
        if (!c) return prev;
        const ms = c.messages || [];
        if (ms.some(m => m.id === botTmpId)) return prev;   // already present
        const lastMsg = ms[ms.length - 1];
        if (lastMsg?.role === 'assistant' && lastMsg?.content?.trim()) return prev; // already has complete reply
        return {
          ...prev,
          [dbId]: {
            ...c, recovering: true,
            messages: [...ms,
              { role: 'assistant', content: '', id: botTmpId,
                typing: true, deepthinkMode: false, graph_link: false, meta: {} }],
          },
        };
      });
      // Mark this conversation as streaming (independent of which one is viewed)
      setConvStreaming(dbId, true);
      streamTask(dbId, taskId, botTmpId);
    });
  }, [conversations, streamTask]);

  /* ── send message ────────────────────────────────────────────── */
  const sendMessage = async (e) => {
    e.preventDefault();
    const text = inputText.trim();
    if (!text) return;
    if (currentDbId && currentDbId !== DRAFT_ID && isConvStreaming(currentDbId)) return;

    let dbId = currentDbId;

    // Persist draft → DB on first send
    if (!dbId || dbId === DRAFT_ID) {
      try {
        const res = await authFetch('/api/conversations', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ title: BACKEND_DEFAULT_TITLE }),
        });
        if (!res.ok) return;
        const d  = await res.json();
        dbId     = String(d.conversation_id || d.id);
        const title = text.length > 18 ? text.slice(0, 18) + '…' : text;
        setConversations(prev => {
          const next = { ...prev };
          delete next[DRAFT_ID];
          next[dbId] = { title, messages: [] };
          return next;
        });
        setDbIdOrder(prev => [dbId, ...prev.filter(id => id !== DRAFT_ID)]);
        setCurrentDbId(dbId);
        // Move the in-flight draft text from DRAFT_ID slot to the new dbId slot
        // so the input doesn't appear to lose its text mid-send.
        setInputDrafts(prev => {
          const { [DRAFT_ID]: stale, ...rest } = prev;
          return stale ? { ...rest, [dbId]: stale } : rest;
        });
        await new Promise(r => setTimeout(r, 0));
      } catch { return; }
    }

    // Set title from first message
    const existingMsgs = conversationsRef.current[dbId]?.messages || [];
    const isFirst = existingMsgs.filter(m => m.role === 'user').length === 0;
    if (isFirst) {
      const title = text.length > 18 ? text.slice(0, 18) + '…' : text;
      setConversations(prev => ({ ...prev, [dbId]: { ...prev[dbId], title } }));
    }

    // Optimistic user bubble (backend saves it immediately, this is just UI)
    setConversations(prev => ({
      ...prev,
      [dbId]: {
        ...prev[dbId],
        messages: [...(prev[dbId]?.messages || []),
          { role: 'user', content: text, graph_link: false, meta: {} }],
      },
    }));
    // Clear this conversation's draft explicitly by dbId (avoids stale closure
    // over draftKey when a draft was just persisted into a real dbId above).
    setInputDrafts(prev => ({ ...prev, [dbId]: '' }));
    setConvStreaming(dbId, true);

    // Typing indicator bubble — store deepthinkMode so it survives reload
    const botTmpId = `pending-${dbId}`;
    setConversations(prev => ({
      ...prev,
      [dbId]: {
        ...prev[dbId],
        messages: [...(prev[dbId]?.messages || []),
          { role: 'assistant', content: '', id: botTmpId,
            typing: true, deepthinkMode: deepthink, graph_link: false, meta: {} }],
      },
    }));

    try {
      // POST to chat_con — returns immediately with task_id
      const res = await authFetch('/api/chat_con', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message:         text,
          history:         [],
          conversation_id: parseInt(dbId, 10),
          graphlink:       true,
          deepthink:       deepthink,
        }),
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        if (errData.error === 'question_out_of_scope') {
          setConversations(prev => ({
            ...prev,
            [dbId]: {
              ...prev[dbId],
              messages: prev[dbId].messages.map(m =>
                m.id === botTmpId
                  ? { ...m, content: `⚠️ ${errData.message || '问题超出范围'}`, typing: false }
                  : m
              ),
            },
          }));
          setConvStreaming(dbId, false);
          return;
        }
        throw new Error(errData.error || 'Request failed');
      }

      const { task_id } = await res.json();

      // Register task for reload-recovery
      setActiveTask(dbId, task_id);

      // Start SSE stream for progress
      streamTask(dbId, task_id, botTmpId);

    } catch (err) {
      console.error('Chat error:', err);
      setConversations(prev => ({
        ...prev,
        [dbId]: {
          ...prev[dbId],
          messages: (prev[dbId]?.messages || []).map(m =>
            m.id === botTmpId ? { ...m, content: '请求失败，请重试。', typing: false } : m
          ),
        },
      }));
      setConvStreaming(dbId, false);
    }
  };

  const reloadMessages = async (dbId, botTmpId, fallbackContent) => {
    try {
      const res = await authFetch(`/api/conversations/${dbId}/messages`);
      if (!res.ok) return;
      const data = await res.json();
      const messages = normaliseMessages(data.messages || []);
      setConversations(prev => ({ ...prev, [dbId]: { ...prev[dbId], messages, recovering: false } }));
    } catch {
      setConversations(prev => ({
        ...prev,
        [dbId]: {
          ...prev[dbId],
          messages: prev[dbId].messages.map(m =>
            m.id === botTmpId ? { ...m, content: fallbackContent, typing: false } : m
          ),
        },
      }));
    }
  };

  /* ── delete ──────────────────────────────────────────────────── */
  const deleteSelected = async () => {
    for (const id of selected) {
      if (id !== DRAFT_ID) {
        try { await authFetch(`/api/conversations/${id}`, { method: 'DELETE' }); } catch {}
      }
    }
    const remaining = dbIdOrder.filter(id => !selected.has(id));
    setConversations(prev => {
      const copy = { ...prev };
      selected.forEach(id => delete copy[id]);
      return copy;
    });
    setDbIdOrder(remaining);
    if (selected.has(currentDbId)) setCurrentDbId(remaining[0] || null);
    setSelected(new Set());
    setDeleteMode(false);
  };

  const toggleSelect = (id) => setSelected(prev => {
    const s = new Set(prev); s.has(id) ? s.delete(id) : s.add(id); return s;
  });

  /* ── inline graph ────────────────────────────────────────────── */
  const getGraphOptions = useCallback(() => {
    const isDark = document.documentElement.getAttribute('data-theme') === 'dark';
    return {
      nodes: { shape: 'dot', size: 14, font: { size: 13, color: isDark ? '#e8f5ee' : '#1e2926' }, borderWidth: 2 },
      edges: { width: 1.5, color: { color: isDark ? '#3d8b6d' : '#5aac8a', highlight: '#52b788' }, smooth: { type: 'continuous' } },
      physics: { enabled: true, stabilization: { iterations: 150 } },
      interaction: { hover: true, tooltipDelay: 200 },
    };
  }, []);

  const initGraph = async () => {
    if (!graphContainerRef.current) return;
    try {
      const vis = await loadVis();
      const res = await graphFetch('/api/graph');
      if (!res.ok) throw new Error();
      const data = await res.json();
      allNodesRef.current = data.nodes || [];
      allEdgesRef.current = data.edges || [];
      const net = new vis.Network(
        graphContainerRef.current,
        {
          nodes: new vis.DataSet(allNodesRef.current.map(n => ({
            ...n, color: { background: '#52b788', border: '#2b7a5a', highlight: { background: '#80d5b8', border: '#1a4d38' } },
          }))),
          edges: new vis.DataSet(allEdgesRef.current),
        },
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
        setCurrentNode(node || null); setNeighbors(nnodes);
      });
      net.on('deselectNode', () => { setCurrentNode(null); setNeighbors([]); });
    } catch (err) { console.error('Graph init failed:', err); }
  };

  const toggleGraph = () => {
    if (!graphVisible) { setGraphVisible(true); setTimeout(initGraph, 100); }
    else setGraphVisible(false);
  };

  /* ── derived ─────────────────────────────────────────────────── */
  const currentMessages = conversations[currentDbId]?.messages ?? [];

  return (
    <SubpageLayout>
      <div className={styles.layout}>

        {graphVisible && (
          <div className={styles.graphPanel}>
            <div className={styles.graphWrapper}>
              <div className={styles.graphTitle}>
                知识图谱
                <button className={styles.graphClose} onClick={() => setGraphVisible(false)}>×</button>
              </div>
              <div className={styles.graphView} ref={graphContainerRef} />
            </div>
            <div className={styles.graphSidebar}>
              <div className={styles.sidebarCard}>
                <h3>当前节点</h3>
                {currentNode
                  ? <div className={styles.nodeInfo}>
                      <p><strong>名称：</strong>{currentNode.label}</p>
                      <p><strong>类型：</strong>{currentNode.semantic_type || '未分类'}</p>
                      {currentNode.desc && <p><strong>描述：</strong>{currentNode.desc}</p>}
                    </div>
                  : <div className={styles.infoEmpty}>请选中一个节点</div>
                }
              </div>
              <div className={styles.sidebarCard}>
                <h3>邻近节点</h3>
                {neighbors.length
                  ? neighbors.map(n => (
                      <div key={n.id} className={styles.neighborItem}>
                        <span>{n.label}</span>
                        <span className={styles.neighborRelation}>{n.relation}</span>
                      </div>
                    ))
                  : <div className={styles.infoEmpty}>请先选中节点</div>
                }
              </div>
            </div>
          </div>
        )}

        {/* ── Sidebar ── */}
        <aside className={styles.chatSidebar}>
          <button className={styles.newChatBtn} onClick={createDraft}>
            <i className="fas fa-plus" /> 添加新对话
          </button>
          <div className={styles.sidebarTitleBar}>
            <span className={styles.sidebarTitle}>历史记录</span>
            {!isDeleteMode
              ? <button className={styles.deleteModeBtn} onClick={() => setDeleteMode(true)}>
                  <i className="fas fa-trash-alt" /> 删除
                </button>
              : <div className={styles.deleteModeControls}>
                  <button className={styles.deleteSelectedBtn} onClick={deleteSelected}>
                    <i className="fas fa-trash-alt" /> 删除选中 ({selected.size})
                  </button>
                  <span className={styles.cancelBtn}
                    onClick={() => { setDeleteMode(false); setSelected(new Set()); }}>取消</span>
                </div>
            }
          </div>

          {dbIdOrder.length === 0
            ? <div className={styles.emptyTip}>暂无对话记录，点击"添加新对话"开始</div>
            : <ul className={styles.historyList}>
                {dbIdOrder.map(id => {
                  const conv    = conversations[id];
                  if (!conv) return null;
                  const isDraft = id === DRAFT_ID;
                  return (
                    <li key={id}
                      className={`${styles.historyItem} ${id === currentDbId ? styles.historyActive : ''} ${selected.has(id) ? styles.historySelected : ''} ${isDraft ? styles.historyDraft : ''}`}
                      onClick={() => {
                        if (isDeleteMode) { if (!isDraft) toggleSelect(id); return; }
                        setCurrentDbId(id);
                      }}
                    >
                      {isDeleteMode && !isDraft && (
                        <span className={`${styles.checkbox} ${selected.has(id) ? styles.checkboxChecked : ''}`} />
                      )}
                      <span className={styles.historyTitle}>
                        {isDraft && <span className={styles.draftDot} />}
                        {conv.recovering && <span className={styles.recoveringDot} title="正在恢复…" />}
                        {conv.title || '新对话'}
                      </span>
                    </li>
                  );
                })}
              </ul>
          }
        </aside>

        {/* ── Chat area ── */}
        <section className={styles.chatMain}>
          <div className={styles.messages}>
            {conversations[currentDbId]?.recovering && (
              <div className={styles.recoveringNotice}>
                <span className={styles.recoveringSpinner} />
                正在从服务器恢复上次的回复…
              </div>
            )}
            {currentMessages.length === 0 && !conversations[currentDbId]?.recovering && (
              <div className={`${styles.msg} ${styles.bot}`}>您好，我是中医药助手。请开始您的对话。</div>
            )}
            {currentMessages.map((msg, i) => (
              <div key={`${currentDbId}-${msg.id || `msg-${i}`}`} className={`${styles.msg} ${msg.role === 'user' ? styles.user : styles.bot}`}>
                {msg.typing
                  ? <TypingIndicator deepthink={!!(deepthink || msg.deepthinkMode)} />
                  : <>
                      <StreamingContent html={convertTextToHTML(msg.content)} streaming={isConvStreaming(currentDbId) && msg.id === `pending-${currentDbId}`} />
                      {msg.role === 'assistant' && msg.graph_link && (() => {
                        const url = buildDetailUrl(msg.id, msg._userQuery, msg.content, msg.meta);
                        if (!url) return null;
                        return (
                          <Link to={url} className={styles.graphDetailLink}>
                            <i className="fas fa-project-diagram" />
                            {msg.meta?.deep_thinking ? ' 查看知识图谱与深度思考' : ' 查看知识图谱'}
                          </Link>
                        );
                      })()}
                    </>
                }
              </div>
            ))}
            <div ref={messagesEndRef} />
          </div>

          <form className={styles.inputBar} onSubmit={sendMessage}>
            <input className={styles.input} type="text" placeholder="请输入问题"
              value={inputText} onChange={e => setInputText(e.target.value)} disabled={isConvStreaming(currentDbId)} />
            <button type="button"
              className={`${styles.deepthinkBtn} ${deepthink ? styles.deepthinkActive : ''}`}
              onClick={() => setDeepthink(d => !d)}>
              <i className="fas fa-brain" /> 深度思考
            </button>
            <button type="button" className={styles.graphBtn} onClick={toggleGraph}>
              <i className="fas fa-project-diagram" />
            </button>
            <button type="submit" className={styles.sendBtn} disabled={isConvStreaming(currentDbId)}>
              <i className="fas fa-paper-plane" />
            </button>
          </form>
        </section>
      </div>
    </SubpageLayout>
  );
}
