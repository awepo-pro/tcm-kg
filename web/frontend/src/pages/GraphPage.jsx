// pages/GraphPage.jsx
import { useState, useEffect, useRef, useCallback } from 'react';
import SubpageLayout from '../components/SubpageLayout';
import { graphFetch } from '../utils/api';
import styles from './GraphPage.module.css';

const DEFAULT_CONCEPT = '人参';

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

export default function GraphPage() {
  const [currentNode, setCurrentNode] = useState(null);
  const [neighbors, setNeighbors]     = useState([]);
  const [searchTerm, setSearchTerm]   = useState('');
  const [searchResults, setSearchResults] = useState([]);
  const [loading, setLoading]         = useState(true);
  const [error, setError]             = useState(null);
  const [searchLoading, setSearchLoading] = useState(false);

  const containerRef   = useRef(null);
  const networkRef     = useRef(null);
  const nodeDatasetRef = useRef(null);
  const allNodesRef    = useRef([]);
  const allEdgesRef    = useRef([]);
  const selectedRef    = useRef(null);
  const skipSearchRef  = useRef(false);
  const unpinTimerRef  = useRef(null);   // setTimeout ID for delayed unpin after drag
  const pinnedNodeRef  = useRef(null);   // ID of currently-pinned node

  // ── vis-network global options ────────────────────────────────
  const getGraphOptions = useCallback(() => {
    const isDark = document.documentElement.getAttribute('data-theme') === 'dark';
    const sharedPhysics = {
      barnesHut: {
        gravitationalConstant: -3200,
        centralGravity: 0.12,
        springLength: 130,
        springConstant: 0.018,
        damping: 0.12,
        avoidOverlap: 0.3,
      },
      stabilization: { enabled: true, iterations: 150, updateInterval: 25, fit: false },
      adaptiveTimestep: true,
      minVelocity: 0.3,
      maxVelocity: 50,
      timestep: 0.4,
    };

    if (isDark) {
      return {
        nodes: {
          shape: 'dot', size: 10,
          borderWidth: 0, borderWidthSelected: 0,
          font: { size: 11, color: 'rgba(232,242,236,0.85)', face: 'Nunito, sans-serif' },
          shadow: { enabled: true, color: 'rgba(52,183,130,0.50)', size: 14, x: 0, y: 0 },
        },
        edges: {
          width: 0.9,
          color: {
            color:     'rgba(55,150,120,0.30)',
            highlight: 'rgba(100,220,170,0.70)',
            hover:     'rgba(80,190,150,0.50)',
            inherit: false,
          },
          font: { size: 9, color: 'rgba(110,180,150,0.65)', strokeWidth: 0, align: 'middle' },
          smooth: { type: 'curvedCW', roundness: 0.2 },
          selectionWidth: 0, hoverWidth: 0,
        },
        physics: sharedPhysics,
        interaction: { hover: true, tooltipDelay: 200, hideEdgesOnDrag: false, navigationButtons: false, keyboard: false, zoomSpeed: 0.6 },
        layout: { improvedLayout: false },
      };
    }
    return {
      nodes: {
        shape: 'dot', size: 12, borderWidth: 1.5,
        font: { size: 12, color: '#1e2926', face: 'Nunito, sans-serif' },
      },
      edges: {
        width: 1.2,
        color: { color: '#5aac8a', highlight: '#2b7a5a', hover: '#3d9e73', inherit: false },
        smooth: { type: 'curvedCW', roundness: 0.15 },
        selectionWidth: 0, hoverWidth: 0,
      },
      physics: sharedPhysics,
      interaction: { hover: true, tooltipDelay: 200, zoomSpeed: 0.6 },
      layout: { improvedLayout: false },
    };
  }, []);

  // ── Per-node visual props (bright state) ─────────────────────
  const computeNodeProps = useCallback((nodes, edges) => {
    const isDark = document.documentElement.getAttribute('data-theme') === 'dark';
    const degree = {};
    nodes.forEach(n => { degree[n.id] = 0; });
    edges.forEach(e => {
      if (degree[e.from] !== undefined) degree[e.from]++;
      if (degree[e.to]   !== undefined) degree[e.to]++;
    });
    const maxDeg = Math.max(1, ...Object.values(degree));

    return nodes.map(n => {
      const d        = degree[n.id] || 0;
      const size     = isDark ? 7 + Math.round((d / maxDeg) * 19) : 9 + Math.round((d / maxDeg) * 15);
      const shadowSz = isDark ? 10 + Math.round((d / maxDeg) * 18) : undefined;
      const color    = isDark
        ? { background: '#2a7a5a', border: 'transparent',
            highlight: { background: '#38c87a', border: 'transparent' },
            hover:      { background: '#34a86a', border: 'transparent' } }
        : { background: '#52b788', border: '#2b7a5a',
            highlight: { background: '#80d5b8', border: '#1a4d38' } };

      // Destructure to exclude x/y — stale coordinates would override physics positions
      const { x, y, ...rest } = n;
      return {
        ...rest, id: n.id, label: n.label, title: n.semantic_type || '',
        color, size, borderWidth: 0,
        font: { color: isDark ? 'rgba(232,242,236,0.85)' : '#1e2926' },
        ...(isDark && shadowSz
          ? { shadow: { enabled: true, color: 'rgba(52,183,130,0.55)', size: shadowSz, x: 0, y: 0 } }
          : {}),
      };
    });
  }, []);

  const buildNodeDataset = useCallback((vis, nodes, edges) =>
    new vis.DataSet(computeNodeProps(nodes, edges)),
  [computeNodeProps]);

  // ── Unified dim/highlight: selectedId=null → dim everything ──
  const applySelection = useCallback((selectedId, connectedIds = new Set()) => {
    const ds = nodeDatasetRef.current;
    if (!ds) return;
    const isDark = document.documentElement.getAttribute('data-theme') === 'dark';

    // Compute bright props for the whole graph (preserves size/shadow scaling)
    const brightMap = new Map(
      computeNodeProps(allNodesRef.current, allEdgesRef.current).map(p => [p.id, p])
    );

    // Dim nodes: opaque canvas-color fill so edges are occluded behind the node,
    // with a matching teal border ring. All interaction states identical → no hover flicker.
    const dimBg     = isDark ? '#060f09' : '#f0f7f4';
    const dimBorder = isDark ? 'rgba(42,122,90,0.45)' : 'rgba(43,122,90,0.35)';
    const dimState  = { background: dimBg, border: dimBorder };
    const dimProps = n => ({
      id: n.id,
      borderWidth: 1.5,
      color: { background: dimBg, border: dimBorder,
               highlight: dimState, hover: dimState },
      font:   { color: isDark ? 'rgba(232,242,236,0.28)' : 'rgba(30,41,38,0.28)' },
      shadow: { enabled: false },
    });

    ds.update(allNodesRef.current.map(n => {
      const isActive = n.id === selectedId || connectedIds.has(n.id);
      return isActive ? brightMap.get(n.id) : dimProps(n);
    }));
  }, [computeNodeProps]);

  // ── Shared selectNode handler ────
  const handleSelectNode = useCallback((nodeId) => {
    selectedRef.current = nodeId;
    const node   = allNodesRef.current.find(n => n.id === nodeId);
    const nedges = allEdgesRef.current.filter(e => e.from === nodeId || e.to === nodeId);
    const nids   = [...new Set(nedges.map(e => e.from === nodeId ? e.to : e.from))];
    const nnodes = allNodesRef.current
      .filter(n => nids.includes(n.id))
      .map(n => {
        const e = nedges.find(e => (e.from === nodeId && e.to === n.id) || (e.from === n.id && e.to === nodeId));
        return { ...n, relation: e?.label || '关联' };
      });
    setCurrentNode(node || null);
    setNeighbors(nnodes);
    applySelection(nodeId, new Set(nids));
  }, [applySelection]);

  const handleDeselectNode = useCallback(() => {
    setCurrentNode(null);
    setNeighbors([]);
    selectedRef.current = null;
    applySelection(null);   // dim everything
  }, [applySelection]);

  // ── Build network, wire events, auto-select main node ────
  const buildNetwork = useCallback((vis, nodeDataset, edgeDataset, conceptName) => {
    if (networkRef.current) networkRef.current.destroy();
    if (unpinTimerRef.current) {
      clearTimeout(unpinTimerRef.current);
      unpinTimerRef.current = null;
    }
    pinnedNodeRef.current = null;
    nodeDatasetRef.current = nodeDataset;

    const net = new vis.Network(
      containerRef.current,
      { nodes: nodeDataset, edges: edgeDataset },
      getGraphOptions()
    );
    networkRef.current = net;

    net.on('selectNode',   params => { if (params.nodes.length) handleSelectNode(params.nodes[0]); });
    net.on('deselectNode', handleDeselectNode);

    // Activate node + neighbours on drag start (vis doesn't fire selectNode during drag)
    net.on('dragStart', params => {
      if (!params.nodes.length) return;
      const nodeId = params.nodes[0];

      // Cancel any pending unpin timer from a previous drag
      if (unpinTimerRef.current) {
        clearTimeout(unpinTimerRef.current);
        unpinTimerRef.current = null;
      }

      // Unpin the previously-pinned node (could be this node or a different one)
      if (pinnedNodeRef.current !== null && nodeDatasetRef.current) {
        nodeDatasetRef.current.update({
          id: pinnedNodeRef.current,
          fixed: { x: false, y: false },
        });
        pinnedNodeRef.current = null;
      }

      handleSelectNode(nodeId);
    });

    // After drop: pin node so applySelection's ds.update() doesn't snap position.
    // Unpin as soon as physics stabilizes, with an 800ms hard cap.
    // IMPORTANT: never write x/y into the DataSet — vis-network tracks position internally.
    net.on('dragEnd', params => {
      if (!params.nodes.length) return;
      const nodeId = params.nodes[0];

      nodeDatasetRef.current.update({ id: nodeId, fixed: { x: true, y: true } });
      pinnedNodeRef.current = nodeId;

      if (unpinTimerRef.current) clearTimeout(unpinTimerRef.current);

      const onStabilized = () => {
        if (nodeDatasetRef.current && pinnedNodeRef.current === nodeId) {
          nodeDatasetRef.current.update({ id: nodeId, fixed: { x: false, y: false } });
          pinnedNodeRef.current = null;
        }
      };
      net.once('stabilized', onStabilized);

      // 800ms fallback — unpin even if the graph never fully stabilizes
      unpinTimerRef.current = setTimeout(() => {
        net.off('stabilized', onStabilized);
        unpinTimerRef.current = null;
        if (nodeDatasetRef.current && pinnedNodeRef.current === nodeId) {
          nodeDatasetRef.current.update({ id: nodeId, fixed: { x: false, y: false } });
          pinnedNodeRef.current = null;
        }
      }, 800);
    });

    // Dim all nodes immediately (before user interaction)
    applySelection(null);

    // After physics settles: auto-select main node (physics stays ON)
    net.once('stabilized', () => {
      const allN     = allNodesRef.current;
      const allE     = allEdgesRef.current;
      const degreeOf = id => allE.filter(e => e.from === id || e.to === id).length;
      const main     = allN.find(n => n.label === conceptName || n.name === conceptName)
                    || [...allN].sort((a, b) => degreeOf(b.id) - degreeOf(a.id))[0];
      if (!main) return;

      net.selectNodes([main.id]);
      net.focus(main.id, { scale: 1.0, animation: { duration: 600, easingFunction: 'easeInOutQuad' } });
      handleSelectNode(main.id);


    });

    return net;
  }, [getGraphOptions, handleSelectNode, handleDeselectNode, applySelection]);

  // ── Concept graph load (exact → contains+similarity fallback) ──
  const loadConceptGraph = useCallback(async (conceptName) => {
    setLoading(true);
    setError(null);
    setCurrentNode(null);
    setNeighbors([]);
    setSearchResults([]);
    skipSearchRef.current = true;
    setSearchTerm(conceptName);
    try {
      const vis = await loadVis();
      const q   = encodeURIComponent(conceptName);

      // 1st: exact
      const rExact = await graphFetch(`/api/graph?concepts=${q}&depth=2&exact=true&limit=100`);
      if (!rExact.ok) throw new Error(`HTTP ${rExact.status}`);
      const dExact = await rExact.json();
      let nodes = dExact.nodes || [];
      let edges = dExact.edges || [];

      // 2nd: if exact found nothing → contains + similarity in parallel, merged
      if (nodes.length === 0) {
        const [rC, rS] = await Promise.all([
          graphFetch(`/api/graph?concepts=${q}&depth=2&limit=100`),
          graphFetch(`/api/graph?concepts=${q}&depth=2&similarity=true&limit=100`),
        ]);
        const nodeMap = new Map();
        const edgeSet = new Set();
        const mergedEdges = [];
        for (const r of [rC, rS]) {
          if (!r.ok) continue;
          const d = await r.json();
          for (const n of d.nodes || []) nodeMap.set(n.id, n);
          for (const e of d.edges || []) {
            const key = `${e.from}__${e.to}__${e.label ?? ''}`;
            if (!edgeSet.has(key)) { edgeSet.add(key); mergedEdges.push(e); }
          }
        }
        nodes = [...nodeMap.values()];
        edges = mergedEdges;
      }

      if (nodes.length === 0) {
        setError(`未找到节点"${conceptName}"，请尝试简体字或其他关键词`);
        return;
      }

      allNodesRef.current = nodes;
      allEdgesRef.current = edges;
      if (!containerRef.current) return;

      const nodeDataset = buildNodeDataset(vis, nodes, edges);
      const edgeDataset = new vis.DataSet(edges);
      buildNetwork(vis, nodeDataset, edgeDataset, conceptName);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [buildNodeDataset, buildNetwork]);

  // ── On mount: load default concept ────
  useEffect(() => {
    loadConceptGraph(DEFAULT_CONCEPT);
  }, [loadConceptGraph]);

  // ── Autocomplete search ────
  useEffect(() => {
    if (skipSearchRef.current) { skipSearchRef.current = false; return; }
    if (!searchTerm.trim()) { setSearchResults([]); return; }
    const timer = setTimeout(async () => {
      setSearchLoading(true);
      try {
        const res = await graphFetch(`/api/search/nodes?prefix=${encodeURIComponent(searchTerm.trim())}&limit=20`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        setSearchResults(await res.json() || []);
      } catch {
        setSearchResults([]);
      } finally {
        setSearchLoading(false);
      }
    }, 400);
    return () => clearTimeout(timer);
  }, [searchTerm]);

  const handleSearchKeyDown = e => {
    if (e.key === 'Enter' && searchTerm.trim()) loadConceptGraph(searchTerm.trim());
  };

  const hlFn = (() => {
    if (!searchTerm) return s => s;
    const re = new RegExp(searchTerm.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi');
    return label => label.replace(re, m => `<mark>${m}</mark>`);
  })();

  return (
    <SubpageLayout>
      <div className={styles.wrapper}>

        <aside className={styles.sidebar}>
          <div className={styles.card}>
            <h3 className={styles.cardTitle}>节点搜索</h3>
            <input
              className={styles.searchInput}
              type="text"
              placeholder="输入关键词搜索…"
              value={searchTerm}
              onChange={e => setSearchTerm(e.target.value)}
              onKeyDown={handleSearchKeyDown}
            />
            <div className={styles.searchResults}>
              {searchLoading && <div className={styles.infoEmpty}>搜索中…</div>}
              {!searchLoading && searchTerm && searchResults.length === 0 && (
                <div className={styles.infoEmpty}>无匹配节点</div>
              )}
              {!searchTerm && <div className={styles.infoEmpty}>请输入关键词搜索节点</div>}
              {!searchLoading && searchResults.map((n, i) => (
                <div
                  key={`${n.name}-${i}`}
                  className={styles.resultItem}
                  onClick={() => loadConceptGraph(n.name)}
                  dangerouslySetInnerHTML={{ __html: hlFn(n.name) }}
                />
              ))}
            </div>
          </div>

          <div className={styles.card}>
            <h3 className={styles.cardTitle}>当前节点信息</h3>
            {currentNode
              ? <div>
                  <p className={styles.nodeInfoRow}><strong>名称：</strong>{currentNode.label}</p>
                  <p className={styles.nodeInfoRow}><strong>类型：</strong>{currentNode.semantic_type || '未分类'}</p>
                  {currentNode.desc && <p className={styles.nodeInfoRow}><strong>描述：</strong>{currentNode.desc}</p>}
                </div>
              : <div className={styles.infoEmpty}>请选中一个节点</div>
            }
          </div>

          <div className={`${styles.card} ${styles.cardFlex}`}>
            <h3 className={styles.cardTitle}>邻近节点信息</h3>
            {neighbors.length === 0
              ? <div className={styles.infoEmpty}>请先选中一个节点</div>
              : neighbors.map(n => (
                  <div key={n.id} className={styles.neighborItem}>
                    <span>{n.label}</span>
                    <span className={styles.neighborTag}>{n.relation}</span>
                  </div>
                ))
            }
          </div>
        </aside>

        <div className={styles.graphArea}>
          {loading && (
            <div className={styles.placeholder}>
              <div className={styles.spinner} />
              <span>知识图谱加载中…</span>
            </div>
          )}
          {error && (
            <div className={styles.placeholder}>
              <span style={{ color: '#e53935' }}>图谱加载失败：{error}</span>
            </div>
          )}
          <div ref={containerRef} className={styles.canvas} />
        </div>
      </div>
    </SubpageLayout>
  );
}
