// 根组件：未登录 → 登录页；已登录 → 控制台
import Login from './components/Login';
import Shell from './components/Shell';
import { useApp } from './state';

export default function App() {
  const { ready, account } = useApp();
  if (!ready) {
    return (
      <div className="app-boot">
        <span className="app-boot-mark" aria-hidden="true">A</span>
        <p>正在连接 AgentScope…</p>
      </div>
    );
  }
  return account ? <Shell /> : <Login />;
}
