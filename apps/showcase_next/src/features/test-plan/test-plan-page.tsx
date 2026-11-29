'use client';

import { useSearchParams } from 'next/navigation';
import { ProjectList, ProjectView } from './project-views';
import { SuiteView } from './suite-view';
import './test-plan.css';

/** Static export: the screens inside Test Plan are chosen by the query string. */
export function TestPlanPage() {
  const params = useSearchParams();
  const project = params.get('project');
  const suite = params.get('suite');
  return (
    <main className="tpPage">
      {/* Keyed, so that nothing of one project or suite carries over to another. */}
      {project && suite ? <SuiteView key={suite} projectId={project} suiteId={suite} />
        : project ? <ProjectView key={project} projectId={project} />
          : <ProjectList />}
    </main>
  );
}
