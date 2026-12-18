import { PageSkeleton } from "@/components/page-skeleton";

export default function MatchesLoading() {
  return <PageSkeleton width="max-w-6xl" titleWidth="w-40" cards={4} cardClass="h-32" />;
}
