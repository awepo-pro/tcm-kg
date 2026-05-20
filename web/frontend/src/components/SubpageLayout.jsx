// components/SubpageLayout.jsx — shared wrapper for inner pages
import Navbar from './Navbar';
import styles from './SubpageLayout.module.css';

export default function SubpageLayout({ children }) {
  return (
    <div className={styles.root}>
      <Navbar />
      <main className={styles.main}>{children}</main>
    </div>
  );
}
