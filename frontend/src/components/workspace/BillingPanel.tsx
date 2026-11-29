'use client';

import { useCallback, useEffect, useState } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Banner } from '@/components/ui/Banner';
import { Button } from '@/components/ui/Button';
import { Spinner } from '@/components/ui/Spinner';
import {
  cancelCheckout,
  cancelSubscription,
  confirmSandboxSettlement,
  describeError,
  fetchSubscription,
  listPlans,
  listTransactions,
  subscribeToPlan,
} from '@/lib/api';
import { formatCedi, relativeTime } from '@/lib/format';
import type { PaymentTransaction, Plan, SubscriptionResponse } from '@/lib/types';

export interface BillingPanelProps {
  token: string;
  /** Tenant admins (owner role) can manage the subscription and see the ledger. */
  canManage: boolean;
}

/**
 * DIRECTIVE 006 Task 1: professional subscription management.
 *
 * - Plans and usage are priced in Ghana cedis (₵) throughout.
 * - Paid plans NEVER activate on checkout: the subscription stays PENDING
 *   until payment settlement is independently verified. In the sandbox the
 *   tenant admin completes the clearly-labelled sandbox settlement; in
 *   production the backend refuses until the Hubtel contract is verified
 *   and credentials are authorized.
 * - Tenant admins additionally see the payment transaction ledger with
 *   full lifecycle status history.
 */
export function BillingPanel({ token, canManage }: BillingPanelProps) {
  const [subscription, setSubscription] = useState<SubscriptionResponse | null>(null);
  const [plans, setPlans] = useState<Plan[] | null>(null);
  const [transactions, setTransactions] = useState<PaymentTransaction[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyReference, setBusyReference] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const reload = useCallback(async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      const [sub, planList] = await Promise.all([fetchSubscription(token), listPlans(token)]);
      setSubscription(sub);
      setPlans(planList);
      if (canManage) {
        try {
          setTransactions(await listTransactions(token));
        } catch {
          setTransactions(null);
        }
      }
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setLoading(false);
    }
  }, [token, canManage]);

  useEffect(() => {
    if (canManage) void reload();
  }, [reload, canManage]);

  if (!canManage) {
    return (
      <p className="text-xs leading-relaxed text-muted">
        Subscription management is available to workspace owners. Ask your workspace
        administrator to review plans, payment and quota.
      </p>
    );
  }

  async function subscribe(planCode: string): Promise<void> {
    setNotice(null);
    setError(null);
    try {
      const response = await subscribeToPlan(token, planCode);
      if (response.settlement_required && response.transaction !== undefined) {
        setNotice(
          `Checkout started (sandbox reference ${response.transaction.reference}). The plan stays PENDING until payment settlement is verified - no quota is granted yet.`,
        );
      } else {
        setNotice('Plan activated without payment (free tier).');
      }
      await reload();
    } catch (caught: unknown) {
      setError(describeError(caught));
    }
  }

  async function settle(reference: string): Promise<void> {
    setBusyReference(reference);
    setError(null);
    setNotice(null);
    try {
      const response = await confirmSandboxSettlement(token, reference);
      setNotice(
        `Settlement verified for ${response.transaction.reference} (channel: ${response.transaction.settlement_channel ?? 'sandbox'}). Entitlement activated.`,
      );
      await reload();
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setBusyReference(null);
    }
  }

  async function abandon(reference: string): Promise<void> {
    setBusyReference(reference);
    setError(null);
    try {
      await cancelCheckout(token, reference);
      setNotice(`Checkout ${reference} cancelled.`);
      await reload();
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setBusyReference(null);
    }
  }

  async function terminate(): Promise<void> {
    setError(null);
    try {
      await cancelSubscription(token);
      setNotice('Subscription cancelled; the quota falls back to the free tier.');
      await reload();
    } catch (caught: unknown) {
      setError(describeError(caught));
    }
  }

  const active = subscription?.subscription ?? null;
  const pending = subscription?.pending_subscription ?? null;
  const usage = subscription?.usage ?? null;

  return (
    <div className="flex flex-col gap-5">
      {error !== null && <Banner tone="error" message={error} onDismiss={() => setError(null)} />}
      {notice !== null && <Banner tone="success" message={notice} onDismiss={() => setNotice(null)} />}

      {loading ? (
        <div className="flex items-center justify-center py-6">
          <Spinner />
        </div>
      ) : (
        <>
          <section className="rounded-xl border border-line bg-surface-2 p-4" aria-label="Current subscription">
            <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Current subscription</h3>
            {active === null || active.status === 'none' ? (
              <div className="mt-2 flex flex-col gap-2">
                <p className="text-sm text-ink">
                  Free tier{pending !== null ? ' (a checkout is pending settlement below)' : ''}
                </p>
                {pending !== null && (
                  <p className="text-xs text-muted">
                    Pending plan: <strong>{pending.plan}</strong> - waiting for verified settlement.
                  </p>
                )}
              </div>
            ) : (
              <div className="mt-2 flex flex-col gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-ink capitalize">{active.plan}</span>
                  <Badge tone={active.entitlement_active ? 'green' : 'gold'}>
                    {active.status}
                    {active.entitlement_active ? ' · entitlement active' : ' · awaiting settlement'}
                  </Badge>
                  {active.sandbox && <Badge tone="gold">sandbox payments</Badge>}
                </div>
                {active.current_period_end !== null && (
                  <p className="text-xs text-muted">
                    Current period ends {relativeTime(active.current_period_end)} ({active.current_period_end.slice(0, 10)}).
                  </p>
                )}
                <div>
                  <Button variant="danger" size="sm" onClick={() => void terminate()}>
                    Cancel subscription
                  </Button>
                </div>
              </div>
            )}
          </section>

          {usage !== null && (
            <section className="rounded-xl border border-line bg-surface-2 p-4" aria-label="Usage and quota">
              <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Usage today (UTC)</h3>
              <div className="mt-2 flex items-baseline gap-2">
                <span className="text-2xl font-semibold text-ink">{usage.used_today}</span>
                <span className="text-xs text-muted">/ {usage.quota} messages · {usage.remaining} remaining</span>
              </div>
              <div
                role="progressbar"
                aria-valuenow={usage.used_today}
                aria-valuemin={0}
                aria-valuemax={usage.quota}
                className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-line"
              >
                <div
                  className="h-full rounded-full bg-brand"
                  style={{ width: `${Math.min(100, (usage.used_today / Math.max(1, usage.quota)) * 100)}%` }}
                />
              </div>
            </section>
          )}

          <section aria-label="Plans" className="flex flex-col gap-3">
            <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Plans (Ghana cedi, per month)</h3>
            <div className="grid gap-3 sm:grid-cols-3">
              {(plans ?? []).map((plan) => {
                const current = active !== null && active.status === 'active' && active.plan === plan.code;
                const pendingThis = pending !== null && pending.plan === plan.code;
                return (
                  <div
                    key={plan.code}
                    className={
                      current
                        ? 'flex flex-col gap-2 rounded-xl border border-brand bg-brand-soft p-3'
                        : 'flex flex-col gap-2 rounded-xl border border-line bg-surface p-3'
                    }
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-semibold text-ink">{plan.name}</span>
                      <span className="text-sm font-semibold text-ink">{formatCedi(plan.price_ghs_month)}</span>
                    </div>
                    <p className="text-[11px] leading-relaxed text-muted">{plan.description}</p>
                    <p className="text-[11px] text-muted">{plan.daily_chat_messages.toLocaleString()} messages / day</p>
                    {current ? (
                      <Badge tone="green">current plan</Badge>
                    ) : pendingThis ? (
                      <Badge tone="gold">settlement pending</Badge>
                    ) : (
                      <Button
                        size="sm"
                        variant={plan.price_ghs_month === 0 ? 'secondary' : 'primary'}
                        onClick={() => void subscribe(plan.code)}
                        disabled={plan.code === 'free' && (active === null || active.status === 'none')}
                      >
                        {plan.price_ghs_month === 0 ? 'Switch to free' : 'Start checkout'}
                      </Button>
                    )}
                  </div>
                );
              })}
            </div>
            <p className="text-[11px] leading-relaxed text-muted">
              Paid plans activate only after payment settlement is independently verified.
              Sandbox checkouts are clearly labelled and never represent real money; live
              payments stay disabled until the official Hubtel integration contract has been
              verified and credentials are authorized.
            </p>
          </section>

          {pending !== null && pending.checkout_reference !== null && (
            <section className="flex flex-col gap-2 rounded-xl border border-gold/60 bg-surface p-4" aria-label="Pending settlement">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Awaiting settlement</h3>
                <Badge tone="gold">plan: {pending.plan}</Badge>
                <Badge tone="gold">sandbox</Badge>
              </div>
              <p className="text-xs leading-relaxed text-muted">
                Reference <span className="font-mono">{pending.checkout_reference}</span>. The quota is
                NOT lifted until settlement is verified - this is the DIRECTIVE 006 contract: no
                entitlement before independently verified payment settlement.
              </p>
              <div className="flex flex-wrap gap-2">
                <Button
                  size="sm"
                  variant="primary"
                  loading={busyReference === pending.checkout_reference}
                  onClick={() => void settle(pending.checkout_reference as string)}
                >
                  Confirm sandbox settlement
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  loading={busyReference === pending.checkout_reference}
                  onClick={() => void abandon(pending.checkout_reference as string)}
                >
                  Abandon checkout
                </Button>
              </div>
            </section>
          )}

          {transactions !== null && transactions.length > 0 && (
            <section className="flex flex-col gap-2" aria-label="Payment ledger">
              <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Payment ledger (tenant)</h3>
              <div className="overflow-x-auto rounded-xl border border-line">
                <table className="w-full min-w-[520px] border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-line bg-surface-2 text-muted">
                      <th scope="col" className="px-3 py-2 font-medium">Reference</th>
                      <th scope="col" className="px-3 py-2 font-medium">Amount</th>
                      <th scope="col" className="px-3 py-2 font-medium">Status</th>
                      <th scope="col" className="px-3 py-2 font-medium">Verified</th>
                      <th scope="col" className="px-3 py-2 font-medium">Created</th>
                    </tr>
                  </thead>
                  <tbody>
                    {transactions.map((tx) => (
                      <tr key={tx.transaction_id} className="border-b border-line/60 last:border-0">
                        <td className="px-3 py-2 font-mono text-[10px] text-muted">{tx.reference.slice(0, 18)}</td>
                        <td className="px-3 py-2 text-ink">{formatCedi(tx.amount_ghs)}</td>
                        <td className="px-3 py-2">
                          <Badge tone={statusTone(tx.status)}>{tx.status}</Badge>
                        </td>
                        <td className="px-3 py-2 text-muted">
                          {tx.settlement_verified ? `yes (${tx.settlement_channel ?? ''})` : 'no'}
                        </td>
                        <td className="px-3 py-2 text-muted">{tx.created_at !== null ? relativeTime(tx.created_at) : '-'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}

function statusTone(status: PaymentTransaction['status']): 'green' | 'gold' | 'red' | 'neutral' {
  switch (status) {
    case 'confirmed':
      return 'green';
    case 'pending':
      return 'gold';
    case 'failed':
    case 'expired':
      return 'red';
    default:
      return 'neutral';
  }
}
