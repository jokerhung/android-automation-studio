'use client';

import Link from 'next/link';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useAppPreferences } from '@/app/providers';
import { Dialog } from '@/components/ui/dialog';
import { testPlanApi } from './api';
import { formatElapsed, MAX_CODE, MAX_TEXT, type Row } from './logic';
import { ErrorBox, message, ResultBadge, useAction } from './shared';
import type { CaseInput, ImportMode, ImportResult, TestCase } from './types';

export function CaseDialog({ editing, onCancel, onSave }: {
  editing: TestCase | null; onCancel(): void; onSave(input: CaseInput): Promise<unknown>;
}) {
  const { t } = useAppPreferences();
  const [code, setCode] = useState(editing?.code ?? '');
  const [step, setStep] = useState(editing?.step ?? '');
  const [expected, setExpected] = useState(editing?.expected ?? '');
  const action = useAction();
  const complete = Boolean(step.trim() && expected.trim());
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (complete) void action.run(() => onSave({ code: code.trim(), step: step.trim(), expected: expected.trim() }));
  };
  return (
    <Dialog open title={editing ? t('tp.editCaseNamed', { code: editing.code }) : t('tp.addCase')} onClose={onCancel}>
      <form className="tpDialog" onSubmit={submit}>
        <label className="tpField">ID
          <input type="text" value={code} maxLength={MAX_CODE} placeholder={t('tp.codePlaceholder')} onChange={event => setCode(event.target.value)} />
        </label>
        <label className="tpField">Step
          <textarea rows={5} value={step} maxLength={MAX_TEXT} placeholder={t('tp.stepPlaceholder')} autoFocus onChange={event => setStep(event.target.value)} />
        </label>
        <label className="tpField">Expected
          <textarea rows={3} value={expected} maxLength={MAX_TEXT} placeholder={t('tp.expectedPlaceholder')} onChange={event => setExpected(event.target.value)} />
        </label>
        <p className="tpMuted">{t('tp.privacy')}</p>
        <ErrorBox text={action.error} />
        <footer>
          <button type="button" onClick={onCancel}>{t('tp.cancel')}</button>
          <button type="submit" className="tpPrimary" disabled={action.busy || !complete}>{t('tp.save')}</button>
        </footer>
      </form>
    </Dialog>
  );
}

export function CaseDetail({ row, onClose }: { row: Row; onClose(): void }) {
  const { t } = useAppPreferences();
  const item = row.item;
  const seconds = item?.started_at && item.finished_at ? item.finished_at - item.started_at : null;
  return (
    <Dialog open title={row.code} onClose={onClose}>
      <div className="tpDialog">
        <dl>
          <dt>Step</dt><dd>{row.step}</dd>
          <dt>Expected</dt><dd>{row.expected}</dd>
          <dt>{t('tp.status')}</dt><dd>{t(`tp.status.${row.status}`)}</dd>
          <dt>Result</dt><dd>{item?.result ? <ResultBadge result={item.result} /> : '—'}</dd>
          <dt>Reason</dt><dd>{item?.reason || '—'}</dd>
          <dt>{t('tp.verdictSource')}</dt><dd>{item?.verdict_source ? t(`tp.source.${item.verdict_source}`) : '—'}</dd>
          {seconds !== null && <><dt>{t('tp.duration')}</dt><dd>{formatElapsed(seconds)}</dd></>}
        </dl>
        <footer>
          {item?.session_id && (item.session_exists === false
            ? <span className="tpMuted">{t('tp.sessionDeleted')}</span>
            : <Link href={`/workspace/?session=${encodeURIComponent(item.session_id)}`}>{t('tp.openSession')}</Link>)}
          <button type="button" onClick={onClose}>{t('tp.close')}</button>
        </footer>
      </div>
    </Dialog>
  );
}

/** Preview first, then apply exactly what was previewed. */
export function ImportDialog({ suiteId, file, onCancel, onDone }: {
  suiteId: string; file: File; onCancel(): void; onDone(): void;
}) {
  const { t } = useAppPreferences();
  const [mode, setMode] = useState<ImportMode>('merge');
  const [preview, setPreview] = useState<ImportResult | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const action = useAction();
  const latest = useRef(0);

  useEffect(() => {
    const ticket = ++latest.current;
    setPreview(null);
    setError('');
    testPlanApi.importCases(suiteId, file, mode, null).then(
      result => { if (ticket === latest.current) setPreview(result); },
      reason => { if (ticket === latest.current) setError(message(reason)); },
    );
  }, [suiteId, file, mode, attempt]);

  const counts = preview?.counts;
  const apply = () => {
    if (preview?.revision === null || preview?.revision === undefined) return;
    const revision = preview.revision;
    void action.run(async () => {
      try {
        await testPlanApi.importCases(suiteId, file, mode, revision);
      } catch (reason) {
        // The suite changed under the preview: show what an import would do now.
        setAttempt(value => value + 1);
        throw reason;
      }
      onDone();
    });
  };
  return (
    <Dialog open title={t('tp.import.title')} onClose={onCancel}>
      <div className="tpDialog">
        <p><b>{file.name}</b></p>
        <fieldset className="tpChoices">
          <legend className="tpHidden">{t('tp.import.mode')}</legend>
          {(['merge', 'replace'] as const).map(value => (
            <label key={value}>
              <input type="radio" name="importMode" checked={mode === value} onChange={() => setMode(value)} />
              {t(`tp.import.${value}`)}
            </label>
          ))}
        </fieldset>
        {!preview && !error && <p role="status">{t('tp.import.reading')}</p>}
        {preview && preview.errors.length > 0 && (
          <div className="tpNote" data-kind="error" role="alert">
            <b>{t('tp.import.errors', { count: preview.errors.length })}</b>
            <ul>{preview.errors.map((item, index) => <li key={index}>{t('tp.import.row', { line: item.line })} {item.message}</li>)}</ul>
          </div>
        )}
        {counts && (
          <>
            <p className="tpTally" role="status">
              <span className="tpBadge" data-kind="ok">{t('tp.import.added', { count: counts.added })}</span>
              <span className="tpBadge" data-kind="run">{t('tp.import.updated', { count: counts.updated })}</span>
              <span className="tpBadge">{t('tp.import.unchanged', { count: counts.unchanged })}</span>
              {counts.removed > 0 && <span className="tpBadge" data-kind="error">{t('tp.import.removed', { count: counts.removed })}</span>}
            </p>
            {counts.removed > 0
              ? <p className="tpNote" data-kind="warning">{t('tp.import.removeWarning', { codes: (preview.removed_codes ?? []).slice(0, 20).join(', ') })}</p>
              : <p className="tpNote">{t('tp.import.ignored')}</p>}
          </>
        )}
        <ErrorBox text={error || action.error} />
        <footer>
          <button type="button" onClick={onCancel}>{t('tp.cancel')}</button>
          <button type="button" className="tpPrimary" disabled={!counts || action.busy} onClick={apply}>{t('tp.import.apply')}</button>
        </footer>
      </div>
    </Dialog>
  );
}
