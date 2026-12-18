import { PageSkeleton } from "@/components/page-skeleton";

export default function QuestionsLoading() {
  return <PageSkeleton width="max-w-2xl" titleWidth="w-64" cards={3} cardClass="h-24" />;
}
