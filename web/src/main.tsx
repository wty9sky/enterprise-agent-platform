// 入口：挂载 React 根节点
import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { AppProvider } from './state';
import { NavigationProvider } from './navigation';
import '@arco-design/web-react/dist/css/arco.css';
import './styles/app.css';
import './styles/talent.css';

const container = document.getElementById('root');
if (!container) throw new Error('缺少 #root 节点');
createRoot(container).render(
  <React.StrictMode>
    <AppProvider>
      <NavigationProvider>
        <App />
      </NavigationProvider>
    </AppProvider>
  </React.StrictMode>,
);
