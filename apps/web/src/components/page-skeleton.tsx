export function PageSkeleton({
  width = "max-w-3xl",
  titleWidth = "w-48",
  cards = 3,
  cardClass = "h-36",
}: {
  width?: string;
  titleWidth?: string;
  cards?: number;
  cardClass?: string;
}) {
  return (
    <div className={`mx-auto ${width}`} aria-busy="true" aria-live="polite" aria-label="Loading page">
      <div className="mb-6 animate-pulse">
        <div className={`h-9 ${titleWidth} rounded-full bg-white`} />
        <div className="mt-3 h-4 w-72 max-w-full rounded-full bg-white/80" />
      </div>
      <div className="animate-pulse space-y-4">
        {Array.from({ length: cards }, (_, index) => (
          <div key={index} className={`rounded-2xl border border-[#E5E7EB] bg-white shadow-sm ${cardClass}`} />
        ))}
      </div>
    </div>
  );
}
