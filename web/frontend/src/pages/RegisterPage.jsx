// pages/RegisterPage.jsx
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { authFetch } from '../utils/api';
import { useTheme } from '../context/ThemeContext';
import styles from './SignInPage.module.css'; // reuse same styles

export default function RegisterPage() {
  const { theme, toggle } = useTheme();
  const navigate = useNavigate();
  const [form, setForm] = useState({ username: '', password: '', confirm: '' });
  const [status, setStatus] = useState({ msg: '', type: '' });
  const [loading, setLoading] = useState(false);

  const update = (k) => (e) => setForm(f => ({ ...f, [k]: e.target.value }));

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (form.password !== form.confirm) {
      return setStatus({ msg: '两次密码不一致', type: 'error' });
    }
    setLoading(true);
    try {
      const res = await authFetch('/auth/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: form.username, password: form.password }),
      });
      const data = await res.json();
      if (res.ok) {
        setStatus({ msg: '✓ 注册成功！正在跳转…', type: 'success' });
        setTimeout(() => navigate('/signin'), 1200);
      } else {
        setStatus({ msg: data.error || '注册失败', type: 'error' });
        setLoading(false);
      }
    } catch {
      setStatus({ msg: '无法连接服务器', type: 'error' });
      setLoading(false);
    }
  };

  return (
    <div className={styles.page}>
      <div className={styles.panelLeft}>
        <div className={styles.arc} /><div className={styles.arc} />
        <div className={styles.brand}>
          <div className={styles.brandLogo}>TCM LLM</div>
          <div className={styles.brandSub}>中医药智能平台<br />Traditional Chinese Medicine · AI</div>
          <div className={styles.brandTagline}>Knowledge · Intelligence · Healing</div>
        </div>
      </div>

      <div className={styles.panelRight}>
        <Link to="/signin" className={styles.backLink}><i className="fas fa-arrow-left" /> 返回登录</Link>
        <button className={styles.themeBtn} onClick={toggle}>{theme === 'dark' ? '☀️' : '🌙'}</button>

        <div className={styles.card}>
          <div className={styles.cardHeader}>
            <div className={styles.cardIcon}>🌱</div>
            <div className={styles.cardTitle}>创建账户</div>
            <div className={styles.cardSubtitle}>加入中医药智能平台</div>
          </div>

          {status.msg && (
            <div className={`${styles.statusMsg} ${styles[status.type]}`}>{status.msg}</div>
          )}

          <form onSubmit={handleSubmit}>
            {[
              { label: '用户名', key: 'username', type: 'text',     icon: 'fa-user',  placeholder: '请输入用户名' },
              { label: '密码',   key: 'password', type: 'password', icon: 'fa-lock',  placeholder: '请输入密码' },
              { label: '确认密码', key: 'confirm', type: 'password', icon: 'fa-lock',  placeholder: '再次输入密码' },
            ].map(({ label, key, type, icon, placeholder }) => (
              <div key={key} className={styles.formGroup}>
                <label className={styles.formLabel}>{label}</label>
                <div className={styles.inputWrap}>
                  <i className={`fas ${icon} ${styles.inputIcon}`} />
                  <input className={styles.formControl} type={type} placeholder={placeholder}
                    value={form[key]} onChange={update(key)} required />
                </div>
              </div>
            ))}

            <button type="submit" className={styles.submitBtn} disabled={loading}>
              {loading ? '注册中…' : '注册'}
            </button>
            <Link to="/signin" className={styles.registerLink}>已有账户？立即登录</Link>
          </form>
        </div>
      </div>
    </div>
  );
}
