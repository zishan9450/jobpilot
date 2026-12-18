export default function DashboardLoading() {
  return (
    <div aria-busy="true" aria-live="polite" aria-label="Loading dashboard">
      <div className="mb-6 animate-pulse">
        <div className="h-10 w-56 rounded-full bg-white" />
        <div className="mt-3 h-4 w-72 rounded-full bg-white/80" />
      </div>
      <div className="grid animate-pulse gap-3 sm:grid-cols-4">
        {Array.from({ length: 4 }, (_, index) => (
          <div key={index} className="h-28 rounded-2xl border border-[#E5E7EB] bg-white shadow-sm" />
        ))}
      </div>
      <div className="mt-4 h-32 animate-pulse rounded-2xl border border-[#E5E7EB] bg-white shadow-sm" />
    </div>
  );
}
