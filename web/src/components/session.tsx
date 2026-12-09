"use client";

import Image from "next/image";
import { createContext, useContext, useEffect, useState } from "react";
import { api, SIGN_IN_URL, type Me } from "@/lib/api";

/** undefined while loading, null if the API couldn't be reached. */
const SessionContext = createContext<Me | null | undefined>(undefined);

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Me | null | undefined>(undefined);

  useEffect(() => {
    api.me().then(setMe, () => setMe(null));
  }, []);

  return <SessionContext.Provider value={me}>{children}</SessionContext.Provider>;
}

function SignInButton({ className = "" }: { className?: string }) {
  return (
    // A full page load, not client navigation: GitHub's sign-in page is on another site.
    <a
      href={SIGN_IN_URL}
      className={`inline-flex items-center gap-2 rounded-md bg-foreground px-3 py-1.5 text-sm font-medium text-background hover:opacity-90 ${className}`}
    >
      <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" fill="currentColor">
        <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z" />
      </svg>
      Sign in with GitHub
    </a>
  );
}

/** The header's right side: who is signed in, or a sign-in button. */
export function UserMenu() {
  const me = useContext(SessionContext);
  if (!me?.sign_in_enabled) return null; // loading, offline, or single-user local mode
  if (!me.user) return <SignInButton />;

  async function signOut() {
    await api.logout().catch(() => undefined);
    // A full page load on purpose: it drops every piece of the signed-in user's state.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign("/");
  }

  return (
    <div className="flex items-center gap-3 text-sm">
      {me.user.avatar_url && (
        <Image
          src={me.user.avatar_url}
          alt=""
          width={24}
          height={24}
          className="rounded-full"
          unoptimized
        />
      )}
      <span className="font-medium">{me.user.login}</span>
      <button type="button" onClick={signOut} className="text-muted hover:text-accent">
        Sign out
      </button>
    </div>
  );
}

/** Shows its children only to signed-in people (or always, when sign-in is off). */
export function SignedIn({ children }: { children: React.ReactNode }) {
  const me = useContext(SessionContext);
  if (me === undefined) return null; // a moment while the session loads
  if (me?.sign_in_enabled && !me.user) {
    return (
      <div className="mx-auto grid max-w-md justify-items-center gap-4 px-4 py-24 text-center">
        <h1 className="text-2xl font-bold tracking-tight">Sign in to continue</h1>
        <p className="text-muted">
          DevAssist uses your GitHub account to keep your repositories, questions and reviews
          separate from everyone else&apos;s. It only reads your public profile.
        </p>
        <SignInButton className="px-4 py-2" />
      </div>
    );
  }
  return <>{children}</>;
}
