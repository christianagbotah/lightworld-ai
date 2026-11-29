'use client';

import { useCallback, useEffect, useState } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Banner } from '@/components/ui/Banner';
import { Spinner } from '@/components/ui/Spinner';
import { describeError, fetchAdminBillingSummary, fetchAdminBillingTransactions } from '@/lib/api';
import { formatCedi, relativeTime } from '@/lib/format';
import type { AdminBillingSummary, AdminTransactionRecord } from '@/lib/types';

export interface AdminBillingPanelProps {
  token: string;
  /** Only platform administrators reach the billing dashboards. */
  isPlatformAdmin: boolean;
}

const STATUS_ORDER = ['pending', 'confirmed', 'failed', 'expired', 'cancelled', 'refunded'] as const;

/**
 * DIRECTIVE 006 Task 1: administrative billing dashboards (platform admin).
 * Aggregate-only summary plus the global transaction ledger; sandbox
 * amounts are always flagged as simulated, never presented as revenue.
 */
export function AdminBillingPanel({ token, isPlatformAdmin }: AdminBillingPanelProps) {
  const [summary, setSummary] = useState<AdminBillingSummary | null>(null);
  const [ledger, setLedger] = useState<AdminTransactionRecord[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      const [summaryData, ledgerData] = await Promise.all([
        fetchAdminBillingSummary(token),
        fetchAdminBillingTransactions(token),
      ]);
      setSummary(summaryData);
      setLedger(ledgerData);
    } catch (caught: unknown) {
      setError(describeError(caught));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    if (isPlatformAdmin) void reload();
  }, [reload, isPlatformAdmin]);

  if (!isPlatformAdmin) {
    return (
      <p className="text-xs leading-relaxed text-muted">
        The administrative billing dashboard is restricted to Lightworld platform
        administrators. Tenant-level billing lives under Billing.
      </p>
    );
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-6">
        <Spinner />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      {error !== null && <Banner tone="error" message={error} onDismiss={() => setError(null)} />}
      {summary !== null && (
        <>
          <section className="grid grid-cols-2 gap-3 sm:grid-cols-4" aria-label="Billing aggregates">
            {STATUS_ORDER.map((status) => (
              <div key={status} className="rounded-xl border border-line bg-surface-2 p-3">
                <p className="text-[10px] font-semibold uppercase tracking-wider text-muted">{status}</p>
                <p className="mt-1 text-xl font-semibold text-ink">
                  {summary.transactions_by_status[status] ?? 0}
                </p>
              </div>
            ))}
          </section>
          <section className="grid grid-cols-2 gap-3" aria-label="Revenue aggregates">
            <div className="rounded-xl border border-line bg-surface-2 p-3">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-muted">Settled this month</p>
              <p className="mt-1 text-xl font-semibold text-ink">
                {formatCedi(summary.settled_ghs_this_month)}{' '}
                <span className="text-[10px] font-normal text-muted">{summary.currency}</span>
              </p>
            </div>
            <div className="rounded-xl border border-line bg-surface-2 p-3">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-muted">Refunded (total)</p>
              <p className="mt-1 text-xl font-semibold text-ink">
                {formatCedi(summary.refunded_ghs_total)}{' '}
                <span className="text-[10px] font-normal text-muted">{summary.currency}</span>
              </p>
            </div>
          </section>
          <section className="flex flex-col gap-2" aria-label="Active entitlements">
            <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Active entitlements by plan</h3>
            <div className="flex flex-wrap gap-2">
              {Object.entries(summary.active_entitlements_by_plan).map(([plan, count]) => (
                <Badge key={plan} tone={count > 0 ? 'green' : 'neutral'}>
                  {plan}: {count}
                </Badge>
              ))}
            </div>
          </section>
          <Banner tone="warning" message={summary.note} />
        </>
      )}
      {ledger !== null && ledger.length > 0 && (
        <section className="flex flex-col gap-2" aria-label="Global payment ledger">
          <h3 className="text-[10px] font-semibold uppercase tracking-wider text-muted">Global transaction ledger</h3>
          <div className="max-h-64 overflow-auto rounded-xl border border-line">
            <table className="w-full min-w-[560px] border-collapse text-left text-xs">
              <thead className="sticky top-0">
                <tr className="border-b border-line bg-surface-2 text-muted">
                  <th scope="col" className="px-3 py-2 font-medium">Reference</th>
                  <th scope="col" className="px-3 py-2 font-medium">Plan</th>
                  <th scope="col" className="px-3 py-2 font-medium">Amount</th>
                  <th scope="col" className="px-3 py-2 font-medium">Status</th>
                  <th scope="col" className="px-3 py-2 font-medium">Sandbox</th>
                  <th scope="col" className="px-3 py-2 font-medium">Created</th>
                </tr>
              </thead>
              <tbody>
                {ledger.map((row) => (
                  <tr key={row.transaction_id} className="border-b border-line/60 last:border-0">
                    <td className="px-3 py-2 font-mono text-[10px] text-muted">{row.reference.slice(0, 16)}</td>
                    <td className="px-3 py-2 text-ink">{row.plan_code}</td>
                    <td className="px-3 py-2 text-ink">{formatCedi(row.amount_ghs)}</td>
                    <td className="px-3 py-2">
                      <Badge tone={row.status === 'confirmed' ? 'green' : row.status === 'pending' ? 'gold' : 'neutral'}>
                        {row.status}
                      </Badge>
                    </td>
                    <td className="px-3 py-2">{row.sandbox ? <Badge tone="gold">sandbox</Badge> : 'no'}</td>
                    <td className="px-3 py-2 text-muted">{row.created_at !== null ? relativeTime(row.created_at) : '-'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
