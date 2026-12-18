import { PageSkeleton } from "@/components/page-skeleton";

export default function ProfileLoading() {
  return <PageSkeleton width="max-w-2xl" titleWidth="w-36" cards={3} cardClass="h-40" />;
}
