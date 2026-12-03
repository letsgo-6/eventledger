export default function EventDetailLoading() {
  return (
    <div className="space-y-5 animate-pulse">
      <div className="h-10 rounded-lg border border-slate-200 bg-white" />
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="lg:col-span-8 space-y-4">
          <div className="h-56 rounded-lg border border-slate-200 bg-white" />
          <div className="h-36 rounded-lg border border-slate-200 bg-white" />
          <div className="h-72 rounded-lg border border-slate-200 bg-white" />
        </div>
        <div className="lg:col-span-4 space-y-4">
          <div className="h-64 rounded-lg border border-slate-200 bg-white" />
          <div className="h-44 rounded-lg border border-slate-200 bg-white" />
          <div className="h-40 rounded-lg border border-slate-200 bg-white" />
        </div>
      </div>
    </div>
  );
}
