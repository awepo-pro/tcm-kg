// pages/TranslatePage.jsx
import SubpageLayout from '../components/SubpageLayout';
import styles from './PlaceholderPage.module.css';

export default function TranslatePage() {
  return (
    <SubpageLayout>
      <div className={styles.center}>
        <div className={styles.icon}>🌏</div>
        <h2>中医翻译</h2>
        <p>此功能正在开发中，敬请期待。</p>
      </div>
    </SubpageLayout>
  );
}
