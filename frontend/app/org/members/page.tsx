"use client";

import React, { useEffect, useState, useCallback } from "react";
import { AppShell, Button, Badge, Icon } from "../../components/AppShell";
import { ProtectedRoute } from "../../components/ProtectedRoute";
import { useAuth } from "../../context/AuthContext";
import { apiError } from "../../lib/api";


interface AdminUser {
  user_id: string;
  email: string;
  full_name?: string | null;
  user_active: boolean;
  organization_id: string;
  role: string;
  membership_active: boolean;
}

interface AdminOrgSummary {
  organization_id: string;
  name: string;
  slug: string;
  is_active: boolean;
  active_member_count: number;
}

interface OrganizationInvite {
  id: string;
  organization_id: string;
  code: string;
  role: string;
  expires_at: string | null;
  max_uses: number | null;
  uses_count: number;
  is_revoked: boolean;
  created_at: string;
  expired?: boolean;
}

function AdminUsersContent() {
  const { user, activeOrgId, fetchWithAuth, isAuthenticated } = useAuth();
  const currentOrg = activeOrgId || user?.organization_id || "ACME GLOBAL ENTERPRISE";

  const [users, setUsers] = useState<AdminUser[]>([]);
  const [orgSummary, setOrgSummary] = useState<AdminOrgSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successNotice, setSuccessNotice] = useState<string | null>(null);

  // Invite Info Modal
  const [showInviteModal, setShowInviteModal] = useState(false);
  const [showCodeModal, setShowCodeModal] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { setShowInviteModal(false); setShowCodeModal(false); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState("SUBMITTER");
  const [inviteError, setInviteError] = useState<string | null>(null);
  const [inviting, setInviting] = useState(false);
  const [updatingUserId, setUpdatingUserId] = useState<string | null>(null);
  const [inviteCodes, setInviteCodes] = useState<OrganizationInvite[]>([]);
  const [inviteCodesLoading, setInviteCodesLoading] = useState(true);
  const [inviteCodesError, setInviteCodesError] = useState<string | null>(null);
  const [inviteCodeRole, setInviteCodeRole] = useState("SUBMITTER");
  const [expiresInHours, setExpiresInHours] = useState("168");
  const [maxUses, setMaxUses] = useState("1");
  const [generatingCode, setGeneratingCode] = useState(false);
  const [codeModalError, setCodeModalError] = useState<string | null>(null);
  const [copiedValue, setCopiedValue] = useState<string | null>(null);

  const loadInviteCodes = useCallback(async () => {
    if (!isAuthenticated) return;
    setInviteCodesLoading(true);
    setInviteCodesError(null);
    try {
      const res = await fetchWithAuth("/api/admin/invites");
      const data = await res.json().catch(() => null);
      if (!res.ok) throw new Error(apiError(data, `HTTP ${res.status}`));
      setInviteCodes(Array.isArray(data?.invites) ? data.invites.map((invite: OrganizationInvite) => ({
        ...invite,
        expired: Boolean(invite.expires_at && new Date(invite.expires_at).getTime() <= Date.now()),
      })) : []);
    } catch (err) {
      setInviteCodesError(err instanceof Error ? err.message : "Could not load invite codes.");
      setInviteCodes([]);
    } finally {
      setInviteCodesLoading(false);
    }
  }, [fetchWithAuth, isAuthenticated]);

  const loadAdminData = useCallback(async () => {
    if (!isAuthenticated) return;
    setLoading(true);
    setError(null);
    try {
      const [usersRes, orgRes] = await Promise.allSettled([
        fetchWithAuth(`/api/admin/users`),
        fetchWithAuth(`/api/admin/organization`),
      ]);

      if (orgRes.status === "fulfilled" && orgRes.value.ok) {
        const orgData = await orgRes.value.json().catch(() => null);
        if (orgData) setOrgSummary(orgData);
      }

      if (usersRes.status === "fulfilled" && usersRes.value.ok) {
        const data = await usersRes.value.json().catch(() => null);
        if (data && Array.isArray(data.users)) {
          setUsers(data.users);
          return;
        }
      } else if (usersRes.status === "fulfilled") {
        const errData = await usersRes.value.json().catch(() => null);
        const msg = apiError(errData, `HTTP ${usersRes.value.status}`);
        setError(`User directory unavailable: ${msg}`);
      } else {
        setError("Network error communicating with user administration service.");
      }

      setUsers([]);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load organization members.");
      setUsers([]);
    } finally {
      setLoading(false);
    }
  }, [fetchWithAuth, isAuthenticated]);

  useEffect(() => {
    const timer = setTimeout(() => {
      loadAdminData();
      loadInviteCodes();
    }, 0);
    return () => clearTimeout(timer);
  }, [loadAdminData, loadInviteCodes]);

  async function handleAddMember(e: React.FormEvent) {
    e.preventDefault();
    setInviting(true);
    setInviteError(null);
    try {
      const res = await fetchWithAuth("/api/admin/users", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: inviteEmail.trim(), role: inviteRole }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setInviteError(apiError(data, `Could not add member (HTTP ${res.status}).`));
        return;
      }
      setShowInviteModal(false);
      setInviteEmail("");
      setSuccessNotice(`${data.email} added as ${inviteRole}. Ask them to sign up with this email.`);
      loadAdminData();
    } catch {
      setInviteError("Could not reach the server. Try again.");
    } finally {
      setInviting(false);
    }
  }

  async function handleRoleChange(targetUserId: string, newRole: string) {
    setUpdatingUserId(targetUserId);
    setError(null);
    setSuccessNotice(null);

    try {
      const res = await fetchWithAuth(`/api/admin/users/${targetUserId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          organization_id: currentOrg,
          role: newRole,
        }),
      });

      if (!res.ok) {
        const data = await res.json().catch(() => null);
        throw new Error(apiError(data, `HTTP ${res.status}`));
      }

      setUsers((prev) =>
        prev.map((u) => (u.user_id === targetUserId ? { ...u, role: newRole } : u))
      );
      setSuccessNotice(`Member role updated to ${newRole}.`);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update member role on server.");
    } finally {
      setUpdatingUserId(null);
    }
  }

  async function handleToggleActive(targetUserId: string, currentActive: boolean) {
    setUpdatingUserId(targetUserId);
    setError(null);
    setSuccessNotice(null);

    const nextActive = !currentActive;

    try {
      const res = await fetchWithAuth(`/api/admin/users/${targetUserId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          organization_id: currentOrg,
          is_active: nextActive,
        }),
      });

      if (!res.ok) {
        const data = await res.json().catch(() => null);
        throw new Error(apiError(data, `HTTP ${res.status}`));
      }

      setUsers((prev) =>
        prev.map((u) =>
          u.user_id === targetUserId ? { ...u, membership_active: nextActive } : u
        )
      );
      setSuccessNotice(`Member account status changed to ${nextActive ? "Active" : "Inactive"}.`);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update member status.");
    } finally {
      setUpdatingUserId(null);
    }
  }

  async function handleGenerateCode(e: React.FormEvent) {
    e.preventDefault();
    setGeneratingCode(true);
    setCodeModalError(null);
    try {
      const res = await fetchWithAuth("/api/admin/invites", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          role: inviteCodeRole,
          expires_in_hours: Number(expiresInHours),
          max_uses: maxUses === "unlimited" ? null : Number(maxUses),
        }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setCodeModalError(apiError(data, `Could not generate invite code (HTTP ${res.status}).`));
        return;
      }
      setShowCodeModal(false);
      setInviteCodes((codes) => [data, ...codes]);
      setSuccessNotice(`Invite code ${data.code} generated for ${data.role}.`);
    } catch {
      setCodeModalError("Could not reach the server. Try again.");
    } finally {
      setGeneratingCode(false);
    }
  }

  async function handleCopy(value: string, key: string) {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedValue(key);
      window.setTimeout(() => setCopiedValue((current) => current === key ? null : current), 1600);
    } catch {
      setError("Your browser could not copy the invite. Select and copy it manually.");
    }
  }

  async function handleRevokeCode(invite: OrganizationInvite) {
    setInviteCodesError(null);
    try {
      const res = await fetchWithAuth(`/api/admin/invites/${invite.id}`, { method: "DELETE" });
      const data = await res.json().catch(() => null);
      if (!res.ok) throw new Error(apiError(data, `HTTP ${res.status}`));
      setInviteCodes((codes) => codes.map((code) => code.id === invite.id ? data : code));
      setSuccessNotice(`Invite code ${invite.code} revoked.`);
    } catch (err) {
      setInviteCodesError(err instanceof Error ? err.message : "Could not revoke this invite code.");
    }
  }

  const roleCounts = {
    reviewers: users.filter((u) => u.role === "REVIEWER").length,
    submitters: users.filter((u) => u.role === "SUBMITTER").length,
    approvers: users.filter((u) => u.role === "APPROVER").length,
    admins: users.filter((u) => u.role === "ORG_ADMIN" || u.role === "SYSTEM_ADMIN").length,
  };

  return (
    <AppShell>
      <header className="page-head">
        <div className="crumb">
          <Icon name="contact" size={14} /> Workspace <span>/</span> User Management
          <div className="sync">
            <span className="brand-dot" /> {loading ? "Syncing Directory..." : "RBAC Authority"}
          </div>
        </div>
        <div className="head-main">
          <div>
            <h1>Organization User Management</h1>
            <p className="subline">
              {(orgSummary?.name || currentOrg).toUpperCase()} · ROLE-BASED ACCESS CONTROL · {users.length} TEAM MEMBERS
            </p>
          </div>
          <div style={{ display: "flex", gap: "10px" }}>
            <Button variant="secondary" icon="refresh" onClick={() => { loadAdminData(); loadInviteCodes(); }}>
              Sync Directory
            </Button>
            <Button variant="primary" icon="contact" onClick={() => setShowInviteModal(true)}>
              Invite User +
            </Button>
            <Button variant="secondary" onClick={() => { setCodeModalError(null); setShowCodeModal(true); }}>
              Generate Invite Code
            </Button>
          </div>
        </div>
      </header>

      <div className="intake-body">
        {error && (
          <div
            style={{
              padding: "12px 16px",
              background: "var(--red-bg)",
              border: "1px solid var(--red)",
              color: "var(--red)",
              borderRadius: "6px",
              marginBottom: "20px",
              fontSize: "12px",
            }}
          >
            <b>Administration Notice:</b> {error}
          </div>
        )}

        {successNotice && (
          <div
            style={{
              padding: "12px 16px",
              background: "var(--green-bg)",
              border: "1px solid var(--green)",
              color: "var(--green)",
              borderRadius: "6px",
              marginBottom: "20px",
              fontSize: "12px",
            }}
          >
            <b>Success:</b> {successNotice}
          </div>
        )}

        {/* Metric Summary Blocks matching Figma Board 13 */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
            gap: "14px",
            marginBottom: "24px",
          }}
        >
          <div
            style={{
              background: "white",
              border: "1px solid var(--line)",
              borderRadius: "8px",
              padding: "16px 20px",
            }}
          >
            <span className="eyebrow" style={{ display: "block", marginBottom: "6px" }}>
              ACTIVE REVIEWERS
            </span>
            <strong style={{ fontSize: "22px", fontFamily: "'JetBrains Mono', monospace", color: "var(--green)" }}>
              {roleCounts.reviewers}
            </strong>
          </div>

          <div
            style={{
              background: "white",
              border: "1px solid var(--line)",
              borderRadius: "8px",
              padding: "16px 20px",
            }}
          >
            <span className="eyebrow" style={{ display: "block", marginBottom: "6px" }}>
              SUBMITTERS
            </span>
            <strong style={{ fontSize: "22px", fontFamily: "'JetBrains Mono', monospace", color: "var(--violet)" }}>
              {roleCounts.submitters}
            </strong>
          </div>

          <div
            style={{
              background: "white",
              border: "1px solid var(--line)",
              borderRadius: "8px",
              padding: "16px 20px",
            }}
          >
            <span className="eyebrow" style={{ display: "block", marginBottom: "6px" }}>
              APPROVERS
            </span>
            <strong style={{ fontSize: "22px", fontFamily: "'JetBrains Mono', monospace", color: "var(--amber)" }}>
              {roleCounts.approvers}
            </strong>
          </div>

          <div
            style={{
              background: "white",
              border: "1px solid var(--line)",
              borderRadius: "8px",
              padding: "16px 20px",
            }}
          >
            <span className="eyebrow" style={{ display: "block", marginBottom: "6px" }}>
              ORGANIZATION ADMINS
            </span>
            <strong style={{ fontSize: "22px", fontFamily: "'JetBrains Mono', monospace", color: "var(--ink)" }}>
              {roleCounts.admins}
            </strong>
          </div>
        </div>

        {/* User Directory Table */}
        <section className="library-card" style={{ marginTop: 0 }}>
          <div className="library-toolbar">
            <div>
              <span className="eyebrow">ACCREDITED ACCOUNTS</span>
              <h2>Team Directory</h2>
            </div>
            <span style={{ fontSize: "11px", color: "var(--muted)" }}>
              Changes take effect immediately across all Kagaz APIs and access gates.
            </span>
          </div>

          <div className="library-table">
            <div className="lib-row lib-head" style={{ gridTemplateColumns: "minmax(0, 2fr) minmax(0, 1.2fr) minmax(0, 1fr) minmax(0, 1fr)" }}>
              <span>USER NAME</span>
              <span>ROLE</span>
              <span>STATUS</span>
              <span style={{ textAlign: "right" }}>ACTIONS</span>
            </div>

            {loading ? (
              <div style={{ padding: "40px", textAlign: "center", color: "var(--muted)", fontSize: "12px" }}>
                Loading organization member directory from backend...
              </div>
            ) : users.length === 0 ? (
              <div style={{ padding: "48px 24px", textAlign: "center" }}>
                <Icon name="contact" size={32} />
                <h3 style={{ margin: "12px 0 4px", font: "18px 'Newsreader', serif" }}>
                  {error ? "User Directory Unavailable" : "No users found"}
                </h3>
                <p style={{ margin: "0 auto 16px", maxWidth: "420px", fontSize: "12px", color: "var(--muted)" }}>
                  {error || `There are no accredited accounts in organization ${currentOrg}.`}
                </p>
                <Button variant="secondary" icon="refresh" onClick={loadAdminData}>
                  Retry Directory Sync
                </Button>
              </div>
            ) : (
              users.map((u) => {
                const displayName = u.full_name || u.email.split("@")[0];
                const initials = displayName.slice(0, 2).toUpperCase();

                return (
                  <div
                    key={u.user_id}
                    className="lib-row"
                    style={{ gridTemplateColumns: "minmax(0, 2fr) minmax(0, 1.2fr) minmax(0, 1fr) minmax(0, 1fr)", cursor: "default" }}
                  >
                    <span className="doc-name">
                      <span
                        style={{
                          width: "32px",
                          height: "32px",
                          borderRadius: "50%",
                          background: "var(--surface-secondary, #f1f5f9)",
                          display: "grid",
                          placeItems: "center",
                          fontWeight: 500,
                          fontSize: "11px",
                        }}
                      >
                        {initials}
                      </span>
                      <div>
                        <b>{displayName}</b>
                        <small style={{ display: "block", color: "var(--muted)", fontSize: "10px" }}>
                          {u.email}
                        </small>
                      </div>
                    </span>

                    <div>
                      <select
                        value={u.role}
                        disabled={updatingUserId === u.user_id}
                        onChange={(e) => handleRoleChange(u.user_id, e.target.value)}
                        style={{
                          background: "var(--surface)",
                          border: "1px solid var(--line)",
                          borderRadius: "4px",
                          padding: "3px 6px",
                          fontSize: "11px",
                          cursor: "pointer",
                        }}
                      >
                        <option value="REVIEWER">REVIEWER</option>
                        <option value="SUBMITTER">SUBMITTER</option>
                        <option value="APPROVER">APPROVER</option>
                        <option value="ORG_ADMIN">ORG_ADMIN</option>
                        {user?.role === "SYSTEM_ADMIN" && (
                          <option value="SYSTEM_ADMIN">SYSTEM_ADMIN</option>
                        )}
                      </select>
                    </div>

                    <div>
                      <Badge tone={u.membership_active ? "green" : "red"}>
                        {u.membership_active ? "Active" : "Inactive"}
                      </Badge>
                    </div>

                    <div style={{ textAlign: "right" }}>
                      <button
                        type="button"
                        disabled={updatingUserId === u.user_id}
                        onClick={() => handleToggleActive(u.user_id, u.membership_active)}
                        style={{
                          background: "transparent",
                          border: "1px solid var(--line)",
                          borderRadius: "4px",
                          padding: "3px 8px",
                          fontSize: "10px",
                          cursor: "pointer",
                          color: u.membership_active ? "var(--red)" : "var(--green)",
                        }}
                      >
                        {u.membership_active ? "Deactivate" : "Activate"}
                      </button>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </section>

        <section className="library-card" style={{ marginTop: "24px" }}>
          <div className="library-toolbar">
            <div>
              <span className="eyebrow">ROLE-SCOPED ACCESS</span>
              <h2>Invite Codes</h2>
            </div>
            <Button variant="primary" onClick={() => { setCodeModalError(null); setShowCodeModal(true); }}>Generate Invite Code</Button>
          </div>
          {inviteCodesError && (
            <p role="alert" style={{ margin: "0 20px 16px", color: "var(--red)", fontSize: "12px" }}>
              Invite codes unavailable: {inviteCodesError}
            </p>
          )}
          <div className="library-table">
            <div className="lib-row lib-head" style={{ gridTemplateColumns: "minmax(0, 1.5fr) minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.2fr) minmax(0, 1.6fr)" }}>
              <span>CODE</span><span>ROLE</span><span>USES</span><span>STATUS</span><span style={{ textAlign: "right" }}>ACTIONS</span>
            </div>
            {inviteCodesLoading ? (
              <div style={{ padding: "28px", textAlign: "center", color: "var(--muted)", fontSize: "12px" }}>Loading invite codes...</div>
            ) : inviteCodes.length === 0 ? (
              <div style={{ padding: "32px 24px", textAlign: "center", color: "var(--muted)", fontSize: "12px" }}>
                No invite codes yet. Generate one to let a teammate join with a role you choose.
              </div>
            ) : inviteCodes.map((invite) => {
              const active = !invite.is_revoked && !invite.expired && (invite.max_uses === null || invite.uses_count < invite.max_uses);
              const inviteLink = `${window.location.origin}/login?invite=${encodeURIComponent(invite.code)}`;
              return (
                <div key={invite.id} className="lib-row" style={{ gridTemplateColumns: "minmax(0, 1.5fr) minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.2fr) minmax(0, 1.6fr)", cursor: "default" }}>
                  <code style={{ fontSize: "11px", fontWeight: 600 }}>{invite.code}</code>
                  <Badge tone={invite.role === "ORG_ADMIN" || invite.role === "SYSTEM_ADMIN" ? "violet" : "green"}>{invite.role}</Badge>
                  <span style={{ fontSize: "11px" }}>{invite.max_uses === null ? "Unlimited" : `${invite.uses_count} / ${invite.max_uses}`}</span>
                  <span style={{ fontSize: "10px" }}>
                    <Badge tone={active ? "green" : "red"}>{active ? "Active" : invite.is_revoked ? "Revoked" : "Unavailable"}</Badge>
                    <small style={{ display: "block", color: "var(--muted)", marginTop: "4px" }}>{invite.expires_at ? `Expires ${new Date(invite.expires_at).toLocaleDateString()}` : "No expiry"}</small>
                  </span>
                  <div style={{ display: "flex", justifyContent: "flex-end", gap: "6px", flexWrap: "wrap" }}>
                    <button type="button" className="btn secondary" style={{ fontSize: "10px", padding: "3px 7px" }} onClick={() => handleCopy(invite.code, `code-${invite.id}`)}>{copiedValue === `code-${invite.id}` ? "Copied" : "Copy Code"}</button>
                    <button type="button" className="btn secondary" style={{ fontSize: "10px", padding: "3px 7px" }} onClick={() => handleCopy(inviteLink, `link-${invite.id}`)}>{copiedValue === `link-${invite.id}` ? "Copied" : "Copy Link"}</button>
                    {!invite.is_revoked && <button type="button" className="btn secondary" style={{ fontSize: "10px", padding: "3px 7px", color: "var(--red)" }} onClick={() => handleRevokeCode(invite)}>Revoke</button>}
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      </div>

      {showCodeModal && (
        <div className="sheet-backdrop" onClick={() => setShowCodeModal(false)}>
          <div className="library-card" style={{ maxWidth: "520px", margin: "100px auto", padding: "28px", background: "white", boxShadow: "0 20px 40px rgba(0,0,0,0.15)" }} onClick={(e) => e.stopPropagation()}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "16px" }}>
              <div><span className="eyebrow">ROLE-SCOPED ACCESS</span><h3 style={{ margin: "4px 0 0", font: "20px 'Newsreader', serif" }}>Generate Invite Code</h3></div>
              <button type="button" onClick={() => setShowCodeModal(false)} style={{ background: "none", border: "none", fontSize: "20px", cursor: "pointer", color: "var(--muted)" }}>×</button>
            </div>
            <form onSubmit={handleGenerateCode} style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
              <label style={{ fontSize: "11px", fontWeight: 500 }}>Role
                <select value={inviteCodeRole} onChange={(e) => setInviteCodeRole(e.target.value)} style={{ display: "block", width: "100%", height: "36px", marginTop: "6px", border: "1px solid var(--line2, #e0ddd5)", borderRadius: "5px", padding: "0 8px", background: "white" }}>
                  <option value="SUBMITTER">Submitter</option><option value="REVIEWER">Reviewer</option><option value="APPROVER">Approver</option><option value="ORG_ADMIN">Organization Admin</option>
                  {user?.role === "SYSTEM_ADMIN" && <option value="SYSTEM_ADMIN">System Admin</option>}
                </select>
              </label>
              <label style={{ fontSize: "11px", fontWeight: 500 }}>Expires in
                <select value={expiresInHours} onChange={(e) => setExpiresInHours(e.target.value)} style={{ display: "block", width: "100%", height: "36px", marginTop: "6px", border: "1px solid var(--line2, #e0ddd5)", borderRadius: "5px", padding: "0 8px", background: "white" }}>
                  <option value="24">24 hours</option><option value="168">7 days</option><option value="720">30 days</option>
                </select>
              </label>
              <label style={{ fontSize: "11px", fontWeight: 500 }}>Max uses
                <select value={maxUses} onChange={(e) => setMaxUses(e.target.value)} style={{ display: "block", width: "100%", height: "36px", marginTop: "6px", border: "1px solid var(--line2, #e0ddd5)", borderRadius: "5px", padding: "0 8px", background: "white" }}>
                  <option value="1">Single-use (1)</option><option value="10">Team (10)</option><option value="unlimited">Unlimited</option>
                </select>
              </label>
              {codeModalError && <p role="alert" style={{ margin: 0, color: "var(--red)", fontSize: "12px" }}>{codeModalError}</p>}
              <div style={{ display: "flex", justifyContent: "flex-end", gap: "10px" }}><Button variant="secondary" onClick={() => setShowCodeModal(false)}>Cancel</Button><Button variant="primary" type="submit" disabled={generatingCode}>{generatingCode ? "Generating…" : "Generate Code"}</Button></div>
            </form>
          </div>
        </div>
      )}

      {/* Invite Member Limitation & Instructions Modal */}
      {showInviteModal && (
        <div
          className="sheet-backdrop"
          onClick={() => setShowInviteModal(false)}
        >
          <div
            className="library-card"
            style={{
              maxWidth: "520px",
              margin: "100px auto",
              padding: "28px",
              background: "white",
              boxShadow: "0 20px 40px rgba(0,0,0,0.15)",
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "16px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <Icon name="contact" size={18} />
                <h3 style={{ margin: 0, font: "20px 'Newsreader', serif" }}>
                  Add Organization Member
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setShowInviteModal(false)}
                style={{ background: "none", border: "none", fontSize: "20px", cursor: "pointer", color: "var(--muted)" }}
              >
                ×
              </button>
            </div>

            <form onSubmit={handleAddMember} style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
              <p style={{ fontSize: "12px", color: "var(--body)", lineHeight: 1.6, margin: 0 }}>
                Add a person to <b>{orgSummary?.name || "this organization"}</b>. They then sign up on the login page with <b>this same email</b> and will land here with the role you choose.
              </p>
              <label style={{ fontSize: "11px", fontWeight: 500 }}>
                Email
                <input
                  type="email" required value={inviteEmail} onChange={(e) => setInviteEmail(e.target.value)}
                  placeholder="name@company.com"
                  style={{ display: "block", width: "100%", height: "36px", marginTop: "6px", border: "1px solid var(--line2, #e0ddd5)", borderRadius: "5px", padding: "0 12px", fontSize: "12px" }}
                />
              </label>
              <label style={{ fontSize: "11px", fontWeight: 500 }}>
                Role
                <select
                  value={inviteRole} onChange={(e) => setInviteRole(e.target.value)}
                  style={{ display: "block", width: "100%", height: "36px", marginTop: "6px", border: "1px solid var(--line2, #e0ddd5)", borderRadius: "5px", padding: "0 8px", fontSize: "12px", background: "white" }}
                >
                  <option value="SUBMITTER">Submitter: uploads documents</option>
                  <option value="REVIEWER">Reviewer: checks assigned documents</option>
                  <option value="APPROVER">Approver: approves or rejects</option>
                  <option value="ORG_ADMIN">Organization Admin: manages members and policies</option>
                </select>
              </label>
              {inviteError && (
                <p role="alert" style={{ margin: 0, color: "var(--red, #dc2626)", fontSize: "12px" }}>{inviteError}</p>
              )}
              <div style={{ display: "flex", justifyContent: "flex-end", gap: "10px" }}>
                <Button variant="secondary" onClick={() => setShowInviteModal(false)}>Cancel</Button>
                <Button variant="primary" type="submit" disabled={inviting}>{inviting ? "Adding…" : "Add member"}</Button>
              </div>
            </form>
          </div>
        </div>
      )}
    </AppShell>
  );
}

export default function AdminUsersPage() {
  return (
    <ProtectedRoute allowedRoles={["ORG_ADMIN", "SYSTEM_ADMIN"]}>
      <AdminUsersContent />
    </ProtectedRoute>
  );
}
