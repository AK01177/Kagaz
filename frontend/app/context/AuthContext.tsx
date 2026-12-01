"use client";

import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { Session } from "@supabase/supabase-js";
import { supabase } from "../lib/supabase";
import { apiError } from "../lib/api";


export interface AuthUser {
  user_id: string;
  email: string;
  name: string;
  role: string;
  organization_id: string;
  active: boolean;
  username?: string;
  avatar_url?: string;
  created_at?: string;
  is_verified?: boolean;
}
export interface OrganizationMembership { organization_id: string; organization_name?: string; role: string }
export interface AuthContextType {
  user: AuthUser | null;
  token: string | null;
  activeOrgId: string | null;
  memberships: OrganizationMembership[];
  isAuthenticated: boolean;
  isLoading: boolean;
  /** True once the user has picked an organization in this browser session. */
  orgConfirmed: boolean;
  sessionExpired: boolean;
  /** needsWorkspace: signed in, but this email belongs to no organization yet. */
  login: (email: string, password: string, organizationId?: string) => Promise<{ success: boolean; error?: string; needsWorkspace?: boolean }>;
  register: (name: string, email: string, password: string) => Promise<{ success: boolean; error?: string; confirmationRequired?: boolean; needsWorkspace?: boolean }>;
  /** Self-service sign-up: create my own organization and become its admin. */
  createOrganization: (name: string) => Promise<{ success: boolean; error?: string }>;
  joinOrganization: (organizationId: string) => Promise<{ success: boolean; error?: string }>;
  logout: (options?: { reason?: string }) => void;
  switchOrganization: (organizationId: string) => Promise<{ success: boolean; error?: string }>;
  selectOrganization: (organizationId: string) => Promise<{ success: boolean; error?: string }>;
  fetchWithAuth: (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;
  clearSessionExpiredNotice: () => void;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

const ORG_CONFIRMED_KEY = "kagaz_org_confirmed";
const ACTIVE_ORG_KEY = "kagaz_active_org";

function rememberedOrg(): string | null {
  try { return localStorage.getItem(ACTIVE_ORG_KEY); } catch { return null; }
}

/** Keep the previous object when nothing changed, so pages do not reload their data. */
function unchanged<T>(previous: T, next: T): T {
  return JSON.stringify(previous) === JSON.stringify(next) ? previous : next;
}

export function clearStoredSession() {
  for (const key of ["kagaz_token", ACTIVE_ORG_KEY, "kagaz_user_email", "kagaz_user_role", "kagaz_user_name", ORG_CONFIRMED_KEY]) {
    try { localStorage.removeItem(key); sessionStorage.removeItem(key); } catch { /* restricted storage */ }
  }

  try {
    for (const key of Object.keys(sessionStorage)) {
      if (key.startsWith("kagaz_doc_")) sessionStorage.removeItem(key);
    }
  } catch { /* restricted storage */ }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [activeOrgId, setActiveOrgId] = useState<string | null>(null);
  const [memberships, setMemberships] = useState<OrganizationMembership[]>([]);
  const [isLoading, setIsLoading] = useState(() => Boolean(supabase));
  const [sessionExpired, setSessionExpired] = useState(false);
  const [orgConfirmed, setOrgConfirmed] = useState(() => {
    try { return typeof window !== "undefined" && sessionStorage.getItem(ORG_CONFIRMED_KEY) === "1"; } catch { return false; }
  });

  // Whose profile is on screen. Lets a renewed session update quietly instead of starting over.
  const loadedRef = useRef<{ authUserId: string; orgId: string; token: string } | null>(null);
  // The user of the newest session, so a slow response cannot sign someone back in after log out.
  const sessionUserRef = useRef<string | null>(null);

  const forgetProfile = useCallback(() => {
    loadedRef.current = null;
    setUser(null); setActiveOrgId(null); setMemberships([]);
  }, []);

  const loadIdentity = useCallback(async (
    session: Session | null,
    targetOrg?: string | null,
  ): Promise<{ success: boolean; error?: string; code?: string }> => {
    sessionUserRef.current = session?.user.id ?? null;
    if (!session || !supabase) {
      setToken(null); forgetProfile();
      return { success: false, error: "No active Supabase session was returned." };
    }
    const authUserId = session.user.id;
    const loaded = loadedRef.current?.authUserId === authUserId ? loadedRef.current : null;
    let orgId = targetOrg || loaded?.orgId;
    // supabase-js repeats the same session, for example when the tab regains focus.
    if (loaded && loaded.token === session.access_token && orgId === loaded.orgId) return { success: true };
    setToken(session.access_token);
    if (!loaded) forgetProfile();
    const request = () => {
      const headers: Record<string, string> = { Authorization: `Bearer ${session.access_token}` };
      if (orgId) headers["X-Organization-Id"] = orgId;
      return Promise.all([
        fetch(`/api/auth/me`, { headers }),
        fetch(`/api/auth/memberships`, { headers }),
      ]);
    };
    try {
      let [profileRes, membershipsRes] = await request();
      // The remembered organization may no longer include this user: fall back to their default one.
      if (profileRes.status === 403 && !loaded && orgId && orgId === rememberedOrg()) {
        try { localStorage.removeItem(ACTIVE_ORG_KEY); } catch { /* restricted storage */ }
        orgId = undefined;
        [profileRes, membershipsRes] = await request();
      }
      if (sessionUserRef.current !== authUserId) return { success: false, error: "You signed out." };
      if (profileRes.status === 401) {
        setSessionExpired(true); setToken(null); forgetProfile();
        return { success: false, error: "Kagaz rejected the Supabase access token. Check the backend Supabase URL and key, then restart the backend." };
      }
      if (!profileRes.ok) {
        // While renewing, only a refusal signs the user out. A brief outage keeps them in.
        if (loaded && profileRes.status === 403) forgetProfile();
        const data = await profileRes.json().catch(() => null);
        return {
          success: false,
          code: data?.error?.code ?? data?.detail?.code,
          error: apiError(data, `Kagaz API returned HTTP ${profileRes.status}.`),
        };
      }
      const profile = await profileRes.json();
      const metadata = session.user.user_metadata || {};
      const nextUser: AuthUser = {
        user_id: profile.user_id, email: profile.email || session.user.email || "",
        name: profile.name || metadata.full_name || metadata.name || profile.email || "Kagaz User", role: profile.role,
        organization_id: profile.organization_id, active: profile.active ?? true,
        username: profile.username || metadata.username || metadata.preferred_username || undefined,
        avatar_url: profile.avatar_url || metadata.avatar_url || metadata.picture || undefined,
        created_at: profile.created_at || session.user.created_at || undefined,
        is_verified: Boolean(
          profile.email_verified ??
          session.user.email_confirmed_at ??
          session.user.confirmed_at ??
          metadata.email_verified
        ),
      };
      const membershipData = membershipsRes.ok ? await membershipsRes.json() : null;
      const nextMemberships: OrganizationMembership[] = membershipData?.memberships?.length
        ? membershipData.memberships
        : [{ organization_id: nextUser.organization_id, role: nextUser.role }];
      loadedRef.current = { authUserId, orgId: nextUser.organization_id, token: session.access_token };
      setToken(session.access_token); setActiveOrgId(nextUser.organization_id);
      setUser((previous) => unchanged(previous, nextUser));
      setMemberships((previous) => (!membershipData && loaded ? previous : unchanged(previous, nextMemberships)));
      setSessionExpired(false);
      return { success: true };
    } catch (error) {
      return { success: false, error: error instanceof Error ? error.message : "Could not connect to the Kagaz backend." };
    }
  }, [forgetProfile]);

  useEffect(() => {
    if (!supabase) return;
    let active = true;
    // Fires with the stored session first (INITIAL_SESSION), then on sign-in, renewal and sign-out.
    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, session) => {
      if (!active) return;
      // Loading ends only once the profile has arrived, so protected pages do not redirect early.
      void loadIdentity(session, loadedRef.current ? null : rememberedOrg())
        .finally(() => { if (active) setIsLoading(false); });
    });
    return () => { active = false; subscription.unsubscribe(); };
  }, [loadIdentity]);

  const login = useCallback(async (email: string, password: string, organizationId?: string) => {
    if (!supabase) return { success: false, error: "Supabase is not configured. Set the frontend Supabase URL and anon key." };
    const { data, error } = await supabase.auth.signInWithPassword({ email: email.trim().toLowerCase(), password });
    if (error) return { success: false, error: error.message };
    try { sessionStorage.removeItem(ORG_CONFIRMED_KEY); } catch { /* restricted storage */ }
    setOrgConfirmed(false);
    const identity = await loadIdentity(data.session, organizationId);
    if (identity.code === "MEMBERSHIP_REQUIRED") return { success: false, needsWorkspace: true };
    if (!identity.success) return { success: false, error: `Supabase sign-in succeeded, but Kagaz could not load your workspace: ${identity.error}` };
    return { success: true };
  }, [loadIdentity]);

  const register = useCallback(async (name: string, email: string, password: string) => {
    if (!supabase) return { success: false, error: "Supabase is not configured. Set the frontend Supabase URL and anon key." };
    const { data, error } = await supabase.auth.signUp({
      email: email.trim().toLowerCase(), password,
      options: { data: { full_name: name.trim() }, emailRedirectTo: `${window.location.origin}/login` },
    });
    if (error) return { success: false, error: error.message };
    // No session means email confirmation is switched on: the user confirms, then signs in.
    if (!data.session) return { success: true, confirmationRequired: true };
    // Signed in already: the next step is naming their organization.
    const identity = await loadIdentity(data.session);
    return { success: true, needsWorkspace: identity.code === "MEMBERSHIP_REQUIRED" };
  }, [loadIdentity]);

  const createOrganization = useCallback(async (name: string) => {
    if (!supabase) return { success: false, error: "Supabase is not configured." };
    const { data: { session } } = await supabase.auth.getSession();
    if (!session) return { success: false, error: "Your session ended. Sign in again." };
    const response = await fetch("/api/auth/organizations", {
      method: "POST",
      headers: { Authorization: `Bearer ${session.access_token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    const body = await response.json().catch(() => null);
    if (!response.ok) return { success: false, error: apiError(body, `Could not create the organization (HTTP ${response.status}).`) };
    try { sessionStorage.removeItem(ORG_CONFIRMED_KEY); } catch { /* restricted storage */ }
    setOrgConfirmed(false);
    const identity = await loadIdentity(session, body.organization_id);
    return identity.success ? { success: true } : { success: false, error: identity.error };
  }, [loadIdentity]);

  const joinOrganization = useCallback(async (organizationId: string) => {
    try {
      if (!supabase) return { success: false, error: "Supabase is not configured." };
      const { data: { session } } = await supabase.auth.getSession();
      if (!session) return { success: false, error: "Your session ended. Sign in again." };
      const response = await fetch(`/api/auth/memberships/join`, {
        method: "POST",
        headers: { Authorization: `Bearer ${session.access_token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ organization_id: organizationId }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) return { success: false, error: apiError(body, `Could not join the organization (HTTP ${response.status}).`) };
      const identity = await loadIdentity(session, organizationId);
      return identity.success ? { success: true } : { success: false, error: identity.error };
    } catch (error) {
      return { success: false, error: error instanceof Error ? error.message : "Could not connect to the Kagaz backend." };
    }
  }, [loadIdentity]);

  const logout = useCallback((options?: { reason?: string }) => {
    if (supabase) void supabase.auth.signOut();
    sessionUserRef.current = null;
    clearStoredSession(); setOrgConfirmed(false); setToken(null); forgetProfile();
    if (options?.reason === "expired") setSessionExpired(true);
  }, [forgetProfile]);

  const switchOrganization = useCallback(async (organizationId: string) => {
    if (!token || !memberships.some((membership) => membership.organization_id === organizationId)) return { success: false, error: "You are not a member of that organization." };
    const response = await fetch(`/api/auth/me`, { headers: { Authorization: `Bearer ${token}`, "X-Organization-Id": organizationId } });
    if (!response.ok) return { success: false, error: "Unable to switch organization. Confirm your membership with an administrator." };
    const profile = await response.json();
    setUser((prev) => ({
      user_id: profile.user_id,
      email: profile.email || prev?.email || "",
      name: profile.name || prev?.name || profile.email || "Kagaz User",
      role: profile.role,
      organization_id: profile.organization_id,
      active: profile.active ?? true,
      username: profile.username || prev?.username,
      avatar_url: profile.avatar_url || prev?.avatar_url,
      created_at: profile.created_at || prev?.created_at,
      is_verified: profile.email_verified ?? prev?.is_verified,
    }));
    setActiveOrgId(profile.organization_id);
    if (loadedRef.current) loadedRef.current.orgId = profile.organization_id;
    try { localStorage.setItem(ACTIVE_ORG_KEY, profile.organization_id); } catch { /* restricted storage */ }
    return { success: true };
  }, [token, memberships]);

  // Used by the organization picker: switch, then remember the choice for this browser session.
  const selectOrganization = useCallback(async (organizationId: string) => {
    const result = await switchOrganization(organizationId);
    if (result.success) {
      try { sessionStorage.setItem(ORG_CONFIRMED_KEY, "1"); } catch { /* restricted storage */ }
      setOrgConfirmed(true);
    }
    return result;
  }, [switchOrganization]);

  const fetchWithAuth = useCallback(async (input: RequestInfo | URL, init?: RequestInit) => {
    const headers = new Headers(init?.headers || {});
    if (token) headers.set("Authorization", `Bearer ${token}`);
    if (activeOrgId) headers.set("X-Organization-Id", activeOrgId);
    const response = await fetch(input, { ...init, headers });
    if (response.status === 401) logout({ reason: "expired" });
    return response;
  }, [token, activeOrgId, logout]);

  const value: AuthContextType = {
    user, token, activeOrgId, memberships, isAuthenticated: !!token && !!user,
    isLoading, orgConfirmed, sessionExpired, login, register, createOrganization, joinOrganization, logout, switchOrganization, selectOrganization, fetchWithAuth,
    clearSessionExpiredNotice: () => setSessionExpired(false),
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used within an AuthProvider");
  return context;
}
