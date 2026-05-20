// App.jsx
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { AuthProvider } from './context/AuthContext';
import { ThemeProvider } from './context/ThemeContext';

import HomePage      from './pages/HomePage';
import SignInPage    from './pages/SignInPage';
import RegisterPage  from './pages/RegisterPage';
import ChatPage      from './pages/ChatPage';
import TranslatePage from './pages/TranslatePage';
import ConsultPage   from './pages/ConsultPage';
import GraphPage       from './pages/GraphPage';
import GraphDetailPage from './pages/GraphDetailPage';

import './styles/globals.css';

export default function App() {
  return (
    <ThemeProvider>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/"          element={<HomePage />} />
            <Route path="/signin"    element={<SignInPage />} />
            <Route path="/register"  element={<RegisterPage />} />
            <Route path="/chat"      element={<ChatPage />} />
            <Route path="/chat/:convKey" element={<ChatPage />} />
            <Route path="/translate" element={<TranslatePage />} />
            <Route path="/consult"   element={<ConsultPage />} />
            <Route path="/graph"        element={<GraphPage />} />
            <Route path="/graph-detail" element={<GraphDetailPage />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </ThemeProvider>
  );
}
