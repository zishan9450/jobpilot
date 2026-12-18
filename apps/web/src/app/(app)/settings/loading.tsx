import { PageSkeleton } from "@/components/page-skeleton";

export default function SettingsLoading() {
  return <PageSkeleton width="max-w-2xl" titleWidth="w-40" cards={2} cardClass="h-40" />;
}
