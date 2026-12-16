"use client";

/**
 * The guard for every signed-in screen.
 *
 * It only decides whether a session exists; what a user may *do* is decided by
 * the API, and the sidebar mirrors those permission flags. Guarding
 * capabilities here as well would mean two permission models that can drift.
 */
import { useEffect } from "react";
import { useRouter } from "next/navigation";

import { useAuth } from "@/lib/auth";
import { AppShell } from "@/components/AppShell";
import { Loading } from "@/components/ui";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const { user, loading } = useAuth();

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [user, loading, router]);

  if (loading || !user) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Loading label="Checking session…" />
      </div>
    );
  }

  return <AppShell>{children}</AppShell>;
}
