import { PageSkeleton } from "@/components/page-skeleton";

export default function ApplicationLoading() {
  return <PageSkeleton width="max-w-6xl" titleWidth="w-72" cards={1} cardClass="h-80" />;
}
