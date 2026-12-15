// 登录 / 注册新租户
import React, { useEffect, useState } from 'react';
import { Activity, ArrowRight, Eye, EyeOff, ScrollText, ShieldCheck } from 'lucide-react';
import { useApp } from '../state';
import { Field } from '../ui';
import { cls } from '../util';

type AuthTab = 'login' | 'register';

export default function Login() {
  const { login, register, health, toast } = useApp();
  const [tab, setTab] = useState<AuthTab>('login');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [showPassword, setShowPassword] = useState(false);

  useEffect(() => {
    document.body.classList.add('auth-mode');
    document.title = 'AgentScope 企业级 Agent 平台 · 多租户智能体控制台';
    return () => document.body.classList.remove('auth-mode');
  }, []);

  const [loginForm, setLoginForm] = useState({ email: '', password: '' });
  const [registerForm, setRegisterForm] = useState({
    orgName: '',
    slug: '',
    email: '',
    password: '',
    displayName: '',
  });

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      if (tab === 'login') await login(loginForm.email, loginForm.password);
      else await register(registerForm);
      toast('ok', tab === 'login' ? '登录成功' : '租户已创建');
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const switchTab = (next: AuthTab) => {
    setTab(next);
    setError('');
    setShowPassword(false);
  };

  const passwordToggle = (
    <button
      className="authx-eye"
      type="button"
      aria-label={showPassword ? '隐藏口令' : '显示口令'}
      onClick={() => setShowPassword((value) => !value)}
    >
      {showPassword ? <EyeOff /> : <Eye />}
    </button>
  );

  return (
    <main className="authx" id="loginView">
      <div className="authx-glow authx-glow-a" aria-hidden="true" />
      <div className="authx-glow authx-glow-b" aria-hidden="true" />
      <section className="authx-card">
        <aside className="authx-brand">
          <div className="authx-brand-top">
            <span className="authx-logo" aria-hidden="true">
              <svg viewBox="0 0 20 20">
                <rect x="2" y="2" width="7" height="7" rx="1.5" opacity="0.95" />
                <rect x="11" y="2" width="7" height="7" rx="1.5" opacity="0.55" />
                <rect x="2" y="11" width="7" height="7" rx="1.5" opacity="0.55" />
                <rect x="11" y="11" width="7" height="7" rx="1.5" opacity="0.85" />
              </svg>
            </span>
            <span className="authx-brand-word">
              <b>AgentScope</b>
              <small>企业级 Agent 平台</small>
            </span>
          </div>

          <div className="authx-pitch">
            <span className="authx-kicker">MULTI-TENANT AGENT PLATFORM</span>
            <h1>
              让每个业务动作，
              <br />
              都在权限边界内完成。
            </h1>
            <p>统一身份、权限、审批与审计，把对话、工具与技能沉淀为可复用的企业能力。</p>
          </div>

          <ul className="authx-points">
            <li>
              <ShieldCheck />
              <span>
                <b>租户隔离与角色权限</b>
                <small>组织、成员与工具调用各自独立</small>
              </span>
            </li>
            <li>
              <ScrollText />
              <span>
                <b>高风险动作人工审批</b>
                <small>写操作默认进入审批，过程可追溯</small>
              </span>
            </li>
            <li>
              <Activity />
              <span>
                <b>全链路审计与用量</b>
                <small>每一次调用都有记录与配额</small>
              </span>
            </li>
          </ul>

          <div className="authx-brand-foot">
            <span>v{health?.version || '—'}</span>
            {health?.agentscopeVersion ? <span>AgentScope {health.agentscopeVersion}</span> : null}
          </div>
        </aside>

        <div className="authx-pane">
          <div className="authx-mobile-brand">
            <span className="authx-logo" aria-hidden="true">
              <svg viewBox="0 0 20 20">
                <rect x="2" y="2" width="7" height="7" rx="1.5" opacity="0.95" />
                <rect x="11" y="2" width="7" height="7" rx="1.5" opacity="0.55" />
                <rect x="2" y="11" width="7" height="7" rx="1.5" opacity="0.55" />
                <rect x="11" y="11" width="7" height="7" rx="1.5" opacity="0.85" />
              </svg>
            </span>
            <span className="authx-brand-word">
              <b>AgentScope</b>
              <small>企业级 Agent 平台</small>
            </span>
          </div>

          <header className="authx-pane-head">
            <span className="authx-eyebrow">{tab === 'login' ? 'WELCOME BACK' : 'CREATE WORKSPACE'}</span>
            <h2>{tab === 'login' ? '登录控制台' : '创建新租户'}</h2>
            <p>{tab === 'login' ? '使用组织账号继续你的工作。' : '创建一个独立的租户空间，并成为首位管理员。'}</p>
          </header>

          <div className="authx-tabs" role="tablist" aria-label="账号入口">
            {([
              ['login', '登录'],
              ['register', '注册新租户'],
            ] as Array<[AuthTab, string]>).map(([key, label]) => (
              <button
                key={key}
                type="button"
                role="tab"
                id={`authTab-${key}`}
                aria-selected={tab === key}
                className={cls('authx-tab', tab === key && 'on')}
                onClick={() => switchTab(key)}
              >
                {label}
              </button>
            ))}
          </div>

          <form className="authx-form" onSubmit={submit} noValidate>
            {tab === 'login' ? (
              <>
                <Field label="邮箱" htmlFor="loginEmail">
                  <input
                    className="inp"
                    id="loginEmail"
                    type="email"
                    autoComplete="username"
                    value={loginForm.email}
                    onChange={(event) => setLoginForm({ ...loginForm, email: event.target.value })}
                    placeholder="you@company.com"
                  />
                </Field>
                <Field label="口令" htmlFor="loginPassword">
                  <div className="authx-password">
                    <input
                      className="inp"
                      id="loginPassword"
                      type={showPassword ? 'text' : 'password'}
                      autoComplete="current-password"
                      value={loginForm.password}
                      onChange={(event) => setLoginForm({ ...loginForm, password: event.target.value })}
                      placeholder="输入登录口令"
                    />
                    {passwordToggle}
                  </div>
                </Field>
              </>
            ) : null}

            {tab === 'register' ? (
              <>
                <Field label="组织名称" htmlFor="registerOrgName">
                  <input
                    className="inp"
                    id="registerOrgName"
                    value={registerForm.orgName}
                    onChange={(event) => setRegisterForm({ ...registerForm, orgName: event.target.value })}
                    placeholder="例如 星海零售"
                  />
                </Field>
                <Field label="组织标识" htmlFor="registerSlug" hint="小写字母开头，只含小写字母、数字与连字符，2–32 位。">
                  <input
                    className="inp"
                    id="registerSlug"
                    value={registerForm.slug}
                    onChange={(event) => setRegisterForm({ ...registerForm, slug: event.target.value })}
                    placeholder="例如 xinghai-retail"
                  />
                </Field>
                <Field label="管理员邮箱" htmlFor="registerEmail">
                  <input
                    className="inp"
                    id="registerEmail"
                    type="email"
                    value={registerForm.email}
                    onChange={(event) => setRegisterForm({ ...registerForm, email: event.target.value })}
                    placeholder="you@company.com"
                  />
                </Field>
                <Field label="管理员口令" htmlFor="registerPassword" hint="至少 10 位，需同时包含大写字母、小写字母与数字。">
                  <div className="authx-password">
                    <input
                      className="inp"
                      id="registerPassword"
                      type={showPassword ? 'text' : 'password'}
                      value={registerForm.password}
                      onChange={(event) => setRegisterForm({ ...registerForm, password: event.target.value })}
                      placeholder="设置登录口令"
                    />
                    {passwordToggle}
                  </div>
                </Field>
                <Field label="显示名" htmlFor="registerDisplayName">
                  <input
                    className="inp"
                    id="registerDisplayName"
                    value={registerForm.displayName}
                    onChange={(event) => setRegisterForm({ ...registerForm, displayName: event.target.value })}
                    placeholder="用于控制台展示，可留空"
                  />
                </Field>
              </>
            ) : null}

            {error ? (
              <p className="form-err" id={`${tab}Err`} role="alert">
                {error}
              </p>
            ) : null}

            <button className="btn primary authx-submit" type="submit" disabled={busy}>
              <span>{busy ? '处理中…' : tab === 'login' ? '登录控制台' : '创建租户并登录'}</span>
              <ArrowRight />
            </button>
          </form>

          <div className="authx-pane-foot">
            <span className="authx-status" data-state={health?.status === 'ok' ? 'ok' : 'pending'}>
              <i aria-hidden="true" />
              {health?.status === 'ok' ? '服务运行正常' : '正在连接服务'}
            </span>
            <span className="authx-secure">
              <ShieldCheck />
              Cookie 会话 · CSRF 校验
            </span>
          </div>
        </div>
      </section>
      <p className="authx-copy">© 2026 AgentScope · 企业级 Agent 平台</p>
    </main>
  );
}
