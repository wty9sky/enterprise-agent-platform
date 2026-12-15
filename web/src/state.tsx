// 全局状态：账号、租户/操作人、会话、健康状态；以及通用的 toast
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { api, onUnauthorized, setCsrfToken } from './api';
import type { Account, Health, SessionRow, Tenant } from './types';

const LS = { org: 'agentscope.orgId', user: 'agentscope.userId', session: 'agentscope.sessionId' };

type ToastKind = 'ok' | 'warn' | 'err';
export interface ToastItem { id: number; kind: ToastKind; text: string }

interface AppState {
  ready: boolean;
  account: Account | null;
  health: Health | null;
  tenants: Tenant[];
  org: Tenant | null;
  user: { userId: string; name: string; role: string } | null;
  sessions: SessionRow[];
  session: SessionRow | null;
  toasts: ToastItem[];
  isAdmin: boolean;
  isPlatformAdmin: boolean;
  impersonating: boolean;
  planMode: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (payload: { orgName: string; slug: string; email: string; password: string; displayName: string }) => Promise<void>;
  join: (payload: { code: string; email: string; password: string; displayName: string }) => Promise<void>;
  logout: () => Promise<void>;
  changePassword: (oldPassword: string, newPassword: string) => Promise<void>;
  toast: (kind: ToastKind, text: string) => void;
  dismissToast: (id: number) => void;
  selectOrg: (orgId: string) => void;
  selectUser: (userId: string) => void;
  selectSession: (sessionId: string) => void;
  refreshHealth: () => Promise<void>;
  refreshTenants: () => Promise<void>;
  refreshSessions: () => Promise<void>;
  createSession: () => Promise<void>;
  deleteSession: (sessionId: string) => Promise<void>;
  setPlanMode: (enabled: boolean) => Promise<void>;
}

const Context = createContext<AppState | null>(null);

export function useApp(): AppState {
  const value = useContext(Context);
  if (!value) throw new Error('useApp 必须在 AppProvider 内使用');
  return value;
}

function preferredOrgId(account: Account | null, rows: Tenant[]): string {
  // 登录后默认进入招聘行业工作台；招聘租户不可用时回落到账号所属租户。
  if (rows.some((row) => row.orgId === 'hr-shared-service')) return 'hr-shared-service';
  return account?.orgId || '';
}

function pickUser(tenant: Tenant | null, userId: string | null) {
  if (!tenant) return null;
  const found = tenant.users.find((item) => item.userId === userId);
  const chosen = found || tenant.users[0] || null;
  return chosen ? { userId: chosen.userId, name: chosen.name, role: chosen.role } : null;
}

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [ready, setReady] = useState(false);
  const [account, setAccount] = useState<Account | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [orgId, setOrgId] = useState<string>(() => localStorage.getItem(LS.org) || '');
  const [userId, setUserId] = useState<string>(() => localStorage.getItem(LS.user) || '');
  const [sessions, setSessions] = useState<SessionRow[]>([]);
  const [sessionId, setSessionId] = useState<string>(() => localStorage.getItem(LS.session) || '');
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [planMode, setPlanModeFlag] = useState(false);
  const toastSeq = useRef(0);

  const toast = useCallback((kind: ToastKind, text: string) => {
    const id = ++toastSeq.current;
    setToasts((prev) => [...prev.slice(-3), { id, kind, text }]);
    window.setTimeout(() => setToasts((prev) => prev.filter((item) => item.id !== id)), 4200);
  }, []);

  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const refreshHealth = useCallback(async () => {
    try {
      setHealth(await api.health());
    } catch {
      /* 健康检查失败不阻塞界面 */
    }
  }, []);

  const refreshTenants = useCallback(async () => {
    try {
      setTenants(await api.tenants());
    } catch {
      setTenants([]);
    }
  }, []);

  const org = useMemo(() => tenants.find((item) => item.orgId === orgId) || tenants[0] || null, [tenants, orgId]);
  const user = useMemo(() => pickUser(org, userId), [org, userId]);
  const session = useMemo(() => sessions.find((item) => item.sessionId === sessionId) || null, [sessions, sessionId]);
  const isAdmin = !!account && (account.role === 'org_admin' || account.role === 'platform_admin');
  const isPlatformAdmin = account?.role === 'platform_admin';
  const impersonating = isPlatformAdmin && !!org && org.orgId !== account?.orgId;

  const refreshSessions = useCallback(async () => {
    if (!org || !user) {
      setSessions([]);
      return;
    }
    try {
      const rows = await api.sessions(org.orgId, user.userId);
      setSessions(rows);
      setSessionId((current) => {
        if (current && rows.some((row) => row.sessionId === current)) return current;
        return rows[0]?.sessionId || '';
      });
    } catch {
      setSessions([]);
    }
  }, [org, user]);

  // 启动：会话探测 → 拉健康/租户
  useEffect(() => {
    (async () => {
      const check = await api.health().catch(() => null);
      if (check) setHealth(check);
      const session = await api.session().catch(() => null);
      if (session?.csrfToken) setCsrfToken(session.csrfToken);
      if (session?.authenticated && session.account) {
        const rows = await api.tenants().catch(() => []);
        const initialOrgId = preferredOrgId(session.account, rows);
        const initialTenant = rows.find((row) => row.orgId === initialOrgId) || null;
        setAccount(session.account);
        setTenants(rows);
        localStorage.setItem(LS.org, initialOrgId);
        setOrgId(initialOrgId);
        const initialUserId = initialTenant?.users.find((item) => item.userId === session.account?.userId)?.userId
          || initialTenant?.users[0]?.userId
          || session.account.userId;
        localStorage.setItem(LS.user, initialUserId);
        setUserId(initialUserId);
      }
      setReady(true);
    })();
  }, []);

  useEffect(() => {
    onUnauthorized(() => {
      setAccount(null);
      setTenants([]);
      setSessions([]);
    });
  }, []);

  useEffect(() => {
    if (!account) return;
    refreshSessions();
  }, [account, org?.orgId, user?.userId, refreshSessions]);

  useEffect(() => {
    if (orgId) localStorage.setItem(LS.org, orgId);
  }, [orgId]);
  useEffect(() => {
    if (userId) localStorage.setItem(LS.user, userId);
  }, [userId]);
  useEffect(() => {
    if (sessionId) localStorage.setItem(LS.session, sessionId);
    setPlanModeFlag(false);
  }, [sessionId]);

  // 选中会话后同步计划模式
  useEffect(() => {
    if (!org || !user || !sessionId) {
      setPlanModeFlag(false);
      return;
    }
    api
      .planState(org.orgId, user.userId, sessionId)
      .then((state) => setPlanModeFlag(!!state.planMode))
      .catch(() => setPlanModeFlag(false));
  }, [org?.orgId, user?.userId, sessionId]);

  const finishLogin = useCallback(async (payload: { csrfToken: string; account: Account }) => {
    setCsrfToken(payload.csrfToken);
    setAccount(payload.account);
    const rows = await api.tenants();
    const nextOrgId = preferredOrgId(payload.account, rows);
    const nextTenant = rows.find((row) => row.orgId === nextOrgId) || null;
    const nextUserId = nextTenant?.users.find((item) => item.userId === payload.account.userId)?.userId
      || nextTenant?.users[0]?.userId
      || payload.account.userId;
    setTenants(rows);
    setOrgId(nextOrgId);
    setUserId(nextUserId);
    localStorage.setItem(LS.org, nextOrgId);
    localStorage.setItem(LS.user, nextUserId);
    await refreshHealth();
  }, [refreshHealth]);

  const login = useCallback(
    async (email: string, password: string) => {
      const result = await api.login(email, password);
      await finishLogin(result);
    },
    [finishLogin],
  );

  const register = useCallback(
    async (payload: { orgName: string; slug: string; email: string; password: string; displayName: string }) => {
      const result = await api.register(payload);
      await finishLogin(result);
    },
    [finishLogin],
  );

  const join = useCallback(
    async (payload: { code: string; email: string; password: string; displayName: string }) => {
      const result = await api.join(payload);
      await finishLogin(result);
    },
    [finishLogin],
  );

  const logout = useCallback(async () => {
    await api.logout().catch(() => undefined);
    setAccount(null);
    setTenants([]);
    setSessions([]);
    setSessionId('');
    localStorage.removeItem(LS.session);
    toast('ok', '已退出登录');
  }, [toast]);

  const changePassword = useCallback(
    async (oldPassword: string, newPassword: string) => {
      await api.changePassword(oldPassword, newPassword);
      setAccount((prev) => (prev ? { ...prev, mustChangePassword: false } : prev));
    },
    [],
  );

  const selectOrg = useCallback(
    (nextOrgId: string) => {
      setOrgId(nextOrgId);
      const next = tenants.find((item) => item.orgId === nextOrgId) || null;
      const firstUser = next?.users[0]?.userId || '';
      setUserId(firstUser);
      setSessions([]);
      setSessionId('');
    },
    [tenants],
  );

  const selectUser = useCallback((nextUserId: string) => {
    setUserId(nextUserId);
    setSessions([]);
    setSessionId('');
  }, []);

  const selectSession = useCallback((nextSessionId: string) => {
    setSessionId(nextSessionId);
  }, []);

  const createSession = useCallback(async () => {
    if (!org || !user) return;
    try {
      const created = await api.createSession({
        orgId: org.orgId,
        userId: user.userId,
        agentId: 'default',
        title: '新会话',
      });
      await refreshSessions();
      setSessionId(created.sessionId);
    } catch (error) {
      toast('err', (error as Error).message);
    }
  }, [org, user, refreshSessions, toast]);

  const deleteSession = useCallback(
    async (targetId: string) => {
      if (!org || !user) return;
      try {
        await api.deleteSession(org.orgId, user.userId, targetId);
        if (sessionId === targetId) setSessionId('');
        await refreshSessions();
        toast('ok', '会话已删除');
      } catch (error) {
        toast('err', (error as Error).message);
      }
    },
    [org, user, sessionId, refreshSessions, toast],
  );

  const setPlanMode = useCallback(
    async (enabled: boolean) => {
      if (!org || !user || !sessionId) return;
      try {
        const result = (await api.setPlanMode({
          orgId: org.orgId,
          userId: user.userId,
          sessionId,
          enabled,
        })) as { planMode: boolean };
        setPlanModeFlag(!!result.planMode);
        toast('ok', result.planMode ? '已进入计划模式（只读）' : '已退出计划模式');
      } catch (error) {
        toast('err', (error as Error).message);
      }
    },
    [org, user, sessionId, toast],
  );

  const value: AppState = {
    ready,
    account,
    health,
    tenants,
    org,
    user,
    sessions,
    session,
    toasts,
    isAdmin,
    isPlatformAdmin,
    impersonating,
    planMode,
    login,
    register,
    join,
    logout,
    changePassword,
    toast,
    dismissToast,
    selectOrg,
    selectUser,
    selectSession,
    refreshHealth,
    refreshTenants,
    refreshSessions,
    createSession,
    deleteSession,
    setPlanMode,
  };

  return <Context.Provider value={value}>{children}</Context.Provider>;
}