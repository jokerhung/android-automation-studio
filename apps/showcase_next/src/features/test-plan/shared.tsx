'use client';

import Link from 'next/link';
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { useAppPreferences } from '@/app/providers';
import { Dialog } from '@/components/ui/dialog';
import { testPlanApi } from './api';
import { RESULTS } from './logic';
import type { ActiveRun, Result } from './types';

export const POLL_MS = 2_000;
export const IDLE_POLL_MS = 5_000;

export const message = (reason: unknown) => (reason instanceof Error ? reason.message : String(reason));

/**
 * Reads now and then every `interval`, not while the tab is hidden. `reload`
 * reads at once; a slower earlier read never overwrites a later one.
 */
export function useResource<T>(read: (signal: AbortSignal) => Promise<T>, interval: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const issued = useRef(0);
  const applied = useRef(0);
  const controller = useRef<AbortController | null>(null);

  const reload = useCallback(async () => {
    const signal = controller.current?.signal;
    if (!signal) return;
    const ticket = ++issued.current;
    try {
      const result = await read(signal);
      if (signal.aborted || ticket < applied.current) return;
      applied.current = ticket;
      setData(result);
      setError('');
    } catch (reason) {
      if (signal.aborted || ticket < applied.current) return;
      applied.current = ticket;
      setError(message(reason));
    }
  }, [read]);

  useEffect(() => {
    const own = new AbortController();
    controller.current = own;
    setData(null);
    setError('');
    void reload();
    return () => own.abort();
  }, [reload]);

  useEffect(() => {
    if (interval <= 0) return undefined;
    let timer: number | undefined;
    let stopped = false;
    const schedule = () => {
      timer = window.setTimeout(async () => {
        if (!document.hidden) await reload();
        if (!stopped) schedule();
      }, interval);
    };
    schedule();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [reload, interval]);

  return { data, error, reload };
}

/** An action with its own busy state and error, such as a save or a delete. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const run = useCallback(async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError('');
    try {
      await action();
      return true;
    } catch (reason) {
      setError(message(reason));
      return false;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, run, setError };
}

export const ErrorBox = ({ text }: { text: string }) => (text ? <p role="alert" className="tpError">{text}</p> : null);

export function ResultBadge({ result }: { result: Result }) {
  const { t } = useAppPreferences();
  return <span className="tpBadge" data-kind={result}>{t(`tp.result.${result}`)}</span>;
}

export function Tally({ tally }: { tally: Record<Result, number> }) {
  const { t } = useAppPreferences();
  return (
    <span className="tpTally">
      {RESULTS.filter(result => tally[result] > 0 || result === 'ok' || result === 'ng').map(result => (
        <span key={result} className="tpBadge" data-kind={tally[result] > 0 ? result : undefined}>{tally[result]} {t(`tp.result.${result}`)}</span>
      ))}
    </span>
  );
}

export function ConfirmDelete({ title, text, onCancel, onConfirm }: {
  title: string; text: ReactNode; onCancel(): void; onConfirm(): Promise<unknown>;
}) {
  const { t } = useAppPreferences();
  const action = useAction();
  return (
    <Dialog open title={title} onClose={onCancel}>
      <div className="tpDialog">
        <p>{text}</p>
        <ErrorBox text={action.error} />
        <footer>
          <button type="button" onClick={onCancel}>{t('tp.cancel')}</button>
          <button type="button" className="tpDanger" disabled={action.busy} onClick={() => void action.run(onConfirm)}>{t('tp.delete')}</button>
        </footer>
      </div>
    </Dialog>
  );
}

/** Every running suite on the server, whichever project it belongs to. */
export function ActiveRuns({ runs, onChanged }: { runs: ActiveRun[]; onChanged(): void }) {
  const { t } = useAppPreferences();
  const action = useAction();
  if (runs.length === 0) return null;
  return (
    <section className="tpActive" aria-label={t('tp.active')}>
      <strong>{t('tp.activeCount', { count: runs.length })}</strong>
      <ul>
        {runs.map(run => (
          <li key={run.id}>
            <span>{run.suite_name} · {run.device_serial} · <b>{run.done}/{run.total}</b></span>
            <Link href={`/test-plan/?project=${encodeURIComponent(run.project_id)}&suite=${encodeURIComponent(run.suite_id)}`}>{t('tp.open')}</Link>
            <button type="button" className="tpDanger" disabled={action.busy || run.status === 'stopping'}
              aria-label={t('tp.stopSuite', { suite: run.suite_name })}
              onClick={() => void action.run(async () => { await testPlanApi.stopRun(run.id); onChanged(); })}>{t('tp.stop')}</button>
          </li>
        ))}
      </ul>
      <ErrorBox text={action.error} />
    </section>
  );
}
