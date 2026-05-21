// pages/SignInPage.jsx
import { useState, useEffect, useMemo } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import styles from './SignInPage.module.css';

const GLYPHS = ['🌿','🍃','🌱','✦','🫚','❋','⋆','⟡','🌾'];

export default function SignInPage() {
  const { login, user } = useAuth();
  const { theme, toggle } = useTheme();
  const navigate = useNavigate();

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [status, setStatus] = useState({ msg: '', type: '' });
  const [loading, setLoading] = useState(false);

  // Already logged in → redirect
  useEffect(() => { if (user) navigate('/'); }, [user, navigate]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    setStatus({ msg: '', type: '' });
    const result = await login(username, password);
    if (result.ok) {
      setStatus({ msg: '✓ 登录成功！正在跳转…', type: 'success' });
      setTimeout(() => navigate('/'), 1200);
    } else {
      setStatus({ msg: result.error, type: 'error' });
      setLoading(false);
    }
  };

  return (
    <div className={styles.page}>
      {/* ── Left botanical panel ── */}
      <div className={styles.panelLeft}>
        <div className={styles.arc} />
        <div className={styles.arc} />
        <BotanicalLeaves />
        <div className={styles.brand}>
          <div className={styles.brandLogo}>TCM LLM</div>
          <div className={styles.brandSub}>中医药智能平台<br />Traditional Chinese Medicine · AI</div>
          <div className={styles.brandTagline}>Knowledge · Intelligence · Healing</div>
        </div>
      </div>

      {/* ── Right form panel ── */}
      <div className={styles.panelRight}>
        <Link to="/" className={styles.backLink}><i className="fas fa-arrow-left" /> 首页</Link>
        <button className={styles.themeBtn} onClick={toggle} aria-label="Toggle theme">
          {theme === 'dark' ? '☀️' : '🌙'}
        </button>

        <div className={styles.card}>
          <div className={styles.cardHeader}>
            <div className={styles.cardIcon}>🌿</div>
            <div className={styles.cardTitle}>欢迎回来</div>
            <div className={styles.cardSubtitle}>登录您的账户以继续</div>
          </div>

          {status.msg && (
            <div className={`${styles.statusMsg} ${styles[status.type]}`}>{status.msg}</div>
          )}

          <form onSubmit={handleSubmit}>
            <div className={styles.formGroup}>
              <label className={styles.formLabel}>用户名</label>
              <div className={styles.inputWrap}>
                <i className={`fas fa-user ${styles.inputIcon}`} />
                <input className={styles.formControl} type="text" placeholder="请输入用户名"
                  value={username} onChange={e => setUsername(e.target.value)} required />
              </div>
            </div>
            <div className={styles.formGroup}>
              <label className={styles.formLabel}>密码</label>
              <div className={styles.inputWrap}>
                <i className={`fas fa-lock ${styles.inputIcon}`} />
                <input className={styles.formControl} type="password" placeholder="请输入密码"
                  value={password} onChange={e => setPassword(e.target.value)} required />
              </div>
            </div>
            <button type="submit" className={styles.submitBtn} disabled={loading}>
              {loading ? '登录中…' : '登录'}
            </button>
            <Link to="/register" className={styles.registerLink}>创建新账户</Link>
          </form>
        </div>
      </div>
    </div>
  );
}

function BotanicalLeaves() {
  const leaves = useMemo(() => Array.from({ length: 22 }, (_, i) => {
    const size  = 12 + Math.random() * 22;
    const left  = Math.random() * 100;
    const dur   = 14 + Math.random() * 22;
    const delay = -(Math.random() * dur);
    return { i, glyph: GLYPHS[Math.floor(Math.random() * GLYPHS.length)], size, left, dur, delay };
  }), []);
  return (
    <div className={styles.botanicals}>
      {leaves.map(({ i, glyph, size, left, dur, delay }) => (
        <span key={i} className={styles.leaf} style={{
          '--sz': `${size}px`, left: `${left}%`, bottom: '-40px',
          animationDuration: `${dur}s`, animationDelay: `${delay}s`,
        }}>{glyph}</span>
      ))}
    </div>
  );
}
