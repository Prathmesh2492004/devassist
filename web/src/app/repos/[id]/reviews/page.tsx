import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Reviews } from "@/components/reviews";
import { SignedIn } from "@/components/session";

export const metadata: Metadata = { title: "Reviews · DevAssist" };

export default async function RepoReviewsPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const repoId = Number((await params).id);
  if (!Number.isInteger(repoId) || repoId <= 0) notFound();
  return (
    <SignedIn>
      <Reviews repoId={repoId} />
    </SignedIn>
  );
}
