import type { Metadata } from "next";
import { MetricsView } from "@/components/metrics";
import { SignedIn } from "@/components/session";

export const metadata: Metadata = { title: "Metrics · DevAssist" };

export default function MetricsPage() {
  return (
    <div className="mx-auto grid max-w-5xl gap-8 px-4 py-12">
      <div className="grid gap-1">
        <h1 className="text-3xl font-bold tracking-tight">Metrics</h1>
        <p className="text-muted">
          How much DevAssist is used, how fast it answers, and how often it is
          right.
        </p>
      </div>
      <SignedIn>
        <MetricsView />
      </SignedIn>
    </div>
  );
}
