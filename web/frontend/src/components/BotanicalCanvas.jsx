// components/BotanicalCanvas.jsx
import { useEffect, useRef } from 'react';
import { useTheme } from '../context/ThemeContext';

const GLYPHS = ['🌿','🍃','🌱','⟡','✦','❋','✿','⋆','❀','☘','𖦹','🫚'];
const rand = (a, b) => a + Math.random() * (b - a);

export default function BotanicalCanvas({ style }) {
  const canvasRef = useRef(null);
  const { theme } = useTheme();
  const particlesRef = useRef([]);
  const rafRef = useRef(null);

  const init = (canvas) => {
    const isDark = theme === 'dark';
    const count  = Math.min(42, Math.floor(canvas.width / 38));
    particlesRef.current = Array.from({ length: count }, () => ({
      glyph:    GLYPHS[Math.floor(Math.random() * GLYPHS.length)],
      x:        rand(0, canvas.width),
      y:        rand(-canvas.height * 0.6, canvas.height * 1.1),
      size:     rand(11, 27),
      speedY:   rand(0.22, 0.65),
      speedX:   rand(-0.1, 0.1),
      rot:      rand(0, Math.PI * 2),
      rotSpeed: rand(-0.005, 0.005),
      alpha:    rand(0.12, isDark ? 0.28 : 0.38),
    }));
  };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');

    const resize = () => {
      canvas.width  = window.innerWidth;
      canvas.height = window.innerHeight;
      init(canvas);
    };

    const draw = () => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      for (const p of particlesRef.current) {
        ctx.save();
        ctx.globalAlpha = p.alpha;
        ctx.font        = `${p.size}px serif`;
        ctx.translate(p.x, p.y);
        ctx.rotate(p.rot);
        ctx.fillText(p.glyph, -p.size / 2, p.size / 2);
        ctx.restore();
        p.y   -= p.speedY;
        p.x   += p.speedX;
        p.rot += p.rotSpeed;
        if (p.y < -60)                p.y = canvas.height + 50;
        if (p.x < -60)                p.x = canvas.width  + 50;
        if (p.x > canvas.width  + 60) p.x = -50;
      }
      rafRef.current = requestAnimationFrame(draw);
    };

    resize();
    draw();
    window.addEventListener('resize', resize);
    return () => {
      window.removeEventListener('resize', resize);
      cancelAnimationFrame(rafRef.current);
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [theme]);

  return (
    <canvas
      ref={canvasRef}
      style={{
        position: 'fixed', inset: 0, pointerEvents: 'none', zIndex: 0,
        ...style,
      }}
    />
  );
}
