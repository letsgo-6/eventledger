export default function GlobalLoading() {
  return (
    <div className="space-y-5 animate-pulse">
      <div className="h-10 rounded-lg border border-slate-200 bg-white" />
      <div className="space-y-2">
        <div className="h-7 w-64 rounded bg-slate-200" />
        <div className="h-4 w-96 rounded bg-slate-200" />
      </div>
      <div className="grid gap-3 sm:grid-cols-4">
        <div className="h-20 rounded-lg border border-slate-200 bg-white" />
        <div className="h-20 rounded-lg border border-slate-200 bg-white" />
        <div className="h-20 rounded-lg border border-slate-200 bg-white" />
        <div className="h-20 rounded-lg border border-slate-200 bg-white" />
      </div>
      <div className="space-y-3">
        <div className="h-28 rounded-lg border border-slate-200 bg-white" />
        <div className="h-28 rounded-lg border border-slate-200 bg-white" />
        <div className="h-28 rounded-lg border border-slate-200 bg-white" />
      </div>
    </div>
  );
}
