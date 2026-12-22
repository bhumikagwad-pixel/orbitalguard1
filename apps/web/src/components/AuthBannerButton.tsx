"use client";

import type { User } from "@supabase/supabase-js";
import { LogIn, LogOut, UserCheck, X } from "lucide-react";
import { FormEvent, useEffect, useState } from "react";

import { getSupabaseClient } from "@/lib/supabase";

export function AuthBannerButton() {
  const [user, setUser] = useState<User | null>(null);
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<"signin" | "signup">("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const supabase = getSupabaseClient();

  useEffect(() => {
    if (!supabase) return;
    supabase.auth.getUser().then(({ data }) => setUser(data.user ?? null));
    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((_evt, session) => {
      setUser(session?.user ?? null);
    });
    return () => subscription.unsubscribe();
  }, [supabase]);

  if (!supabase) {
    return (
      <span className="text-[11px] font-mono text-slate-500 hidden sm:inline">
        Local Mode
      </span>
    );
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!supabase) return;
    setLoading(true);
    setStatusMsg(null);
    try {
      if (mode === "signin") {
        const { error } = await supabase.auth.signInWithPassword({ email, password });
        if (error) throw error;
        setOpen(false);
      } else {
        const { error } = await supabase.auth.signUp({ email, password });
        if (error) throw error;
        setStatusMsg("Account created! Check your email or sign in if confirmation is disabled.");
      }
    } catch (err) {
      setStatusMsg((err as Error).message);
    } finally {
      setLoading(false);
    }
  }

  async function handleSignOut() {
    if (!supabase) return;
    await supabase.auth.signOut();
  }

  return (
    <>
      {user ? (
        <div className="flex items-center gap-2">
          <span className="hidden md:inline-flex items-center gap-1.5 text-xs font-mono text-emerald-300 bg-emerald-500/10 border border-emerald-500/30 px-2.5 py-1 rounded-md">
            <UserCheck className="h-3.5 w-3.5" />
            {user.email || user.id.slice(0, 8)}
          </span>
          <button
            type="button"
            onClick={handleSignOut}
            className="flex items-center gap-1 px-2.5 py-1.5 rounded-md text-xs text-slate-300 hover:text-white hover:bg-slate-800 border border-slate-700"
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign Out
          </button>
        </div>
      ) : (
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium bg-sky-500/15 text-sky-300 border border-sky-500/40 hover:bg-sky-500/25 whitespace-nowrap"
        >
          <LogIn className="h-3.5 w-3.5" />
          Operator Sign In
        </button>
      )}

      {open && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="bg-panel border border-slate-700 rounded-xl w-full max-w-sm p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-white">
                {mode === "signin" ? "Operator Sign In" : "Create Operator Account"}
              </h3>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-3">
              <div>
                <label className="block text-xs text-slate-400 mb-1">Email</label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-sm text-white"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1">Password</label>
                <input
                  type="password"
                  required
                  minLength={6}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-sm text-white"
                />
              </div>
              {statusMsg && <p className="text-xs text-amber-300">{statusMsg}</p>}
              <button
                type="submit"
                disabled={loading}
                className="w-full py-2 rounded-lg bg-sky-500 hover:bg-sky-400 text-slate-950 font-semibold text-sm disabled:opacity-50"
              >
                {loading
                  ? "Authenticating..."
                  : mode === "signin"
                  ? "Sign In with Supabase"
                  : "Sign Up"}
              </button>
            </form>

            <div className="text-xs text-center text-slate-400">
              {mode === "signin" ? (
                <button
                  type="button"
                  onClick={() => {
                    setMode("signup");
                    setStatusMsg(null);
                  }}
                  className="text-sky-400 hover:underline"
                >
                  Need an operator account? Sign up
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => {
                    setMode("signin");
                    setStatusMsg(null);
                  }}
                  className="text-sky-400 hover:underline"
                >
                  Already registered? Sign in
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
