'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useCallback, useState, type FormEvent } from 'react';
import { useAppPreferences } from '@/app/providers';
import { Dialog } from '@/components/ui/dialog';
import { testPlanApi } from './api';
import { formatTime, MAX_DESCRIPTION, MAX_NAME } from './logic';
import { ActiveRuns, ConfirmDelete, ErrorBox, POLL_MS, Tally, useAction, useResource } from './shared';
import type { Project, SuiteRow } from './types';

const projectHref = (id: string) => `/test-plan/?project=${encodeURIComponent(id)}`;
const suiteHref = (projectId: string, suiteId: string) => `${projectHref(projectId)}&suite=${encodeURIComponent(suiteId)}`;

function NameDialog({ title, withDescription, onCancel, onSave }: {
  title: string; withDescription: boolean; onCancel(): void; onSave(name: string, description: string): Promise<unknown>;
}) {
  const { t } = useAppPreferences();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const action = useAction();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (name.trim()) void action.run(() => onSave(name.trim(), description.trim()));
  };
  return (
    <Dialog open title={title} onClose={onCancel}>
      <form className="tpDialog" onSubmit={submit}>
        <label className="tpField">{t('tp.name')}
          <input type="text" value={name} maxLength={MAX_NAME} autoFocus onChange={event => setName(event.target.value)} />
        </label>
        {withDescription && (
          <label className="tpField">{t('tp.description')}
            <input type="text" value={description} maxLength={MAX_DESCRIPTION} onChange={event => setDescription(event.target.value)} />
          </label>
        )}
        <ErrorBox text={action.error} />
        <footer>
          <button type="button" onClick={onCancel}>{t('tp.cancel')}</button>
          <button type="submit" className="tpPrimary" disabled={action.busy || !name.trim()}>{t('tp.add')}</button>
        </footer>
      </form>
    </Dialog>
  );
}

export function ProjectList() {
  const { t } = useAppPreferences();
  const router = useRouter();
  const read = useCallback(async (signal: AbortSignal) => {
    const [projects, active] = await Promise.all([testPlanApi.projects(signal), testPlanApi.activeRuns(signal)]);
    return { projects: projects.projects, runs: active.runs };
  }, []);
  const { data, error, reload } = useResource(read, POLL_MS);
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<Project | null>(null);

  return (
    <>
      <header className="tpHead">
        <h1>{t('tp.title')}</h1>
        <button type="button" className="tpPrimary" onClick={() => setAdding(true)}>+ {t('tp.addProject')}</button>
      </header>
      <ErrorBox text={error} />
      {data && <ActiveRuns runs={data.runs} onChanged={() => void reload()} />}
      {data === null && !error && <p role="status">{t('tp.loading')}</p>}
      {data?.projects.length === 0 && <p className="tpEmpty">{t('tp.noProjects')}</p>}
      <ul className="tpCards">
        {data?.projects.map(project => (
          <li key={project.id} className="tpCard">
            <header>
              <h2><Link href={projectHref(project.id)} className="tpCardLink">{project.name}</Link></h2>
              <button type="button" className="tpDanger tpQuiet" aria-label={t('tp.deleteProjectNamed', { name: project.name })}
                onClick={() => setRemoving(project)}>{t('tp.delete')}</button>
            </header>
            <p>{project.description}</p>
            <div className="tpTally">
              <span className="tpBadge">{t('tp.suiteCount', { count: project.suite_count })}</span>
              <span className="tpBadge">{t('tp.caseCount', { count: project.case_count })}</span>
              {project.running_count > 0 && <span className="tpBadge" data-kind="run">● {t('tp.runningCount', { count: project.running_count })}</span>}
            </div>
          </li>
        ))}
      </ul>
      {adding && (
        <NameDialog title={t('tp.addProject')} withDescription onCancel={() => setAdding(false)}
          onSave={async (name, description) => {
            const created = await testPlanApi.createProject(name, description);
            setAdding(false);
            router.push(projectHref(created.id));
          }} />
      )}
      {removing && (
        <ConfirmDelete title={t('tp.deleteProject')}
          text={t('tp.deleteProjectText', { name: removing.name, suites: removing.suite_count, cases: removing.case_count })}
          onCancel={() => setRemoving(null)}
          onConfirm={async () => { await testPlanApi.deleteProject(removing.id); setRemoving(null); await reload(); }} />
      )}
    </>
  );
}

export function ProjectView({ projectId }: { projectId: string }) {
  const { t, preferences } = useAppPreferences();
  const router = useRouter();
  const read = useCallback(async (signal: AbortSignal) => {
    const [found, active] = await Promise.all([testPlanApi.suites(projectId, signal), testPlanApi.activeRuns(signal)]);
    return { ...found, runs: active.runs };
  }, [projectId]);
  const { data, error, reload } = useResource(read, POLL_MS);
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<SuiteRow | null>(null);

  return (
    <>
      <div className="tpTopBar">
        <nav className="tpCrumbs" aria-label={t('tp.breadcrumb')}>
          <Link href="/test-plan/">{t('tp.title')}</Link><span>/</span><span aria-current="page">{data?.project.name ?? '…'}</span>
        </nav>
        {data && <button type="button" className="tpPrimary" onClick={() => setAdding(true)}>+ {t('tp.addSuite')}</button>}
      </div>
      <ErrorBox text={error} />
      {data === null && !error && <p role="status">{t('tp.loading')}</p>}
      {data && (
        <>
          {/* The breadcrumb shows the name; the heading stays for screen readers. */}
          <h1 className="tpHidden">{data.project.name}</h1>
          <ActiveRuns runs={data.runs} onChanged={() => void reload()} />
          <div className="tpPanel tpScroll">
            {data.suites.length === 0 ? <p className="tpEmpty">{t('tp.noSuites')}</p> : (
              <table className="tpSuites">
                <thead><tr>
                  <th>{t('tp.suiteName')}</th><th>{t('tp.cases')}</th><th>{t('tp.running')}</th>
                  <th>{t('tp.lastRun')}</th><th>{t('tp.results')}</th><th><span className="tpHidden">{t('tp.actions')}</span></th>
                </tr></thead>
                <tbody>
                  {data.suites.map(suite => (
                    <tr key={suite.id}>
                      <td><Link href={suiteHref(projectId, suite.id)}><b>{suite.name}</b></Link></td>
                      <td>{suite.case_count}</td>
                      <td>{suite.active_run
                        ? <span className="tpBadge" data-kind="run">● {suite.active_run.device_serial} · {suite.active_run.done}/{suite.active_run.total}</span>
                        : <span className="tpMuted">—</span>}</td>
                      <td>{suite.last_run
                        ? `${formatTime(suite.last_run.created_at, preferences.language)} · ${suite.last_run.profile === 'pro' ? 'Pro' : 'Flash'}`
                        : <span className="tpMuted">{t('tp.status.never')}</span>}</td>
                      <td>{suite.last_run ? <Tally tally={suite.last_run.tally} /> : <span className="tpMuted">—</span>}</td>
                      <td className="tpRowActions">
                        <Link href={suiteHref(projectId, suite.id)}>{t('tp.open')}</Link>
                        <button type="button" className="tpDanger tpQuiet" disabled={Boolean(suite.active_run)}
                          title={suite.active_run ? t('tp.cannotDeleteRunning') : undefined}
                          aria-label={t('tp.deleteSuiteNamed', { name: suite.name })}
                          onClick={() => setRemoving(suite)}>{t('tp.delete')}</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}
      {adding && (
        <NameDialog title={t('tp.addSuite')} withDescription={false} onCancel={() => setAdding(false)}
          onSave={async name => {
            const created = await testPlanApi.createSuite(projectId, name);
            setAdding(false);
            router.push(suiteHref(projectId, created.id));
          }} />
      )}
      {removing && (
        <ConfirmDelete title={t('tp.deleteSuite')}
          text={t('tp.deleteSuiteText', { name: removing.name, cases: removing.case_count })}
          onCancel={() => setRemoving(null)}
          onConfirm={async () => { await testPlanApi.deleteSuite(removing.id); setRemoving(null); await reload(); }} />
      )}
    </>
  );
}
