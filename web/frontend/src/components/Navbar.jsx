// components/Navbar.jsx
import { Link, NavLink } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import styles from './Navbar.module.css';

const NAV_LINKS = [
  { to: '/chat',       label: '智能对话' },
  { to: '/translate',  label: '中医翻译' },
  { to: '/consult',    label: '寻医问诊' },
  { to: '/graph',      label: '知识图谱' },
];

export default function Navbar() {
  const { user, logout } = useAuth();
  const { theme, toggle } = useTheme();

  return (
    <nav className={styles.nav}>
      <div className={styles.bar}>
        <Link to="/" className={styles.logo}>TCM LLM</Link>

        <div className={styles.links}>
          {NAV_LINKS.map(({ to, label }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                `${styles.item} ${isActive ? styles.active : ''}`
              }
            >
              {label}
            </NavLink>
          ))}
        </div>

        <div className={styles.actions}>
          <button className={styles.themeBtn} onClick={toggle} aria-label="Toggle theme">
            {theme === 'dark' ? '☀️' : '🌙'}
          </button>
          {user ? (
            <div className={styles.userRow}>
              <span className={styles.username}>{user.username}</span>
              <button className={styles.authBtn} onClick={logout}>登出</button>
            </div>
          ) : (
            <Link to="/signin" className={styles.authBtn}>登录 / Sign In</Link>
          )}
        </div>
      </div>
    </nav>
  );
}
