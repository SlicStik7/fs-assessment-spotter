import type { PlanResponse } from '../api/types.ts'

export function RecommendationBanner({ plan }: { plan: PlanResponse }) {
  const recommended = plan.routes.find((route) => route.id === plan.recommended_route_id)
  return (
    <div className="space-y-2">
      {!plan.travel_advised && plan.warning && (
        <div role="alert" className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm font-medium text-red-800">
          {plan.warning}
        </div>
      )}
      {/* Amber when every route crosses No Travel: still the best pick, but not an endorsement. */}
      <div
        className={`rounded-md border px-3 py-2.5 ${
          plan.travel_advised ? 'border-emerald-200 bg-emerald-50' : 'border-amber-200 bg-amber-50'
        }`}
      >
        <div
          className={`text-xs font-medium tracking-wide uppercase ${plan.travel_advised ? 'text-emerald-700' : 'text-amber-700'}`}
        >
          {plan.travel_advised ? 'Recommended' : 'Least risky option'}
        </div>
        <div className="mt-0.5 font-semibold text-slate-900">
          Route {plan.recommended_route_id}
          {recommended && <span className="font-normal text-slate-600"> · {recommended.label}</span>}
        </div>
        <p className="mt-1 text-sm text-slate-700">{plan.recommendation_reason}</p>
      </div>
      {plan.fewer_than_three && (
        <p className="text-xs text-slate-500">
          Only {plan.routes.length} distinct route{plan.routes.length === 1 ? '' : 's'} found
          {plan.fewer_than_three_reason ? `: ${plan.fewer_than_three_reason}` : '.'}
        </p>
      )}
    </div>
  )
}
