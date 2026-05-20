// pages/HomePage.jsx
import { useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import BotanicalCanvas from '../components/BotanicalCanvas';
import Navbar from '../components/Navbar';
import styles from './HomePage.module.css';

const SERVICE_CARDS = [
  { icon: '🌿', title: '智能对话', desc: '基于经典医案与现代文献的深度智能问答系统。', to: '/chat' },
  { icon: '🌏', title: '中医翻译', desc: '打破语言隔阂，精准翻译中医术语与古籍精髓。', to: '/translate' },
  { icon: '🩺', title: '寻医问诊', desc: '模拟中医辨证，提供个性化的健康管理与分析建议。', to: '/consult' },
  { icon: '💎', title: '知识图谱', desc: '探索中药、经络与方剂之间错综复杂的知识网络。', to: '/graph' },
];

export default function HomePage() {
  const cardsRef = useRef([]);

  useEffect(() => {
    const obs = new IntersectionObserver(entries => {
      entries.forEach(e => {
        if (e.isIntersecting) {
          e.target.classList.add(styles.visible);
          obs.unobserve(e.target);
        }
      });
    }, { threshold: 0.1 });
    cardsRef.current.forEach(c => c && obs.observe(c));
    return () => obs.disconnect();
  }, []);

  return (
    <>
      <BotanicalCanvas />
      <div className={styles.gridOverlay} />
      <div className={`${styles.glowOrb} ${styles.orb1}`} />
      <div className={`${styles.glowOrb} ${styles.orb2}`} />

      <Navbar />

      <header className={styles.hero}>
        <div className={styles.heroText}>
          <div className={styles.eyebrow}><span>🌿</span> Traditional Chinese Medicine · AI</div>
          <h1 className={styles.h1}>
            <span className={styles.serif}>中医药</span>
            <span className={styles.accent}>智能</span>平台
          </h1>
          <p className={styles.heroDesc}>
            结合传统草本医学智慧与前沿蓝色科技力量，<br />
            通过大语言模型开启中医辨证论治的新纪元。
          </p>
          <div className={styles.cta}>
            <Link to="/chat" className={styles.ctaPrimary}>
              <i className="fas fa-comments" /> 开始对话
            </Link>
            <Link to="/graph" className={styles.ctaSecondary}>
              <i className="fas fa-project-diagram" /> 探索图谱
            </Link>
          </div>
        </div>

        <div className={styles.heroVisual} aria-hidden="true">
          {[
            { cls: styles.card1, icon: '🌿', label: '智能问答', value: '深度', sub: '基于经典医案' },
            { cls: styles.card2, icon: '💎', label: '知识图谱', value: '全连通', sub: '中药 · 经络 · 方剂' },
            { cls: styles.card3, icon: '🌏', label: '双语翻译', value: '精准', sub: '术语与古籍精髓' },
          ].map(({ cls, icon, label, value, sub }) => (
            <div key={label} className={`${styles.statCard} ${cls}`}>
              <span className={styles.statIcon}>{icon}</span>
              <div className={styles.statLabel}>{label}</div>
              <div className={styles.statValue}>{value}</div>
              <div className={styles.statSub}>{sub}</div>
            </div>
          ))}
        </div>
      </header>

      <div className={styles.sectionLabel}><span>— 功能模块 —</span></div>

      <main className={styles.grid}>
        {SERVICE_CARDS.map(({ icon, title, desc, to }, i) => (
          <Link
            key={title}
            to={to}
            className={styles.serviceCard}
            ref={el => cardsRef.current[i] = el}
          >
            <span className={styles.iconBox}>{icon}</span>
            <h3>{title}</h3>
            <p>{desc}</p>
            <div className={styles.cardArrow}>进入 <i className="fas fa-arrow-right" /></div>
          </Link>
        ))}
      </main>

      <footer className={styles.footer}>© TCM LLM · 中医药智能平台</footer>
    </>
  );
}
