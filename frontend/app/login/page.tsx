"use client";

import React, { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Button, Badge } from "../components/AppShell";
import { PublicLayout } from "../components/PublicLayout";
import { useAuth } from "../context/AuthContext";
import { supabase } from "../lib/supabase";
import { homeForRole } from "../lib/roles";

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const {
    user,
    activeOrgId,
    memberships,
    isAuthenticated,
    sessionExpired,
    login,
    register,
    createOrganization,
    redeemInvite,
    logout,
    clearSessionExpiredNotice,
  } = useAuth();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [fullName, setFullName] = useState("");
  const [isRegistering, setIsRegistering] = useState(false);
  const [showSwitchAccount, setShowSwitchAccount] = useState(false);
  const [loading, setLoading] = useState(false);
  // Signed in with Supabase, but this email is in no organization yet: offer to join via invite or create one.
  const [needsOrg, setNeedsOrg] = useState(false);
  const [orgName, setOrgName] = useState("");
  const inviteFromUrl = searchParams.get("invite")?.trim().toUpperCase() || "";
  const [inviteCode, setInviteCode] = useState(inviteFromUrl);
  const redirectParam = searchParams.get("redirect");
  // After signing in, everyone picks an organization first (the picker then opens their home page).
  const pickerPath = redirectParam ? `/org-select?redirect=${encodeURIComponent(redirectParam)}` : "/org-select";
  const wasExpired = searchParams.get("session_expired") === "true" || sessionExpired;

  const [notice, setNotice] = useState<{
    type: "success" | "error" | "warning";
    message: string;
  } | null>(() =>
    wasExpired
      ? {
          type: "warning",
          message:
            "Your session has expired or is invalid. Please sign in again to continue working in your organization workspace.",
        }
      : null
  );

  useEffect(() => {
    if (sessionExpired) {
      const timer = setTimeout(() => {
        setNotice({
          type: "warning",
          message:
            "Your session has expired or is invalid. Please sign in again to continue working in your organization workspace.",
        });
      }, 0);
      return () => clearTimeout(timer);
    }
  }, [sessionExpired]);

  const passwordChecks = {
    minLength: password.length >= 8,
    maxLength: password.length > 0 && password.length <= 16,
    hasSpecial: /[^A-Za-z0-9]/.test(password),
    hasNumber: /[0-9]/.test(password),
    hasUpper: /[A-Z]/.test(password),
    hasLower: /[a-z]/.test(password),
  };
  const passwordValid =
    passwordChecks.minLength &&
    passwordChecks.maxLength &&
    passwordChecks.hasSpecial &&
    passwordChecks.hasNumber &&
    passwordChecks.hasUpper &&
    passwordChecks.hasLower;
  const metRuleCount = [
    passwordChecks.minLength && passwordChecks.maxLength,
    passwordChecks.hasSpecial,
    passwordChecks.hasNumber,
    passwordChecks.hasUpper,
    passwordChecks.hasLower,
  ].filter(Boolean).length;

  const passwordsMatch = confirmPassword.length > 0 && password === confirmPassword;

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);

    const loginEmail = email.trim().toLowerCase();
    if (!loginEmail || !password) {
      setNotice({ type: "error", message: "Email and password are required." });
      return;
    }

    if (isRegistering && !passwordValid) {
      if (password.length < 8) {
        setNotice({ type: "error", message: "Password is too short. It must be at least 8 characters long." });
      } else if (password.length > 16) {
        setNotice({ type: "error", message: "Password is too long. It must be no more than 16 characters long." });
      } else {
        setNotice({ type: "error", message: "Please meet all password requirements before creating your account." });
      }
      return;
    }

    if (isRegistering && password !== confirmPassword) {
      setNotice({ type: "error", message: "Passwords do not match." });
      return;
    }

    setLoading(true);

    const result = isRegistering
      ? await register(fullName, loginEmail, password)
      : await login(loginEmail, password);
    setLoading(false);

    if (result.needsWorkspace) {
      setNeedsOrg(true);
      return;
    }

    if (!result.success) {
      setNotice({
        type: "error",
        message: result.error || "Authentication failed. Please verify your credentials.",
      });
      return;
    }

    if (isRegistering && "confirmationRequired" in result && result.confirmationRequired) {
      setPassword("");
      setConfirmPassword("");
      setShowConfirmPassword(false);
      setNotice({ type: "success", message: "Account created. Check your email to confirm it, then sign in to set up your organization." });
      return;
    }
    clearSessionExpiredNotice();
    setPassword("");
    setConfirmPassword("");
    setNotice({
      type: "success",
      message: "Authentication successful! Redirecting to workspace...",
    });

    setTimeout(() => {
      router.push(pickerPath);
    }, 600);
  }

  function handleLogout() {
    logout();
    setNotice({ type: "success", message: "Signed out successfully." });
  }

  const activeOrgName =
    memberships.find((m) => m.organization_id === (activeOrgId || user?.organization_id))?.organization_name ||
    activeOrgId ||
    user?.organization_id;

  async function handleCreateOrganization(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setNotice(null);
    const result = await createOrganization(orgName.trim());
    setLoading(false);
    if (!result.success) {
      setNotice({ type: "error", message: result.error || "Could not create the organization." });
      return;
    }
    router.push(pickerPath);
  }

  async function handleRedeemInvite(e: React.FormEvent) {
    e.preventDefault();
    if (!inviteCode.trim()) return;
    setLoading(true);
    setNotice(null);
    const result = await redeemInvite(inviteCode);
    setLoading(false);
    if (!result.success) {
      setNotice({ type: "error", message: result.error || "This invite code is invalid, expired, or has been revoked." });
      return;
    }
    setNeedsOrg(false);
    router.push(homeForRole(result.role));
  }

  const roleColor = (role?: string) => {
    switch (role) {
      case "SYSTEM_ADMIN":
      case "ORG_ADMIN":
        return "violet";
      case "APPROVER":
      case "REVIEWER":
        return "green";
      default:
        return "green";
    }
  };

  if (needsOrg && !isAuthenticated) {
    return (
      <div style={{ maxWidth: "520px", width: "100%", margin: "0 auto" }}>
        {notice && (
          <p role="alert" style={{ padding: "10px 12px", background: "var(--red-bg, #fef2f2)", border: "1px solid var(--red, #dc2626)", color: "var(--red, #dc2626)", borderRadius: "6px", fontSize: "12px", marginBottom: "16px" }}>
            {notice.message}
          </p>
        )}
        <div className="library-card" style={{ marginTop: 0, padding: "28px", boxShadow: "var(--shadow-md)", borderRadius: "12px" }}>
          <span className="eyebrow">ONE LAST STEP</span>
          <h2 style={{ margin: "6px 0 8px", font: "22px 'Newsreader', serif" }}>Choose how to get started</h2>
          <p style={{ margin: "0 0 16px", fontSize: "12px", color: "var(--muted)", lineHeight: 1.5 }}>
            Use an invite code to join an existing organization with the role your administrator selected, or create a new organization and become its administrator.
          </p>
          {inviteFromUrl && (
            <p style={{ margin: "0 0 14px", padding: "10px 12px", background: "var(--green-bg, #f0fdf4)", color: "var(--green, #15803d)", borderRadius: "5px", fontSize: "12px" }}>
              You have an invite code ready to redeem after signing in or creating an account.
            </p>
          )}
          <form onSubmit={handleRedeemInvite} style={{ display: "flex", flexDirection: "column", gap: "14px", marginBottom: "20px", padding: "14px", border: "1px solid var(--line2, #e0ddd5)", borderRadius: "6px" }}>
            <span className="eyebrow">JOIN AN EXISTING ORGANIZATION</span>
            <label style={{ fontSize: "11px", fontWeight: 500 }}>
              Invite code
              <input
                required
                value={inviteCode}
                onChange={(e) => setInviteCode(e.target.value.toUpperCase())}
                placeholder="KGZ-4B9E-12F7"
                autoComplete="off"
                style={{ display: "block", width: "100%", height: "36px", marginTop: "6px", border: "1px solid var(--line2, #e0ddd5)", borderRadius: "5px", padding: "0 12px", fontSize: "12px", fontFamily: "'JetBrains Mono', monospace" }}
              />
            </label>
            <Button variant="primary" type="submit" disabled={loading || !inviteCode.trim()}>
              {loading ? "Joining…" : "Join Organization →"}
            </Button>
          </form>
          <div style={{ borderTop: "1px solid var(--line2, #e0ddd5)", paddingTop: "16px" }}>
            <span className="eyebrow">OR CREATE A NEW ORGANIZATION</span>
            <form onSubmit={handleCreateOrganization} style={{ display: "flex", flexDirection: "column", gap: "14px", marginTop: "10px" }}>
              <label style={{ fontSize: "11px", fontWeight: 500 }}>
                Organization name
                <input
                  required minLength={2} maxLength={120} value={orgName} onChange={(e) => setOrgName(e.target.value)}
                  placeholder="e.g. Gamma Ltd" autoFocus={!inviteFromUrl}
                  style={{ display: "block", width: "100%", height: "36px", marginTop: "6px", border: "1px solid var(--line2, #e0ddd5)", borderRadius: "5px", padding: "0 12px", fontSize: "12px" }}
                />
              </label>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <Button variant="secondary" onClick={() => { logout(); setNeedsOrg(false); }}>Sign out</Button>
                <Button variant="primary" type="submit" disabled={loading}>{loading ? "Creating…" : "Create organization"}</Button>
              </div>
            </form>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div style={{ maxWidth: "480px", width: "100%", margin: "0 auto" }}>
      {notice && (
        <div
          style={{
            padding: "12px 16px",
            background:
              notice.type === "success"
                ? "var(--green-bg, #f0fdf4)"
                : notice.type === "warning"
                ? "var(--amber-bg, #fffbeb)"
                : "var(--red-bg, #fef2f2)",
            border: `1px solid ${
              notice.type === "success"
                ? "var(--green, #15803d)"
                : notice.type === "warning"
                ? "var(--amber, #b45309)"
                : "var(--red, #dc2626)"
            }`,
            color:
              notice.type === "success"
                ? "var(--green, #15803d)"
                : notice.type === "warning"
                ? "var(--amber, #b45309)"
                : "var(--red, #dc2626)",
            borderRadius: "6px",
            marginBottom: "20px",
            fontSize: "12px",
            lineHeight: 1.5,
          }}
        >
          <b>
            {notice.type === "success"
              ? "Session Updated:"
              : notice.type === "warning"
              ? "Session Notification:"
              : "Authentication Failed:"}
          </b>{" "}
          {notice.message}
        </div>
      )}

      {isAuthenticated && user ? (
        <div
          className="library-card"
          style={{ marginTop: 0, padding: "24px", marginBottom: "24px" }}
        >
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "flex-start",
              flexWrap: "wrap",
              gap: "12px",
            }}
          >
            <div>
              <span className="eyebrow">ACTIVE CREDENTIALS</span>
              <h2 style={{ margin: "6px 0 2px", font: "22px 'Newsreader', serif" }}>
                {user.name}
              </h2>
              <p style={{ margin: 0, color: "var(--muted)", fontSize: "12px" }}>
                <code>{user.email}</code>
              </p>
            </div>
            <Badge tone={roleColor(user.role)}>{user.role}</Badge>
          </div>

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
              gap: "12px",
              margin: "20px 0",
              padding: "14px 16px",
              background: "var(--surface-secondary, #F1F5F9)",
              border: "1px solid var(--line, #E2E8F0)",
              borderRadius: "8px",
              fontSize: "12px",
              color: "var(--ink)",
            }}
          >
            <div>
              <span style={{ color: "var(--muted)", display: "block", fontSize: "11px", marginBottom: "2px" }}>Active Organization</span>
              <b>{activeOrgName}</b>
            </div>
            <div>
              <span style={{ color: "var(--muted)", display: "block", fontSize: "11px", marginBottom: "2px" }}>Membership Role</span>
              <b>{user.role}</b>
            </div>
            <div>
              <span style={{ color: "var(--muted)", display: "block", fontSize: "11px", marginBottom: "2px" }}>Auth Mechanism</span>
              <b>Authenticated session</b>
            </div>
          </div>

          <div
            style={{
              display: "flex",
              gap: "10px",
              justifyContent: "space-between",
              alignItems: "center",
              flexWrap: "wrap",
            }}
          >
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
              <Button variant="secondary" onClick={handleLogout}>
                Sign Out of Workspace
              </Button>
              <Button variant="ghost" onClick={() => setShowSwitchAccount((prev) => !prev)}>
                {showSwitchAccount ? "Hide Sign-In Form" : "Switch Account"}
              </Button>
            </div>
            <Link
              href={pickerPath}
              className="btn primary"
              style={{ textDecoration: "none", fontSize: "12px" }}
            >
              Choose organization →
            </Link>
          </div>
        </div>
      ) : null}

      {(!isAuthenticated || !user || showSwitchAccount) && (
      <div className="library-card" style={{ marginTop: 0, padding: "32px", boxShadow: "var(--shadow-md)", borderRadius: "12px" }}>
        {inviteFromUrl && (
          <p style={{ margin: "0 0 16px", padding: "10px 12px", background: "var(--green-bg, #f0fdf4)", color: "var(--green, #15803d)", borderRadius: "5px", fontSize: "12px" }}>
            You have an invite code ready to redeem after signing in or creating an account.
          </p>
        )}
        <h1 style={{ margin: "0 0 8px", font: "600 28px/1.2 'Newsreader', Georgia, serif", color: "var(--ink)" }}>
          {isRegistering ? "Create your Kagaz account." : "Welcome back to Kagaz."}
        </h1>
        <p style={{ margin: "0 0 22px", fontSize: "13.5px", lineHeight: 1.55, color: "var(--secondary)" }}>
          {isRegistering
            ? "Create an account to join or set up your organization's document intelligence workspace."
            : "Sign in to access your organization's document intelligence workspace."}
        </p>

        {!supabase && (
          <p role="alert" style={{ margin: "0 0 16px", padding: "10px 12px", background: "var(--red-bg, #fef2f2)", color: "var(--red, #dc2626)", borderRadius: "5px", fontSize: "12px" }}>
            Sign-in is currently unavailable. Please contact your workspace administrator or try again later.
          </p>
        )}

        <form onSubmit={handleLogin} style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
          {isRegistering && <div>
            <label htmlFor="name-input" style={{ display: "block", fontSize: "11px", fontWeight: 500, marginBottom: "6px" }}>Full Name</label>
            <input id="name-input" type="text" required value={fullName} onChange={(e) => setFullName(e.target.value)} autoComplete="name" style={{ width: "100%", height: "36px", border: "1px solid var(--line2, #e0ddd5)", borderRadius: "5px", padding: "0 12px", background: "white", fontSize: "12px" }} />
          </div>}
          <div>
            <label
              htmlFor="email-input"
              style={{ display: "block", fontSize: "11px", fontWeight: 500, marginBottom: "6px" }}
            >
              Work Email Address
            </label>
            <input
              id="email-input"
              type="email"
              required
              autoComplete="email"
              placeholder="user@organization.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              style={{
                width: "100%",
                height: "36px",
                border: "1px solid var(--line2, #e0ddd5)",
                borderRadius: "5px",
                padding: "0 12px",
                background: "white",
                fontSize: "12px",
              }}
            />
          </div>

          <div>
            <label
              htmlFor="password-input"
              style={{ display: "block", fontSize: "11px", fontWeight: 500, marginBottom: "6px" }}
            >
              Password
            </label>
            <div style={{ position: "relative" }}>
              <input
                id="password-input"
                type={showPassword ? "text" : "password"}
                required
                minLength={isRegistering ? 8 : undefined}
                autoComplete={isRegistering ? "new-password" : "current-password"}
                placeholder="••••••••••••"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                style={{
                  width: "100%",
                  height: "36px",
                  border: "1px solid var(--line2, #e0ddd5)",
                  borderRadius: "5px",
                  padding: "0 60px 0 12px",
                  background: "white",
                  fontSize: "12px",
                }}
              />
              <button
                type="button"
                onClick={() => setShowPassword((prev) => !prev)}
                aria-label={showPassword ? "Hide password" : "Show password"}
                style={{
                  position: "absolute",
                  right: "8px",
                  top: "50%",
                  transform: "translateY(-50%)",
                  background: "transparent",
                  border: "none",
                  color: "var(--muted)",
                  fontSize: "11px",
                  fontWeight: 600,
                  cursor: "pointer",
                  padding: "4px 6px",
                }}
              >
                {showPassword ? "Hide" : "Show"}
              </button>
            </div>

            {isRegistering && (
              <div
                style={{
                  marginTop: "10px",
                  padding: "12px 14px",
                  background: "var(--surface-secondary, #f8f7f4)",
                  border: "1px solid var(--line, #e0ddd5)",
                  borderRadius: "6px",
                  fontSize: "11px",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px" }}>
                  <span style={{ fontWeight: 600, color: "var(--ink)" }}>Password requirements</span>
                  <span
                    style={{
                      fontWeight: 600,
                      fontSize: "10px",
                      color:
                        password.length === 0
                          ? "var(--muted)"
                          : passwordValid
                          ? "var(--success, #059669)"
                          : metRuleCount >= 3
                          ? "var(--warning, #d97706)"
                          : "var(--error, #dc2626)",
                    }}
                  >
                    {password.length === 0
                      ? "Not set"
                      : passwordValid
                      ? "Strong"
                      : metRuleCount >= 3
                      ? "Fair"
                      : "Weak"}
                  </span>
                </div>
                <div
                  style={{
                    height: "4px",
                    background: "var(--line, #e2e8f0)",
                    borderRadius: "999px",
                    overflow: "hidden",
                    marginBottom: "10px",
                  }}
                >
                  <div
                    style={{
                      height: "100%",
                      width: `${password.length === 0 ? 0 : (metRuleCount / 5) * 100}%`,
                      background: passwordValid
                        ? "var(--success, #059669)"
                        : metRuleCount >= 3
                        ? "var(--warning, #d97706)"
                        : "var(--error, #dc2626)",
                      transition: "width 0.2s ease, background 0.2s ease",
                    }}
                  />
                </div>
                <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: "6px 12px" }}>
                  {[
                    { ok: passwordChecks.minLength, label: "At least 8 characters" },
                    { ok: passwordChecks.maxLength, label: "No more than 16 characters" },
                    { ok: passwordChecks.hasSpecial, label: "At least one special character" },
                    { ok: passwordChecks.hasNumber, label: "At least one number" },
                    { ok: passwordChecks.hasUpper, label: "At least one uppercase letter" },
                    { ok: passwordChecks.hasLower, label: "At least one lowercase letter" },
                  ].map((rule) => (
                    <li
                      key={rule.label}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: "6px",
                        color: rule.ok ? "var(--success, #059669)" : password.length > 0 && rule.label.includes("16") && password.length > 16 ? "var(--error, #dc2626)" : "var(--muted)",
                        fontWeight: rule.ok ? 500 : 400,
                      }}
                    >
                      <span aria-hidden="true" style={{ fontSize: "11px", width: "12px", textAlign: "center" }}>
                        {rule.ok ? "✓" : "○"}
                      </span>
                      <span>{rule.label}</span>
                    </li>
                  ))}
                </ul>
                {password.length > 0 && password.length < 8 && (
                  <p style={{ margin: "8px 0 0", color: "var(--warning, #d97706)", fontWeight: 500 }}>
                    Password is too short ({password.length}/8 minimum characters).
                  </p>
                )}
                {password.length > 16 && (
                  <p style={{ margin: "8px 0 0", color: "var(--error, #dc2626)", fontWeight: 500 }}>
                    Password is too long ({password.length}/16 maximum characters).
                  </p>
                )}
              </div>
            )}
          </div>

          {isRegistering && (
            <div>
              <label
                htmlFor="confirm-password-input"
                style={{ display: "block", fontSize: "11px", fontWeight: 500, marginBottom: "6px" }}
              >
                Confirm Password
              </label>
              <div style={{ position: "relative" }}>
                <input
                  id="confirm-password-input"
                  type={showConfirmPassword ? "text" : "password"}
                  required
                  autoComplete="new-password"
                  placeholder="••••••••••••"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  style={{
                    width: "100%",
                    height: "36px",
                    border: `1px solid ${
                      confirmPassword.length === 0
                        ? "var(--line2, #e0ddd5)"
                        : passwordsMatch
                        ? "var(--success, #059669)"
                        : "var(--error, #dc2626)"
                    }`,
                    borderRadius: "5px",
                    padding: "0 60px 0 12px",
                    background: "white",
                    fontSize: "12px",
                  }}
                />
                <button
                  type="button"
                  onClick={() => setShowConfirmPassword((prev) => !prev)}
                  aria-label={showConfirmPassword ? "Hide confirm password" : "Show confirm password"}
                  style={{
                    position: "absolute",
                    right: "8px",
                    top: "50%",
                    transform: "translateY(-50%)",
                    background: "transparent",
                    border: "none",
                    color: "var(--muted)",
                    fontSize: "11px",
                    fontWeight: 600,
                    cursor: "pointer",
                    padding: "4px 6px",
                  }}
                >
                  {showConfirmPassword ? "Hide" : "Show"}
                </button>
              </div>
              {confirmPassword.length > 0 && (
                <p
                  role="status"
                  style={{
                    margin: "6px 0 0",
                    fontSize: "11px",
                    fontWeight: 500,
                    color: passwordsMatch ? "var(--success, #059669)" : "var(--error, #dc2626)",
                  }}
                >
                  {passwordsMatch ? "Passwords match." : "Passwords do not match."}
                </p>
              )}
            </div>
          )}

          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              marginTop: "8px",
              flexWrap: "wrap",
              gap: "12px",
            }}
          >
            <span style={{ fontSize: "11px", color: "var(--muted)" }}>
              {isRegistering ? "Have an invite code or creating a new workspace? You'll choose next." : "Kagaz checks which organizations your email belongs to."}
            </span>
            <Button type="submit" variant="primary" icon="check" disabled={loading}>
              {loading ? (isRegistering ? "Creating account..." : "Signing in...") : (isRegistering ? "Create Account →" : "Sign In →")}
            </Button>
          </div>
        </form>
        <button type="button" className="btn secondary" style={{ marginTop: "14px" }} onClick={() => { setIsRegistering((value) => !value); setConfirmPassword(""); setShowConfirmPassword(false); setNotice(null); }}>
          {isRegistering ? "Already registered? Sign in" : "New to Kagaz? Create an account"}
        </button>
      </div>
      )}
    </div>
  );
}

export default function LoginPage() {
  return (
    <PublicLayout>
      <section className="pub-auth-section">
        <div className="lp-container">
          <Suspense fallback={<div style={{ padding: "48px 0", textAlign: "center", fontSize: "13px", color: "var(--muted)" }}>Loading sign-in form...</div>}>
            <LoginForm />
          </Suspense>
        </div>
      </section>
    </PublicLayout>
  );
}
