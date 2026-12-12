type MetricCardProps = { label: string; detail: string };
export function MetricCard({ label, detail }: MetricCardProps) {
  return <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"><h3 className="text-sm font-medium text-slate-600">{label}</h3><p className="mt-3 text-lg font-semibold text-slate-900">Unavailable</p><p className="mt-1 text-sm text-slate-500">{detail}</p></section>;
}
